"""Tests for the rule of who can be reviewed."""

import asyncio
from datetime import UTC, datetime

import pytest

from rolda.detection import Confidence
from rolda.incidents import (
    Incident,
    InMemoryIncidentStore,
    InMemoryReviewStore,
    ReviewVerdict,
    TraceHasIncidentError,
    TraceReview,
    record_review,
)

T0 = datetime(2026, 11, 26, 10, tzinfo=UTC)
REVIEW = TraceReview("t1", ReviewVerdict.CLEAN, "me", T0)


def test_a_trace_without_incidents_is_reviewed() -> None:
    reviews = InMemoryReviewStore()

    asyncio.run(record_review(InMemoryIncidentStore(), reviews, REVIEW))

    assert asyncio.run(reviews.reviews()) == [REVIEW]


def test_a_trace_with_an_incident_is_not_reviewed() -> None:
    incidents, reviews = InMemoryIncidentStore(), InMemoryReviewStore()
    asyncio.run(
        incidents.save(
            Incident(
                "t1", "span_error", "s", "e", Confidence.HIGH, "g", (), T0
            )
        )
    )

    with pytest.raises(TraceHasIncidentError, match="t1"):
        asyncio.run(record_review(incidents, reviews, REVIEW))

    assert asyncio.run(reviews.reviews()) == []
