"""Tests for the review commands."""

import asyncio
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import pytest

from rolda.detection import Confidence
from rolda.entrypoints.cli import main
from rolda.incidents import (
    Incident,
    InMemoryIncidentStore,
    InMemoryReviewStore,
    ReviewVerdict,
)
from rolda.traces import InMemorySpanSource, Span

SpanFactory = Callable[..., Span]
NOW = datetime(2026, 11, 26, 10, 30, tzinfo=UTC)


def _incident(trace_id: str) -> Incident:
    return Incident(
        trace_id=trace_id,
        rule="span_error",
        span_id="s",
        evidence="boom",
        confidence=Confidence.HIGH,
        signature="agent-a|span_error|tool|boom",
        path=("s",),
        detected_at=NOW,
    )


def test_review_stores_a_human_review(
    capsys: pytest.CaptureFixture[str],
) -> None:
    reviews = InMemoryReviewStore()

    code = main(
        ["review", "t1", "missed_failure", "--reviewer", "ana"],
        incident_store=InMemoryIncidentStore(),
        review_store=reviews,
        clock=lambda: NOW,
    )

    [stored] = asyncio.run(reviews.reviews())
    assert code == 0
    assert stored.trace_id == "t1"
    assert stored.verdict is ReviewVerdict.MISSED_FAILURE
    assert stored.reviewer == "ana"
    assert stored.reviewed_at == NOW
    assert "t1" in capsys.readouterr().out


def test_review_refuses_a_trace_that_has_an_incident(
    capsys: pytest.CaptureFixture[str],
) -> None:
    incidents = InMemoryIncidentStore()
    asyncio.run(incidents.save(_incident("t1")))
    reviews = InMemoryReviewStore()

    code = main(
        ["review", "t1", "clean"],
        incident_store=incidents,
        review_store=reviews,
        clock=lambda: NOW,
    )

    assert code == 1
    assert asyncio.run(reviews.reviews()) == []
    assert "label" in capsys.readouterr().err


def test_review_rejects_an_unknown_verdict() -> None:
    with pytest.raises(SystemExit) as exit_info:
        main(
            ["review", "t1", "fine"],
            incident_store=InMemoryIncidentStore(),
            review_store=InMemoryReviewStore(),
        )

    assert exit_info.value.code == 2


def test_review_sample_prints_unflagged_traces_with_their_behavior(
    make_span: SpanFactory, capsys: pytest.CaptureFixture[str]
) -> None:
    spans = InMemorySpanSource(
        [
            make_span("root", trace_id="t-ok"),
            make_span("root", trace_id="t-flagged"),
        ]
    )
    incidents = InMemoryIncidentStore()
    asyncio.run(incidents.save(_incident("t-flagged")))

    code = main(
        ["review-sample", "--n", "5", "--hours", "24"],
        incident_store=incidents,
        review_store=InMemoryReviewStore(),
        span_source=spans,
        clock=lambda: NOW + timedelta(hours=1),
    )

    out = capsys.readouterr().out
    assert code == 0
    assert "t-ok" in out
    assert "root" in out
    assert "t-flagged" not in out
