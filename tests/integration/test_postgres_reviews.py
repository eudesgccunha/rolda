"""PostgresReviewStore against the Compose PostgreSQL.

Needs the stack with ``007_trace_reviews.sql`` applied and ``POSTGRES_USER``
and ``POSTGRES_PASSWORD`` in the environment.
"""

import asyncio
import os
import secrets
from datetime import UTC, datetime, timedelta

import pytest

from rolda.adapters.postgres import PostgresReviewStore
from rolda.incidents import ReviewVerdict, TraceReview

pytestmark = pytest.mark.integration

NOW = datetime(2026, 11, 30, 12, tzinfo=UTC)


def _dsn() -> str:
    user = os.environ["POSTGRES_USER"]
    password = os.environ["POSTGRES_PASSWORD"]
    return f"postgresql://{user}:{password}@127.0.0.1:5432/rolda"


def _review(
    trace_id: str, verdict: ReviewVerdict, minutes: int = 0
) -> TraceReview:
    return TraceReview(
        trace_id=trace_id,
        verdict=verdict,
        reviewer="ana",
        reviewed_at=NOW + timedelta(minutes=minutes),
    )


def test_a_review_round_trips_and_a_second_one_replaces_it() -> None:
    store = PostgresReviewStore(_dsn())
    trace_id = f"t-{secrets.token_hex(6)}"

    asyncio.run(store.upsert(_review(trace_id, ReviewVerdict.CLEAN)))
    asyncio.run(
        store.upsert(_review(trace_id, ReviewVerdict.MISSED_FAILURE, 5))
    )

    mine = [r for r in asyncio.run(store.reviews()) if r.trace_id == trace_id]
    assert mine == [_review(trace_id, ReviewVerdict.MISSED_FAILURE, 5)]
