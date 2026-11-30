"""Tests for sampling traces that a human has not looked at yet."""

import asyncio
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from rolda.detection import Confidence
from rolda.evals.sampling import sample_traces
from rolda.incidents import (
    Incident,
    InMemoryIncidentStore,
    InMemoryReviewStore,
    ReviewVerdict,
    TraceReview,
)
from rolda.traces import InMemorySpanSource, Span

SpanFactory = Callable[..., Span]
NOW = datetime(2026, 11, 26, 10, tzinfo=UTC)
START = NOW - timedelta(hours=1)
END = NOW + timedelta(hours=1)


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


def _sample(
    make_span: SpanFactory,
    trace_ids: list[str],
    *,
    flagged: tuple[str, ...] = (),
    reviewed: tuple[str, ...] = (),
    n: int = 3,
    seed: int = 1,
) -> list[str]:
    spans = InMemorySpanSource(
        make_span("root", trace_id=t) for t in trace_ids
    )
    incidents = InMemoryIncidentStore()
    for trace_id in flagged:
        asyncio.run(incidents.save(_incident(trace_id)))
    reviews = InMemoryReviewStore()
    for trace_id in reviewed:
        asyncio.run(
            reviews.upsert(
                TraceReview(trace_id, ReviewVerdict.CLEAN, "ana", NOW)
            )
        )
    return asyncio.run(
        sample_traces(
            spans, incidents, reviews, start=START, end=END, n=n, seed=seed
        )
    )


def test_traces_with_an_incident_are_never_sampled(
    make_span: SpanFactory,
) -> None:
    ids = [f"t{i}" for i in range(10)]

    picked = _sample(make_span, ids, flagged=("t0", "t1", "t2"), n=10)

    assert sorted(picked) == [f"t{i}" for i in range(3, 10)]


def test_reviewed_traces_are_not_sampled_again(
    make_span: SpanFactory,
) -> None:
    ids = [f"t{i}" for i in range(6)]

    picked = _sample(make_span, ids, reviewed=("t0", "t5"), n=10)

    assert sorted(picked) == ["t1", "t2", "t3", "t4"]


def test_the_same_seed_gives_the_same_sample(make_span: SpanFactory) -> None:
    ids = [f"t{i}" for i in range(20)]

    first = _sample(make_span, ids, n=5, seed=7)
    second = _sample(make_span, ids, n=5, seed=7)
    other = _sample(make_span, ids, n=5, seed=8)

    assert first == second
    assert len(first) == 5
    assert first != other


def test_it_returns_fewer_when_the_window_has_too_few(
    make_span: SpanFactory,
) -> None:
    assert len(_sample(make_span, ["t0", "t1"], n=5)) == 2
