"""PostgresIncidentStats against the Compose PostgreSQL.

Needs the stack and ``POSTGRES_USER`` and ``POSTGRES_PASSWORD`` in the
environment. The agent name is unique per run, so other rows do not matter.
"""

import asyncio
import os
import secrets
from datetime import UTC, datetime

import pytest

from rolda.adapters.postgres import (
    PostgresIncidentStats,
    PostgresIncidentStore,
    PostgresLabelStore,
)
from rolda.detection import Confidence
from rolda.incidents import Incident, Label, LabelSource
from rolda.judge import Verdict

pytestmark = pytest.mark.integration

NOW = datetime(2026, 11, 30, 12, tzinfo=UTC)


def _dsn() -> str:
    user = os.environ["POSTGRES_USER"]
    password = os.environ["POSTGRES_PASSWORD"]
    return f"postgresql://{user}:{password}@127.0.0.1:5432/rolda"


def _incident(trace_id: str, agent: str) -> Incident:
    return Incident(
        trace_id=trace_id,
        rule="span_error",
        span_id="s",
        evidence="boom",
        confidence=Confidence.HIGH,
        signature=f"{agent}|span_error|tool|boom",
        path=("s",),
        detected_at=NOW,
    )


def _label(trace_id: str, verdict: Verdict, source: LabelSource) -> Label:
    return Label(
        trace_id=trace_id,
        rule="span_error",
        source=source,
        verdict=verdict,
        reason="",
        labeler="ana",
        labeled_at=NOW,
    )


def test_counts_group_by_agent_and_ignore_judge_labels() -> None:
    agent = f"agent-{secrets.token_hex(4)}"
    ids = [f"t-{secrets.token_hex(6)}" for _ in range(3)]
    incidents = PostgresIncidentStore(_dsn())
    labels = PostgresLabelStore(_dsn())
    stats = PostgresIncidentStats(_dsn())

    async def scenario() -> None:
        for trace_id in ids:
            await incidents.save(_incident(trace_id, agent))
        await labels.upsert(_label(ids[0], Verdict.FAILURE, LabelSource.HUMAN))
        await labels.upsert(
            _label(ids[1], Verdict.FALSE_ALARM, LabelSource.HUMAN)
        )
        await labels.upsert(
            _label(ids[2], Verdict.FALSE_ALARM, LabelSource.JUDGE)
        )

    asyncio.run(scenario())

    assert asyncio.run(stats.incident_counts())[(agent, "span_error")] == 3
    counted = asyncio.run(stats.label_counts())
    assert counted[(agent, "span_error", "failure")] == 1
    assert counted[(agent, "span_error", "false_alarm")] == 1
