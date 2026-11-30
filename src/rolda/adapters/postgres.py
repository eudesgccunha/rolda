"""PostgreSQL adapter for the ``IncidentStore`` port."""

import contextlib
from collections.abc import AsyncIterator, Mapping, Sequence
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from datetime import datetime, timedelta
from typing import Any, Protocol

import psycopg

from rolda.detection import Confidence
from rolda.incidents import (
    Incident,
    Label,
    LabelSource,
    OrderKey,
    PendingDelivery,
    ReviewVerdict,
    TraceReview,
    UnknownIncidentError,
    agent_of,
)
from rolda.judge import Verdict


class ConnectionSource(Protocol):
    """Anything that lends a connection, such as a psycopg pool."""

    def connection(self) -> AbstractAsyncContextManager[Any]:
        """Lend a connection, committing or rolling back on exit."""
        ...


class PostgresConnections:
    """Lend a connection from a pool, or open one when there is no pool.

    A pool avoids a new connection per call. Without it, behavior is the
    same as before, which is what the CLI and the tests use.
    """

    def __init__(self, dsn: str, pool: ConnectionSource | None = None) -> None:
        self._dsn = dsn
        self._pool = pool

    @asynccontextmanager
    async def connection(self) -> AsyncIterator[psycopg.AsyncConnection]:
        """Lend a connection for one unit of work."""
        if self._pool is not None:
            async with self._pool.connection() as conn:
                yield conn
            return
        async with await psycopg.AsyncConnection.connect(self._dsn) as conn:
            yield conn


_INSERT = """
INSERT INTO incidents
    (trace_id, rule, span_id, evidence, confidence, signature, path,
     detected_at, agent)
VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
ON CONFLICT (trace_id, rule) DO NOTHING
"""


_LIST = """
SELECT trace_id, rule, span_id, evidence, confidence, signature, path,
       detected_at
FROM incidents
WHERE (%(rule)s::text IS NULL OR rule = %(rule)s::text)
  AND (%(agent)s::text IS NULL OR agent = %(agent)s::text)
  AND (%(after_time)s::timestamptz IS NULL
       OR (detected_at, trace_id, rule)
          < (%(after_time)s::timestamptz, %(after_trace)s::text,
             %(after_rule)s::text))
ORDER BY detected_at DESC, trace_id DESC, rule DESC
LIMIT %(limit)s
"""

_QUEUE_DELIVERY = """
INSERT INTO alert_deliveries (trace_id, rule, channel) VALUES (%s, %s, %s)
ON CONFLICT DO NOTHING
"""

_PENDING = """
SELECT i.trace_id, i.rule, i.span_id, i.evidence, i.confidence,
       i.signature, i.path, i.detected_at, d.channel, d.attempts
FROM alert_deliveries d
JOIN incidents i ON i.trace_id = d.trace_id AND i.rule = d.rule
WHERE d.delivered_at IS NULL
  AND d.attempts < %(max_attempts)s
  AND (d.last_attempt_at IS NULL
       OR d.last_attempt_at
          < now() - d.attempts * %(backoff)s * interval '1 second')
ORDER BY d.last_attempt_at NULLS FIRST, i.detected_at
LIMIT %(limit)s
"""

_MARK_DELIVERY = """
UPDATE alert_deliveries
SET attempts = attempts + 1,
    last_attempt_at = now(),
    delivered_at = CASE WHEN %s THEN now() END
WHERE trace_id = %s AND rule = %s AND channel = %s
"""

_FOR_TRACE = """
SELECT trace_id, rule, span_id, evidence, confidence, signature, path,
       detected_at
FROM incidents
WHERE trace_id = %s
ORDER BY rule
"""


def _incident(row: Sequence[Any]) -> Incident:
    return Incident(
        trace_id=row[0],
        rule=row[1],
        span_id=row[2],
        evidence=row[3],
        confidence=Confidence(row[4]),
        signature=row[5],
        path=tuple(row[6]),
        detected_at=row[7],
    )


class PostgresIncidentStore:
    """Store incidents in PostgreSQL, one row per trace and rule."""

    def __init__(self, dsn: str, pool: ConnectionSource | None = None) -> None:
        self._dsn = dsn
        self._db = PostgresConnections(dsn, pool)

    async def save(
        self, incident: Incident, channels: Sequence[str] = ()
    ) -> bool:
        """Insert the incident and queue its alerts in one transaction.

        Return True when the incident row is new.
        """
        async with self._db.connection() as conn, conn.transaction():
            cursor = await conn.execute(
                _INSERT,
                (
                    incident.trace_id,
                    incident.rule,
                    incident.span_id,
                    incident.evidence,
                    incident.confidence.value,
                    incident.signature,
                    list(incident.path),
                    incident.detected_at,
                    agent_of(incident),
                ),
            )
            created = cursor.rowcount == 1
            if created and channels:
                cursor = conn.cursor()
                await cursor.executemany(
                    _QUEUE_DELIVERY,
                    [(incident.trace_id, incident.rule, c) for c in channels],
                )
            return created

    async def pending(
        self, *, limit: int, max_attempts: int, backoff: timedelta
    ) -> Sequence[PendingDelivery]:
        """Return deliveries that are due for another attempt."""
        async with self._db.connection() as conn:
            cursor = await conn.execute(
                _PENDING,
                {
                    "max_attempts": max_attempts,
                    "backoff": backoff.total_seconds(),
                    "limit": limit,
                },
            )
            rows = await cursor.fetchall()
        return [
            PendingDelivery(_incident(row[:8]), row[8], row[9]) for row in rows
        ]

    async def mark_delivery(
        self, trace_id: str, rule: str, channel: str, *, delivered: bool
    ) -> None:
        """Record the result of one attempt."""
        async with self._db.connection() as conn:
            await conn.execute(
                _MARK_DELIVERY, (delivered, trace_id, rule, channel)
            )

    async def list(
        self,
        *,
        rule: str | None = None,
        agent: str | None = None,
        limit: int = 50,
        after: OrderKey | None = None,
    ) -> Sequence[Incident]:
        """Return incidents newest first, with filters and a cursor."""
        params = {
            "rule": rule,
            "agent": agent,
            "limit": limit,
            "after_time": after[0] if after else None,
            "after_trace": after[1] if after else None,
            "after_rule": after[2] if after else None,
        }
        async with self._db.connection() as conn:
            cursor = await conn.execute(_LIST, params)
            rows = await cursor.fetchall()
        return [_incident(row) for row in rows]

    async def for_trace(self, trace_id: str) -> Sequence[Incident]:
        """Return every incident of one trace."""
        async with self._db.connection() as conn:
            cursor = await conn.execute(_FOR_TRACE, (trace_id,))
            rows = await cursor.fetchall()
        return [_incident(row) for row in rows]


_UPSERT_LABEL = """
INSERT INTO labels
    (trace_id, rule, source, verdict, reason, labeler, labeled_at)
VALUES (%s, %s, %s, %s, %s, %s, %s)
ON CONFLICT (trace_id, rule, source) DO UPDATE SET
    verdict = EXCLUDED.verdict,
    reason = EXCLUDED.reason,
    labeler = EXCLUDED.labeler,
    labeled_at = EXCLUDED.labeled_at
"""

_LABELED = """
SELECT i.trace_id, i.rule, i.span_id, i.evidence, i.confidence,
       i.signature, i.path, i.detected_at,
       l.verdict, l.reason, l.labeler, l.labeled_at
FROM labels l
JOIN incidents i ON i.trace_id = l.trace_id AND i.rule = l.rule
WHERE l.source = %s
ORDER BY l.labeled_at
"""


_LABELS_FOR_TRACE = """
SELECT trace_id, rule, source, verdict, reason, labeler, labeled_at
FROM labels WHERE trace_id = %s ORDER BY rule, source
"""


class PostgresLabelStore:
    """Store labels in PostgreSQL, one row per incident and source."""

    def __init__(self, dsn: str, pool: ConnectionSource | None = None) -> None:
        self._dsn = dsn
        self._db = PostgresConnections(dsn, pool)

    async def upsert(self, label: Label) -> None:
        """Insert or replace a label for an existing incident."""
        async with self._db.connection() as conn:
            try:
                await conn.execute(
                    _UPSERT_LABEL,
                    (
                        label.trace_id,
                        label.rule,
                        label.source.value,
                        label.verdict.value,
                        label.reason,
                        label.labeler,
                        label.labeled_at,
                    ),
                )
            except psycopg.errors.ForeignKeyViolation as exc:
                msg = (
                    f"no incident for trace {label.trace_id} rule {label.rule}"
                )
                raise UnknownIncidentError(msg) from exc

    async def for_trace(self, trace_id: str) -> Sequence[Label]:
        """Return the labels of every incident of one trace."""
        async with self._db.connection() as conn:
            cursor = await conn.execute(_LABELS_FOR_TRACE, (trace_id,))
            rows = await cursor.fetchall()
        return [
            Label(
                trace_id=row[0],
                rule=row[1],
                source=LabelSource(row[2]),
                verdict=Verdict(row[3]),
                reason=row[4],
                labeler=row[5],
                labeled_at=row[6],
            )
            for row in rows
        ]

    async def labeled(
        self, source: LabelSource
    ) -> Sequence[tuple[Incident, Label]]:
        """Return labeled incidents from one source."""
        async with self._db.connection() as conn:
            cursor = await conn.execute(_LABELED, (source.value,))
            rows = await cursor.fetchall()
        return [
            (
                _incident(row[:8]),
                Label(
                    trace_id=row[0],
                    rule=row[1],
                    source=source,
                    verdict=Verdict(row[8]),
                    reason=row[9],
                    labeler=row[10],
                    labeled_at=row[11],
                ),
            )
            for row in rows
        ]


_INCIDENT_COUNTS = """
SELECT agent, rule, count(*) FROM incidents GROUP BY agent, rule
"""

_LABEL_COUNTS = """
SELECT i.agent, i.rule, l.verdict, count(*)
FROM labels l
JOIN incidents i ON i.trace_id = l.trace_id AND i.rule = l.rule
WHERE l.source = 'human'
GROUP BY i.agent, i.rule, l.verdict
"""


class PostgresIncidentStats:
    """Count incidents and human labels by agent."""

    def __init__(self, dsn: str, pool: ConnectionSource | None = None) -> None:
        self._dsn = dsn
        self._db = PostgresConnections(dsn, pool)

    async def incident_counts(self) -> Mapping[tuple[str, str], int]:
        """Return the incidents per ``(agent, rule)``."""
        async with self._db.connection() as conn:
            cursor = await conn.execute(_INCIDENT_COUNTS)
            rows = await cursor.fetchall()
        return {(row[0], row[1]): row[2] for row in rows}

    async def label_counts(self) -> Mapping[tuple[str, str, str], int]:
        """Return the human labels per ``(agent, rule, verdict)``."""
        async with self._db.connection() as conn:
            cursor = await conn.execute(_LABEL_COUNTS)
            rows = await cursor.fetchall()
        return {(row[0], row[1], row[2]): row[3] for row in rows}


_UPSERT_REVIEW = """
INSERT INTO trace_reviews (trace_id, verdict, reviewer, reviewed_at)
VALUES (%s, %s, %s, %s)
ON CONFLICT (trace_id) DO UPDATE SET
    verdict = EXCLUDED.verdict,
    reviewer = EXCLUDED.reviewer,
    reviewed_at = EXCLUDED.reviewed_at
"""

_REVIEWS = """
SELECT trace_id, verdict, reviewer, reviewed_at
FROM trace_reviews ORDER BY reviewed_at, trace_id
"""


class PostgresReviewStore:
    """Store human reviews of traces without incidents."""

    def __init__(self, dsn: str, pool: ConnectionSource | None = None) -> None:
        self._dsn = dsn
        self._db = PostgresConnections(dsn, pool)

    async def upsert(self, review: TraceReview) -> None:
        """Insert or replace the review of a trace."""
        async with self._db.connection() as conn:
            await conn.execute(
                _UPSERT_REVIEW,
                (
                    review.trace_id,
                    review.verdict.value,
                    review.reviewer,
                    review.reviewed_at,
                ),
            )

    async def reviews(self) -> Sequence[TraceReview]:
        """Return every review, oldest first."""
        async with self._db.connection() as conn:
            cursor = await conn.execute(_REVIEWS)
            rows = await cursor.fetchall()
        return [
            TraceReview(
                trace_id=row[0],
                verdict=ReviewVerdict(row[1]),
                reviewer=row[2],
                reviewed_at=row[3],
            )
            for row in rows
        ]


_UPSERT_CURSOR = """
INSERT INTO worker_state (name, cursor) VALUES (%s, %s)
ON CONFLICT (name) DO UPDATE SET cursor = EXCLUDED.cursor, updated_at = now()
"""


class PostgresCheckpointStore:
    """Keep the worker cursor in the ``worker_state`` table."""

    def __init__(self, dsn: str, pool: ConnectionSource | None = None) -> None:
        self._dsn = dsn
        self._db = PostgresConnections(dsn, pool)

    async def get(self, name: str) -> datetime | None:
        """Return the saved cursor, or None if there is none."""
        async with self._db.connection() as conn:
            cursor = await conn.execute(
                "SELECT cursor FROM worker_state WHERE name = %s", (name,)
            )
            row = await cursor.fetchone()
        return row[0] if row else None

    async def set(self, name: str, value: datetime) -> None:
        """Save the cursor."""
        async with self._db.connection() as conn:
            await conn.execute(_UPSERT_CURSOR, (name, value))


class PostgresLeadership:
    """Lead through a session-level advisory lock on a held connection.

    The lock vanishes with the connection, so a crashed or partitioned
    worker never keeps it.
    """

    def __init__(self, dsn: str) -> None:
        self._dsn = dsn
        self._conn: psycopg.AsyncConnection | None = None

    async def try_acquire(self, name: str) -> bool:
        """Take the lock without waiting. Return True if this worker leads."""
        if self._conn is not None:
            return True
        conn = await psycopg.AsyncConnection.connect(
            self._dsn, autocommit=True
        )
        try:
            cursor = await conn.execute(
                "SELECT pg_try_advisory_lock(hashtextextended(%s, 0))",
                (f"rolda:{name}",),
            )
            row = await cursor.fetchone()
            got = bool(row and row[0])
        except BaseException:
            await conn.close()
            raise
        if not got:
            await conn.close()
            return False
        self._conn = conn
        return True

    async def is_held(self) -> bool:
        """Return True while the connection that holds the lock is alive."""
        if self._conn is None:
            return False
        try:
            await self._conn.execute("SELECT 1")
        except psycopg.Error:
            await self._drop()
            return False
        return True

    async def release(self) -> None:
        """Close the connection, which releases the lock."""
        await self._drop()

    async def _drop(self) -> None:
        conn, self._conn = self._conn, None
        if conn is not None:
            with contextlib.suppress(psycopg.Error):
                await conn.close()
