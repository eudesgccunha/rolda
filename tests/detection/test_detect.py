"""Tests for the one way to get the final findings of a trace."""

import asyncio
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from rolda.detection import Baseline, DetectionConfig, default_rules, detect
from rolda.detection.calibrate import calibrate
from rolda.entrypoints.worker import Worker, WorkerConfig
from rolda.incidents import InMemoryIncidentStore
from rolda.traces import InMemorySpanSource, Operation, Span, build_traces

SpanFactory = Callable[..., Span]
CONFIG = DetectionConfig(min_samples=30)
T0 = datetime(2026, 11, 26, 10, tzinfo=UTC)
MS = 1_000_000


def _slow_loop(make_span: SpanFactory, *, loops: int) -> list[Span]:
    spans = [
        make_span("root", operation=Operation.AGENT, duration_ns=900 * MS)
    ]
    spans.extend(
        make_span(
            f"call{index}",
            parent="root",
            operation=Operation.TOOL,
            tool_name="search",
            tool_arguments="same",
            start_s=index + 1,
        )
        for index in range(loops)
    )
    return spans


def _baseline(make_span: SpanFactory) -> Baseline:
    history = [
        make_span(
            "root",
            trace_id=f"h{i}",
            operation=Operation.AGENT,
            duration_ns=(10 + i % 10) * MS,
        )
        for i in range(60)
    ]
    return Baseline.from_traces(build_traces(history))


def test_detect_returns_the_findings_of_the_rules(
    make_span: SpanFactory,
) -> None:
    [trace] = build_traces(_slow_loop(make_span, loops=0))

    found = detect(trace, _baseline(make_span), default_rules(CONFIG))

    assert [f.rule for f in found] == ["latency_outlier"]


def test_detect_drops_findings_that_a_loop_explains(
    make_span: SpanFactory,
) -> None:
    [trace] = build_traces(_slow_loop(make_span, loops=3))

    found = detect(trace, _baseline(make_span), default_rules(CONFIG))

    assert [f.rule for f in found] == ["tool_loop"]


def test_worker_and_calibrate_report_what_detect_reports(
    make_span: SpanFactory,
) -> None:
    spans = _slow_loop(make_span, loops=3)
    [trace] = build_traces(spans)
    empty = Baseline.from_traces([])
    expected = [f.rule for f in detect(trace, empty, default_rules(CONFIG))]
    store = InMemoryIncidentStore()
    worker = Worker(
        source=InMemorySpanSource(spans),
        store=store,
        rules=default_rules(CONFIG),
        config=WorkerConfig(lag=timedelta(minutes=2)),
        clock=lambda: T0 + timedelta(hours=1),
    )

    asyncio.run(worker.run_window(T0, T0 + timedelta(minutes=5)))
    report = calibrate(
        benign=[trace],
        baseline=empty,
        config=CONFIG,
        target=0.5,
        min_traces=1,
    )

    assert [i.rule for i in store.all()] == expected
    assert list(report.before.by_rule) == expected
