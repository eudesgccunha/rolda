"""Measure how well a judge agrees with human labels."""

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass

from rolda.evals import EvalCase
from rolda.judge.base import Finding, Judge, Verdict
from rolda.judge.kappa import MIN_TRACES, bootstrap_kappa_ci, cohen_kappa
from rolda.judge.wilson import wilson_interval

DEFAULT_MIN_CASES = 30
MIN_CLASSES = 2
_FAILURE = Verdict.FAILURE.value


class InsufficientCasesError(ValueError):
    """Raised when there are too few labeled cases to measure kappa."""


@dataclass(frozen=True, slots=True)
class JudgeReport:
    """Agreement between a judge and human labels."""

    kappa: float
    agreement: float
    scored: int
    uncertain: int
    confusion: dict[tuple[str, str], int]
    tpr: float
    tnr: float
    tpr_ci: tuple[float, float]
    tnr_ci: tuple[float, float]
    kappa_ci: tuple[float, float] | None = None

    @property
    def better_than_chance(self) -> bool:
        """False when the true positive and negative rates sum to 1 or less."""
        return self.tpr + self.tnr > 1.0

    @property
    def uncertain_rate(self) -> float:
        """Share of answers that were ``uncertain``."""
        return self.uncertain / (self.scored + self.uncertain)


def summarize(case: EvalCase) -> str:
    """Describe a case's behavior for the judge. Never include the label."""
    lines = [f"rule: {case.rule}", f"signature: {case.signature}", "spans:"]
    lines.extend(
        f"- {span.name} ({span.operation}) status={span.status} "
        f"tool={span.tool or '-'} "
        f"tokens={span.input_tokens}/{span.output_tokens} "
        f"duration_ms={span.duration_ns / 1_000_000:.1f} "
        f"parent={span.parent_span_id or '-'}"
        for span in case.spans
    )
    return "\n".join(lines)


def _check_scored(
    human: Sequence[str],
    machine: Sequence[str],
    uncertain: int,
    min_cases: int,
) -> float:
    """Return kappa, or refuse when the scored cases cannot support it."""
    if not human:
        msg = "the judge answered uncertain for every case"
        raise InsufficientCasesError(msg)
    if len(human) < min_cases:
        msg = (
            f"need at least {min_cases} scored cases, got {len(human)} "
            f"({uncertain} uncertain)"
        )
        raise InsufficientCasesError(msg)
    kappa = cohen_kappa(human, machine)
    if kappa is None or len(set(human)) < MIN_CLASSES:
        msg = "the human labels need both classes to measure agreement"
        raise InsufficientCasesError(msg)
    return kappa


async def evaluate_judge(
    judge: Judge,
    cases: Sequence[EvalCase],
    *,
    min_cases: int = DEFAULT_MIN_CASES,
    bootstrap: int = 0,
) -> JudgeReport:
    """Run the judge on every case and compare it with the human label.

    Uncertain verdicts are counted apart and left out of kappa. With
    ``bootstrap`` above 0, the report also has a 95% interval for kappa,
    resampled by trace. It is None when fewer than 2 traces were scored.
    """
    if len(cases) < min_cases:
        msg = f"need at least {min_cases} labeled cases, got {len(cases)}"
        raise InsufficientCasesError(msg)
    human: list[str] = []
    machine: list[str] = []
    traces: list[str] = []
    uncertain = 0
    for case in cases:
        judgement = await judge.evaluate(
            Finding(
                trace_id=case.trace_id,
                rule=case.rule,
                evidence=case.signature,
                summary=summarize(case),
            )
        )
        if judgement.verdict is Verdict.UNCERTAIN:
            uncertain += 1
            continue
        human.append(case.label)
        machine.append(judgement.verdict.value)
        traces.append(case.trace_id)
    kappa = _check_scored(human, machine, uncertain, min_cases)
    positives = human.count(_FAILURE)
    negatives = len(human) - positives
    true_positives = sum(
        h == m == _FAILURE for h, m in zip(human, machine, strict=True)
    )
    true_negatives = sum(
        h == m != _FAILURE for h, m in zip(human, machine, strict=True)
    )
    interval = None
    if bootstrap > 0 and len(set(traces)) >= MIN_TRACES:
        interval = bootstrap_kappa_ci(human, machine, traces, n=bootstrap)
    agreed = sum(a == b for a, b in zip(human, machine, strict=True))
    return JudgeReport(
        kappa=kappa,
        agreement=agreed / len(human),
        scored=len(human),
        uncertain=uncertain,
        confusion=dict(Counter(zip(human, machine, strict=True))),
        tpr=true_positives / positives,
        tnr=true_negatives / negatives,
        tpr_ci=wilson_interval(true_positives, positives),
        tnr_ci=wilson_interval(true_negatives, negatives),
        kappa_ci=interval,
    )
