"""Tests for the control set and the replay set."""

import asyncio
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import pytest

from rolda.detection import Confidence
from rolda.entrypoints.cli import main
from rolda.evals import SetKind, build_set, parse_line
from rolda.incidents import (
    Incident,
    InMemoryIncidentStore,
    InMemoryLabelStore,
    InMemoryReviewStore,
    Label,
    LabelSource,
    ReviewVerdict,
    TraceReview,
)
from rolda.judge import Verdict
from rolda.traces import InMemorySpanSource, Operation, Span, SpanStatus

SpanFactory = Callable[..., Span]
NOW = datetime(2026, 11, 30, 12, tzinfo=UTC)


def _incident(trace_id: str) -> Incident:
    return Incident(
        trace_id=trace_id,
        rule="span_error",
        span_id="tool",
        evidence="boom SECRET",
        confidence=Confidence.HIGH,
        signature="agent-a|span_error|tool|boom SECRET",
        path=("root", "tool"),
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


class _World:
    def __init__(self, make_span: SpanFactory) -> None:
        self.incidents = InMemoryIncidentStore()
        self.labels = InMemoryLabelStore(self.incidents)
        self.reviews = InMemoryReviewStore()
        self.spans = InMemorySpanSource()
        self._make_span = make_span

    def trace(self, trace_id: str) -> None:
        self.spans.add(self._make_span("root", trace_id=trace_id))
        self.spans.add(
            self._make_span(
                "tool",
                trace_id=trace_id,
                parent="root",
                operation=Operation.TOOL,
                tool_name="search",
                status=SpanStatus.ERROR,
            )
        )

    def incident(
        self,
        trace_id: str,
        verdict: Verdict,
        source: LabelSource = LabelSource.HUMAN,
    ) -> None:
        self.trace(trace_id)
        asyncio.run(self.incidents.save(_incident(trace_id)))
        asyncio.run(self.labels.upsert(_label(trace_id, verdict, source)))

    def review(self, trace_id: str, verdict: ReviewVerdict) -> None:
        self.trace(trace_id)
        asyncio.run(
            self.reviews.upsert(TraceReview(trace_id, verdict, "ana", NOW))
        )

    def build(self, kind: SetKind) -> dict[str, tuple[str, str, str]]:
        result = asyncio.run(
            build_set(
                kind, self.incidents, self.labels, self.reviews, self.spans
            )
        )
        return {
            c.trace_id: (c.rule, c.label, c.expected) for c in result.cases
        }


@pytest.fixture
def world(make_span: SpanFactory) -> _World:
    w = _World(make_span)
    w.incident("t-fine", Verdict.FALSE_ALARM)
    w.incident("t-fail", Verdict.FAILURE)
    w.incident("t-unsure", Verdict.UNCERTAIN)
    w.incident("t-judge", Verdict.FALSE_ALARM, LabelSource.JUDGE)
    w.review("t-clean", ReviewVerdict.CLEAN)
    w.review("t-missed", ReviewVerdict.MISSED_FAILURE)
    return w


def test_control_set_holds_confirmed_benign_traces_only(
    world: _World,
) -> None:
    assert world.build(SetKind.CONTROL) == {
        "t-fine": ("span_error", "false_alarm", "no_incident"),
        "t-clean": ("", "clean", "no_incident"),
    }


def test_replay_set_holds_human_confirmed_failures_only(
    world: _World,
) -> None:
    assert world.build(SetKind.REPLAY) == {
        "t-fail": ("span_error", "failure", "incident"),
        "t-missed": ("", "failure", "incident"),
    }


def test_a_judge_label_never_makes_a_trace_benign(world: _World) -> None:
    assert "t-judge" not in world.build(SetKind.CONTROL)


def test_a_review_without_spans_is_skipped(make_span: SpanFactory) -> None:
    w = _World(make_span)
    asyncio.run(
        w.reviews.upsert(TraceReview("ghost", ReviewVerdict.CLEAN, "a", NOW))
    )

    assert w.build(SetKind.CONTROL) == {}


def test_export_set_command_writes_a_private_file(
    world: _World, tmp_path: Path
) -> None:
    out = tmp_path / "control.jsonl"

    code = main(
        ["export-set", "--kind", "control", "--out", str(out)],
        incident_store=world.incidents,
        label_store=world.labels,
        review_store=world.reviews,
        span_source=world.spans,
    )

    assert code == 0
    assert out.stat().st_mode & 0o777 == 0o600
    text = out.read_text(encoding="utf-8")
    assert "SECRET" not in text
    ids = {parse_line(line).trace_id for line in text.splitlines()}
    assert ids == {"t-fine", "t-clean"}


def test_export_set_command_refuses_to_overwrite(
    world: _World, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "control.jsonl"
    out.write_text("keep me", encoding="utf-8")

    code = main(
        ["export-set", "--kind", "replay", "--out", str(out)],
        incident_store=world.incidents,
        label_store=world.labels,
        review_store=world.reviews,
        span_source=world.spans,
    )

    assert code == 1
    assert out.read_text(encoding="utf-8") == "keep me"
    assert "--force" in capsys.readouterr().err
