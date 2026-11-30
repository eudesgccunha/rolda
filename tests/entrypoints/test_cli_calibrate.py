"""Tests for the calibrate command."""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from rolda.detection import DetectionConfig
from rolda.entrypoints.cli import main
from rolda.evals import EvalCase, to_line
from rolda.traces import InMemorySpanSource, Operation, Span, SpanStatus

SpanFactory = Callable[..., Span]
T0 = datetime(2026, 11, 26, 10, tzinfo=UTC)
# Far after the spans, so the 7 day baseline history is empty.
LATER = T0 + timedelta(days=30)


def _spans(
    make_span: SpanFactory, trace_id: str, loops: int = 0
) -> list[Span]:
    spans = [make_span("root", trace_id=trace_id, operation=Operation.AGENT)]
    spans.extend(
        make_span(
            f"call{i}",
            trace_id=trace_id,
            parent="root",
            operation=Operation.TOOL,
            tool_name="search",
            tool_arguments="same",
            start_s=i + 1,
        )
        for i in range(loops)
    )
    return spans


def _case(trace_id: str, *, failure: bool = False) -> EvalCase:
    return EvalCase(
        trace_id=trace_id,
        rule="",
        signature="",
        label="failure" if failure else "clean",
        expected="incident" if failure else "no_incident",
        spans=(),
    )


def _write(path: Path, cases: list[EvalCase]) -> Path:
    path.write_text(
        "".join(to_line(case) + "\n" for case in cases), encoding="utf-8"
    )
    return path


def _world(
    make_span: SpanFactory, tmp_path: Path, *, loops: int = 3, extra: int = 0
) -> tuple[InMemorySpanSource, Path]:
    """Forty benign traces, ``loops`` of them looping, plus ghost ids."""
    spans = InMemorySpanSource()
    ids = [f"b{i}" for i in range(40)]
    for index, trace_id in enumerate(ids):
        for span in _spans(
            make_span, trace_id, loops=3 if index < loops else 0
        ):
            spans.add(span)
    ids += [f"ghost{i}" for i in range(extra)]
    control = _write(tmp_path / "control.jsonl", [_case(i) for i in ids])
    return spans, control


def _run(
    spans: InMemorySpanSource, *args: str, detection: DetectionConfig | None
) -> int:
    return main(
        ["calibrate", *args],
        span_source=spans,
        detection=detection or DetectionConfig(),
        clock=lambda: LATER,
    )


def test_it_prints_the_variables_that_meet_the_target(
    make_span: SpanFactory,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    spans, control = _world(make_span, tmp_path)

    code = _run(
        spans, "--control", str(control), "--target", "0.05", detection=None
    )

    out = capsys.readouterr().out
    assert code == 0
    assert "current thresholds flag 3 of 40" in out
    assert "proposed thresholds flag 0 of 40" in out
    assert "ROLDA_TOOL_LOOP_REPEATS=4" in out
    assert "target met: yes" in out


def test_it_says_nothing_to_change_when_the_target_is_met(
    make_span: SpanFactory,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    spans, control = _world(make_span, tmp_path, loops=0)

    code = _run(
        spans, "--control", str(control), "--target", "0.05", detection=None
    )

    out = capsys.readouterr().out
    assert code == 0
    assert "ROLDA_" not in out
    assert "no change needed" in out


def test_it_uses_the_deployed_thresholds_as_the_start(
    make_span: SpanFactory,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    spans, control = _world(make_span, tmp_path)

    code = _run(
        spans,
        "--control",
        str(control),
        "--target",
        "0.05",
        detection=DetectionConfig(tool_loop_repeats=5),
    )

    assert code == 0
    assert "ROLDA_" not in capsys.readouterr().out


def test_traces_without_spans_are_reported_and_not_counted(
    make_span: SpanFactory,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    spans, control = _world(make_span, tmp_path, extra=5)

    code = _run(
        spans, "--control", str(control), "--target", "0.05", detection=None
    )

    out = capsys.readouterr().out
    assert code == 0
    assert "40 confirmed benign traces" in out
    assert "5 without spans" in out


def test_too_few_traces_are_refused(
    make_span: SpanFactory,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    spans, control = _world(make_span, tmp_path)

    code = _run(
        spans,
        "--control",
        str(control),
        "--target",
        "0.05",
        "--min-traces",
        "50",
        detection=None,
    )

    assert code == 1
    assert "at least 50" in capsys.readouterr().err


def test_exit_code_3_when_the_target_cannot_be_met(
    make_span: SpanFactory,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    spans, control = _world(make_span, tmp_path, loops=0)
    for index in range(5):
        spans.add(
            make_span(
                "bad",
                trace_id=f"b{index}",
                parent="root",
                status=SpanStatus.ERROR,
                start_s=50,
            )
        )

    code = _run(
        spans, "--control", str(control), "--target", "0.05", detection=None
    )

    assert code == 3
    assert "target met: no" in capsys.readouterr().out


def test_replay_recall_is_shown(
    make_span: SpanFactory,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    spans, control = _world(make_span, tmp_path)
    for span in _spans(make_span, "known", loops=3):
        spans.add(span)
    replay = _write(tmp_path / "replay.jsonl", [_case("known", failure=True)])

    code = _run(
        spans,
        "--control",
        str(control),
        "--replay",
        str(replay),
        "--target",
        "0.05",
        detection=None,
    )

    out = capsys.readouterr().out
    assert code == 0
    assert "1 of 1 known failures flagged now, 0 of 1 with the proposal" in out


@pytest.mark.parametrize("target", ["0", "1", "-0.1", "abc"])
def test_a_bad_target_is_a_usage_error(
    make_span: SpanFactory, tmp_path: Path, target: str
) -> None:
    spans, control = _world(make_span, tmp_path)

    with pytest.raises(SystemExit) as exit_info:
        _run(
            spans,
            "--control",
            str(control),
            "--target",
            target,
            detection=None,
        )

    assert exit_info.value.code == 2
