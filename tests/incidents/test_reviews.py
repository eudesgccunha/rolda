"""Tests for human reviews of traces that have no incident."""

import asyncio
from datetime import UTC, datetime, timedelta

from rolda.incidents import (
    InMemoryReviewStore,
    ReviewVerdict,
    TraceReview,
)

NOW = datetime(2026, 11, 30, 12, tzinfo=UTC)


def _review(
    trace_id: str,
    verdict: ReviewVerdict = ReviewVerdict.CLEAN,
    minutes: int = 0,
) -> TraceReview:
    return TraceReview(
        trace_id=trace_id,
        verdict=verdict,
        reviewer="ana",
        reviewed_at=NOW + timedelta(minutes=minutes),
    )


def test_reviews_come_back_oldest_first() -> None:
    store = InMemoryReviewStore()

    asyncio.run(store.upsert(_review("late", minutes=5)))
    asyncio.run(store.upsert(_review("early", minutes=1)))

    found = asyncio.run(store.reviews())
    assert [r.trace_id for r in found] == ["early", "late"]


def test_a_second_review_of_a_trace_replaces_the_first() -> None:
    store = InMemoryReviewStore()

    asyncio.run(store.upsert(_review("t1", ReviewVerdict.CLEAN)))
    asyncio.run(store.upsert(_review("t1", ReviewVerdict.MISSED_FAILURE, 1)))

    [only] = asyncio.run(store.reviews())
    assert only.verdict is ReviewVerdict.MISSED_FAILURE
