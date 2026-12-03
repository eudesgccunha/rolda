"""Control set and replay set, built from human judgement per trace."""

from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum

from rolda.evals.case import EvalCase
from rolda.evals.export import build_cases, trace_case
from rolda.evals.standing import TraceStanding, trace_standing
from rolda.incidents import (
    IncidentStore,
    LabelSource,
    LabelStore,
    ReviewStore,
    ReviewVerdict,
)
from rolda.traces import SpanSource


class SetKind(StrEnum):
    """Which fixed set to build."""

    CONTROL = "control"
    REPLAY = "replay"


_STANDING = {
    SetKind.CONTROL: TraceStanding.CONFIRMED_BENIGN,
    SetKind.REPLAY: TraceStanding.CONFIRMED_FAILURE,
}
_LABEL = {SetKind.CONTROL: "false_alarm", SetKind.REPLAY: "failure"}
_REVIEW = {
    SetKind.CONTROL: ReviewVerdict.CLEAN,
    SetKind.REPLAY: ReviewVerdict.MISSED_FAILURE,
}


@dataclass(frozen=True, slots=True)
class ExportSet:
    """The cases of one set, and how many traces it took or left out."""

    cases: tuple[EvalCase, ...]
    included: int
    excluded: Mapping[TraceStanding, int]
    """Traces with another standing, by standing."""
    without_spans: int
    """Traces with the right standing whose spans are gone."""


async def build_set(
    kind: SetKind,
    incidents: IncidentStore,
    labels: LabelStore,
    reviews: ReviewStore,
    spans: SpanSource,
) -> ExportSet:
    """Return one set, choosing whole traces by their standing.

    Every trace with a human label or a review is judged. The control set
    takes confirmed benign traces: one case per ``false_alarm`` incident, or
    the ``clean`` review of a trace with no incident. The replay set takes
    confirmed failures: their ``failure`` incidents and ``missed_failure``
    reviews. Judge and simulator labels never count.
    """
    by_review = {r.trace_id: r for r in await reviews.reviews()}
    labeled = await labels.labeled(LabelSource.HUMAN)
    judged = dict.fromkeys([i.trace_id for i, _ in labeled] + list(by_review))
    wanted: set[str] = set()
    excluded: Counter[TraceStanding] = Counter()
    for trace_id in judged:
        found = await incidents.for_trace(trace_id)
        standing = trace_standing(
            found, await labels.for_trace(trace_id), by_review.get(trace_id)
        )
        if standing is _STANDING[kind]:
            wanted.add(trace_id)
        else:
            excluded[standing] += 1
    cases = [
        case
        for case in await build_cases(labels, spans)
        if case.trace_id in wanted and case.label == _LABEL[kind]
    ]
    for trace_id, review in by_review.items():
        if trace_id not in wanted or review.verdict is not _REVIEW[kind]:
            continue
        # A clean review adds nothing when the incidents already speak.
        if kind is SetKind.CONTROL and await incidents.for_trace(trace_id):
            continue
        trace_spans = await spans.spans_for_trace(trace_id)
        if not trace_spans:
            continue
        cases.append(
            trace_case(
                trace_id,
                trace_spans,
                label="clean" if kind is SetKind.CONTROL else "failure",
            )
        )
    included = len({case.trace_id for case in cases})
    return ExportSet(
        tuple(cases), included, dict(excluded), len(wanted) - included
    )
