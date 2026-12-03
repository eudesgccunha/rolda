"""Build eval cases from human-labeled incidents."""

from collections.abc import Sequence

from rolda.evals.case import EvalCase, EvalSpan
from rolda.incidents import LabelStore
from rolda.incidents.labels import LabelSource
from rolda.judge import Verdict
from rolda.traces import Span, SpanSource

_EXPECTED = {
    Verdict.FAILURE: "incident",
    Verdict.FALSE_ALARM: "no_incident",
}


def _without_error(signature: str) -> str:
    """Keep agent, rule and operation. Drop the error text, which is
    untrusted trace content and is not part of an eval case."""
    return "|".join(signature.split("|")[:3])


def _eval_span(span: Span) -> EvalSpan:
    return EvalSpan(
        span_id=span.span_id,
        parent_span_id=span.parent_span_id,
        name=span.name,
        operation=span.operation.value,
        tool=span.tool_name,
        status=span.status.value,
        input_tokens=span.input_tokens,
        output_tokens=span.output_tokens,
        duration_ns=span.duration_ns,
    )


def trace_case(
    trace_id: str, spans: Sequence[Span], *, label: str
) -> EvalCase:
    """Build the case of a trace that has no incident (a human review)."""
    ordered = sorted(spans, key=lambda s: s.started_at)
    return EvalCase(
        trace_id=trace_id,
        rule="",
        signature="",
        label=label,
        expected="incident" if label == "failure" else "no_incident",
        spans=tuple(_eval_span(s) for s in ordered),
    )


async def build_cases(
    labels: LabelStore,
    spans: SpanSource,
    source: LabelSource = LabelSource.HUMAN,
) -> list[EvalCase]:
    """Return one case per ``source`` label that is a failure or a false alarm.

    Uncertain labels are left out. Traces whose spans are gone are skipped.
    """
    cases: list[EvalCase] = []
    for incident, label in await labels.labeled(source):
        expected = _EXPECTED.get(label.verdict)
        if expected is None:
            continue
        trace_spans = await spans.spans_for_trace(incident.trace_id)
        if not trace_spans:
            continue
        ordered = sorted(trace_spans, key=lambda s: s.started_at)
        cases.append(
            EvalCase(
                trace_id=incident.trace_id,
                rule=incident.rule,
                signature=_without_error(incident.signature),
                label=label.verdict.value,
                expected=expected,
                spans=tuple(_eval_span(s) for s in ordered),
            )
        )
    return cases
