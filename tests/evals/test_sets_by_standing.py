"""Control and replay sets, one test per acceptance scenario."""

import asyncio
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path

import pytest

from rolda.detection import Confidence
from rolda.entrypoints.cli import main
from rolda.evals import (
    ExportSet,
    SetKind,
    TraceStanding,
    build_set,
)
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
from rolda.traces import InMemorySpanSource, Span

SpanFactory = Callable[..., Span]
NOW = datetime(2026, 12, 3, 12, tzinfo=UTC)

FAIL = Verdict.FAILURE
ALARM = Verdict.FALSE_ALARM
UNSURE = Verdict.UNCERTAIN
CLEAN = ReviewVerdict.CLEAN
MISSED = ReviewVerdict.MISSED_FAILURE

FAILED = TraceStanding.CONFIRMED_FAILURE
UNKNOWN = TraceStanding.UNKNOWN

# incidents (human verdict or None), review, control, replay
SCENARIOS: list[
    tuple[
        str,
        Sequence[Verdict | None],
        ReviewVerdict | None,
        list[str],
        list[str],
    ]
] = [
    ("fail+alarm", [FAIL, ALARM], None, [], ["r0:failure"]),
    ("fail+open", [FAIL, None], None, [], ["r0:failure"]),
    ("alarm+open", [ALARM, None], None, [], []),
    ("alarm+unsure", [ALARM, UNSURE], None, [], []),
    (
        "all-alarm",
        [ALARM, ALARM],
        None,
        ["r0:false_alarm", "r1:false_alarm"],
        [],
    ),
    ("clean", [], CLEAN, [":clean"], []),
    ("clean+open", [None], CLEAN, [], []),
    ("clean+alarm", [ALARM], CLEAN, ["r0:false_alarm"], []),
    ("clean+fail", [FAIL], CLEAN, [], ["r0:failure"]),
    ("missed", [], MISSED, [], [":failure"]),
    ("missed+alarm", [ALARM], MISSED, [], [":failure"]),
    ("missed+open", [None], MISSED, [], [":failure"]),
    ("missed+fail", [FAIL], MISSED, [], [":failure", "r0:failure"]),
    ("nothing", [], None, [], []),
]


class _World:
    def __init__(self, make_span: SpanFactory) -> None:
        self.incidents = InMemoryIncidentStore()
        self.labels = InMemoryLabelStore(self.incidents)
        self.reviews = InMemoryReviewStore()
        self.spans = InMemorySpanSource()
        self._make_span = make_span

    def add(
        self,
        trace_id: str,
        verdicts: Sequence[Verdict | None],
        review: ReviewVerdict | None = None,
        *,
        source: LabelSource = LabelSource.HUMAN,
        spans: bool = True,
    ) -> None:
        if spans:
            self.spans.add(self._make_span("root", trace_id=trace_id))
        for index, verdict in enumerate(verdicts):
            rule = f"r{index}"
            asyncio.run(
                self.incidents.save(
                    Incident(
                        trace_id=trace_id,
                        rule=rule,
                        span_id="root",
                        evidence="boom",
                        confidence=Confidence.HIGH,
                        signature=f"agent-a|{rule}|root|boom",
                        path=("root",),
                        detected_at=NOW,
                    )
                )
            )
            if verdict is not None:
                label = Label(trace_id, rule, source, verdict, "", "ana", NOW)
                asyncio.run(self.labels.upsert(label))
        if review is not None:
            asyncio.run(
                self.reviews.upsert(TraceReview(trace_id, review, "ana", NOW))
            )

    def build(self, kind: SetKind) -> ExportSet:
        return asyncio.run(
            build_set(
                kind, self.incidents, self.labels, self.reviews, self.spans
            )
        )

    def lines(self, kind: SetKind) -> list[str]:
        return sorted(f"{c.rule}:{c.label}" for c in self.build(kind).cases)


@pytest.mark.parametrize(
    ("verdicts", "review", "control", "replay"),
    [s[1:] for s in SCENARIOS],
    ids=[s[0] for s in SCENARIOS],
)
def test_scenario(
    make_span: SpanFactory,
    verdicts: Sequence[Verdict | None],
    review: ReviewVerdict | None,
    control: list[str],
    replay: list[str],
) -> None:
    world = _World(make_span)
    world.add("t", verdicts, review)

    assert world.lines(SetKind.CONTROL) == control
    assert world.lines(SetKind.REPLAY) == replay


def test_no_trace_is_in_both_sets(make_span: SpanFactory) -> None:
    world = _World(make_span)
    for name, verdicts, review, *_ in SCENARIOS:
        world.add(name, verdicts, review)

    control = {c.trace_id for c in world.build(SetKind.CONTROL).cases}
    replay = {c.trace_id for c in world.build(SetKind.REPLAY).cases}

    assert control
    assert replay
    assert not control & replay


def test_counts_are_per_trace(make_span: SpanFactory) -> None:
    world = _World(make_span)
    world.add("benign", [ALARM, ALARM])
    world.add("gone", [ALARM], spans=False)
    world.add("gone-review", [], CLEAN, spans=False)
    world.add("failed", [FAIL])
    world.add("unknown", [ALARM, None])

    result = world.build(SetKind.CONTROL)

    assert result.included == 1
    assert result.without_spans == 2
    assert result.excluded == {FAILED: 1, UNKNOWN: 1}


def test_export_set_prints_counts_without_trace_ids(
    make_span: SpanFactory,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    world = _World(make_span)
    world.add("t-benign", [ALARM])
    world.add("t-gone", [ALARM], spans=False)
    world.add("t-failed", [FAIL])
    out = tmp_path / "control.jsonl"

    code = main(
        ["export-set", "--kind", "control", "--out", str(out)],
        incident_store=world.incidents,
        label_store=world.labels,
        review_store=world.reviews,
        span_source=world.spans,
    )

    printed = capsys.readouterr().out
    assert code == 0
    assert f"exported 1 cases to {out}" in printed
    assert (
        "traces: 1 included; excluded: 1 confirmed failure, 0 unknown; "
        "1 without spans" in printed
    )
    assert "t-failed" not in printed
