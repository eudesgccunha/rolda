"""Control set and replay set, built from human verdicts only."""

from enum import StrEnum

from rolda.evals.case import EvalCase
from rolda.evals.export import build_cases, trace_case
from rolda.incidents import LabelStore, ReviewStore, ReviewVerdict
from rolda.traces import SpanSource


class SetKind(StrEnum):
    """Which fixed set to build."""

    CONTROL = "control"
    REPLAY = "replay"


_LABEL = {SetKind.CONTROL: "false_alarm", SetKind.REPLAY: "failure"}
_REVIEW = {
    SetKind.CONTROL: ReviewVerdict.CLEAN,
    SetKind.REPLAY: ReviewVerdict.MISSED_FAILURE,
}


async def build_set(
    kind: SetKind,
    labels: LabelStore,
    reviews: ReviewStore,
    spans: SpanSource,
) -> list[EvalCase]:
    """Return the cases of one set.

    The control set holds confirmed benign traces: incidents a human called
    ``false_alarm`` and traces a human marked ``clean``. The replay set holds
    confirmed failures: incidents a human called ``failure`` and traces a
    human marked ``missed_failure``. Judge labels never count.
    """
    cases = [
        case
        for case in await build_cases(labels, spans)
        if case.label == _LABEL[kind]
    ]
    for review in await reviews.reviews():
        if review.verdict is not _REVIEW[kind]:
            continue
        trace_spans = await spans.spans_for_trace(review.trace_id)
        if not trace_spans:
            continue
        cases.append(
            trace_case(
                review.trace_id,
                trace_spans,
                label="clean" if kind is SetKind.CONTROL else "failure",
            )
        )
    return cases
