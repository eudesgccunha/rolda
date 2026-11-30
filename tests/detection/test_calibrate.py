"""Tests for calibrating thresholds against confirmed benign traces."""

from collections.abc import Callable

import pytest

from rolda.detection import (
    Baseline,
    DetectionConfig,
    default_rules,
    suppress_redundant,
)
from rolda.detection.calibrate import (
    InsufficientControlError,
    calibrate,
    wilson_upper,
)
from rolda.traces import Operation, Span, SpanStatus, Trace, build_traces

SpanFactory = Callable[..., Span]
CONFIG = DetectionConfig(min_samples=30)
MS = 1_000_000


def _trace(
    make_span: SpanFactory,
    trace_id: str,
    *,
    duration_ms: int = 14,
    loops: int = 0,
    error: bool = False,
) -> Trace:
    spans = [
        make_span(
            "root",
            trace_id=trace_id,
            operation=Operation.AGENT,
            duration_ns=duration_ms * MS,
        )
    ]
    for index in range(loops):
        spans.append(
            make_span(
                f"call{index}",
                trace_id=trace_id,
                parent="root",
                operation=Operation.TOOL,
                tool_name="search",
                tool_arguments="same",
                start_s=index + 1,
            )
        )
    if error:
        spans.append(
            make_span(
                "bad",
                trace_id=trace_id,
                parent="root",
                status=SpanStatus.ERROR,
                start_s=50,
            )
        )
    [trace] = build_traces(spans)
    return trace


def _baseline(make_span: SpanFactory) -> Baseline:
    history = [
        _trace(make_span, f"h{i}", duration_ms=10 + i % 10) for i in range(60)
    ]
    return Baseline.from_traces(history)


def _flagged(
    config: DetectionConfig, baseline: Baseline, traces: list[Trace]
) -> int:
    rules = default_rules(config)
    return sum(
        bool(
            suppress_redundant(
                [f for r in rules for f in r.evaluate(t, baseline)]
            )
        )
        for t in traces
    )


def _benign(make_span: SpanFactory, **odd: int) -> list[Trace]:
    """Forty benign traces, with some odd ones: name -> how many."""
    traces = [
        _trace(make_span, f"b{i}") for i in range(40 - sum(odd.values()))
    ]
    for kind, count in odd.items():
        for index in range(count):
            trace_id = f"{kind}{index}"
            if kind == "loop":
                traces.append(_trace(make_span, trace_id, loops=3))
            elif kind == "slow":
                traces.append(_trace(make_span, trace_id, duration_ms=30))
            else:
                traces.append(_trace(make_span, trace_id, error=True))
    return traces


def test_nothing_changes_when_the_defaults_already_meet_the_target(
    make_span: SpanFactory,
) -> None:
    report = calibrate(
        benign=_benign(make_span),
        baseline=_baseline(make_span),
        config=CONFIG,
        target=0.05,
    )

    assert report.proposals == ()
    assert report.met
    assert report.before.flagged == report.after.flagged == 0
    assert report.total == 40
    assert report.allowed == 2


def test_tool_loop_repeats_rise_until_the_target_is_met(
    make_span: SpanFactory,
) -> None:
    report = calibrate(
        benign=_benign(make_span, loop=3),
        baseline=_baseline(make_span),
        config=CONFIG,
        target=0.05,
    )

    [proposal] = report.proposals
    assert proposal.rule == "tool_loop"
    assert proposal.env == "ROLDA_TOOL_LOOP_REPEATS"
    assert (proposal.current, proposal.proposed) == (3, 4)
    assert report.before.flagged == 3
    assert report.after.flagged == 0
    assert report.met


def test_a_z_threshold_rises_just_enough(make_span: SpanFactory) -> None:
    baseline = _baseline(make_span)
    benign = _benign(make_span, slow=5)

    report = calibrate(
        benign=benign, baseline=baseline, config=CONFIG, target=0.05
    )

    [proposal] = report.proposals
    assert proposal.rule == "latency_outlier"
    assert proposal.env == "ROLDA_Z_LATENCY"
    assert proposal.proposed > proposal.current
    assert _flagged(report.config, baseline, benign) <= report.allowed
    one_step_lower = DetectionConfig(
        min_samples=30,
        latency_z=float(proposal.proposed) - 0.5,
    )
    assert _flagged(one_step_lower, baseline, benign) > report.allowed


def test_it_never_lowers_a_threshold(make_span: SpanFactory) -> None:
    report = calibrate(
        benign=_benign(make_span),
        baseline=_baseline(make_span),
        config=DetectionConfig(min_samples=30, latency_z=8.0),
        target=0.05,
    )

    assert report.config.latency_z == 8.0


def test_errors_in_benign_traces_cannot_be_tuned_away(
    make_span: SpanFactory,
) -> None:
    report = calibrate(
        benign=_benign(make_span, error=5),
        baseline=_baseline(make_span),
        config=CONFIG,
        target=0.05,
    )

    assert not report.met
    assert report.proposals == ()
    assert report.after.flagged == 5
    assert report.after.by_rule == {"span_error": 5}


def test_a_trace_flagged_by_an_error_does_not_blame_its_outlier(
    make_span: SpanFactory,
) -> None:
    traces = _benign(make_span, error=3)
    slow_and_failing = _trace(make_span, "both", duration_ms=40, error=True)
    traces[0] = slow_and_failing

    report = calibrate(
        benign=traces,
        baseline=_baseline(make_span),
        config=CONFIG,
        target=0.05,
    )

    assert "latency_outlier" not in report.before.by_rule


def test_replay_recall_shows_what_tightening_costs(
    make_span: SpanFactory,
) -> None:
    replay = [_trace(make_span, "known", loops=3)]

    report = calibrate(
        benign=_benign(make_span, loop=3),
        baseline=_baseline(make_span),
        config=CONFIG,
        target=0.05,
        replay=replay,
    )

    assert report.replay is not None
    assert (report.replay.total, report.replay.before) == (1, 1)
    assert report.replay.after == 0


def test_replay_is_optional(make_span: SpanFactory) -> None:
    report = calibrate(
        benign=_benign(make_span),
        baseline=_baseline(make_span),
        config=CONFIG,
        target=0.05,
    )

    assert report.replay is None


def test_too_few_benign_traces_are_refused(make_span: SpanFactory) -> None:
    with pytest.raises(InsufficientControlError, match="30"):
        calibrate(
            benign=_benign(make_span)[:29],
            baseline=_baseline(make_span),
            config=CONFIG,
            target=0.05,
        )


@pytest.mark.parametrize("target", [0.0, 1.0, -0.1, 1.5])
def test_the_target_must_be_between_zero_and_one(
    make_span: SpanFactory, target: float
) -> None:
    with pytest.raises(ValueError, match="target"):
        calibrate(
            benign=_benign(make_span),
            baseline=_baseline(make_span),
            config=CONFIG,
            target=target,
        )


def test_wilson_upper_bound_is_wide_for_a_small_control_set() -> None:
    assert wilson_upper(0, 40) == pytest.approx(0.0876, abs=1e-3)
    assert wilson_upper(0, 400) < wilson_upper(0, 40)
    assert wilson_upper(2, 40) > wilson_upper(0, 40)
    assert wilson_upper(40, 40) == 1.0
