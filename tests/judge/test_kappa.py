"""Tests for Cohen's kappa and the judge evaluation report."""

import asyncio
from collections.abc import Sequence

import pytest

from rolda.evals import EvalCase, EvalSpan
from rolda.judge import Finding, Judgement, Verdict
from rolda.judge.evaluate import (
    InsufficientCasesError,
    evaluate_judge,
)
from rolda.judge.kappa import bootstrap_kappa_ci, cohen_kappa
from rolda.judge.wilson import wilson_interval


def test_perfect_agreement_is_one() -> None:
    labels = ["a", "b", "a", "b"]

    assert cohen_kappa(labels, labels) == 1.0


def test_chance_agreement_is_zero() -> None:
    first = ["a", "a", "b", "b"]
    second = ["a", "b", "a", "b"]

    assert cohen_kappa(first, second) == 0.0


def test_known_value() -> None:
    # 20 a/a, 5 a/b, 10 b/a, 15 b/b: po=0.7, pe=0.5 -> kappa=0.4
    first = ["a"] * 25 + ["b"] * 25
    second = ["a"] * 20 + ["b"] * 5 + ["a"] * 10 + ["b"] * 15

    assert cohen_kappa(first, second) == pytest.approx(0.4)


def test_systematic_disagreement_is_negative() -> None:
    assert cohen_kappa(["a", "b"], ["b", "a"]) == pytest.approx(-1.0)


def test_single_label_everywhere_has_no_kappa() -> None:
    assert cohen_kappa(["a", "a"], ["a", "a"]) is None


def test_empty_or_unequal_input_is_an_error() -> None:
    with pytest.raises(ValueError, match="empty"):
        cohen_kappa([], [])
    with pytest.raises(ValueError, match="same length"):
        cohen_kappa(["a"], ["a", "b"])


def _case(trace_id: str, label: str) -> EvalCase:
    span = EvalSpan(
        span_id="s",
        parent_span_id=None,
        name="root",
        operation="agent",
        tool=None,
        status="error",
        input_tokens=None,
        output_tokens=None,
        duration_ns=1,
    )
    expected = "incident" if label == "failure" else "no_incident"
    return EvalCase(
        trace_id=trace_id,
        rule="span_error",
        signature="a|span_error|agent|boom",
        label=label,
        expected=expected,
        spans=(span,),
    )


class _ScriptedJudge:
    """Judge that answers from a table; records what it was shown."""

    def __init__(self, answers: dict[str, Verdict]) -> None:
        self._answers = answers
        self.seen: list[Finding] = []

    async def evaluate(self, finding: Finding) -> Judgement:
        self.seen.append(finding)
        return Judgement(self._answers[finding.trace_id], "r")


def _cases(count: int) -> Sequence[EvalCase]:
    return [
        _case(f"t{i}", "failure" if i % 2 == 0 else "false_alarm")
        for i in range(count)
    ]


def test_report_scores_agreement_and_counts_uncertain() -> None:
    cases = _cases(6)
    answers = {
        "t0": Verdict.FAILURE,
        "t1": Verdict.FALSE_ALARM,
        "t2": Verdict.FAILURE,
        "t3": Verdict.FALSE_ALARM,
        "t4": Verdict.UNCERTAIN,
        "t5": Verdict.FAILURE,
    }

    report = asyncio.run(
        evaluate_judge(_ScriptedJudge(answers), cases, min_cases=4)
    )

    assert report.scored == 5
    assert report.uncertain == 1
    assert report.agreement == pytest.approx(0.8)
    assert report.confusion[("failure", "failure")] == 2
    assert report.confusion[("false_alarm", "failure")] == 1
    assert report.kappa is not None
    assert 0 < report.kappa < 1


def test_uncertain_rate_is_the_share_of_abstentions() -> None:
    cases = _cases(4)
    answers = {
        "t0": Verdict.FAILURE,
        "t1": Verdict.UNCERTAIN,
        "t2": Verdict.UNCERTAIN,
        "t3": Verdict.FALSE_ALARM,
    }

    report = asyncio.run(
        evaluate_judge(_ScriptedJudge(answers), cases, min_cases=2)
    )

    assert report.uncertain_rate == pytest.approx(0.5)


def test_too_few_cases_is_refused() -> None:
    with pytest.raises(InsufficientCasesError, match="30"):
        asyncio.run(
            evaluate_judge(_ScriptedJudge({}), _cases(5), min_cases=30)
        )


def test_judge_sees_behavior_not_the_human_label() -> None:
    cases = _cases(2)
    judge = _ScriptedJudge({"t0": Verdict.FAILURE, "t1": Verdict.FAILURE})

    asyncio.run(evaluate_judge(judge, cases, min_cases=1))

    for finding in judge.seen:
        assert "false_alarm" not in finding.summary
        assert "failure" not in finding.summary.replace("failure_", "")
        assert "root" in finding.summary


def _paired(count: int) -> tuple[list[str], list[str], list[str]]:
    """Return ``count`` human/judge pairs, mostly agreeing, one trace each."""
    human = ["failure" if i % 2 == 0 else "false_alarm" for i in range(count)]
    machine = [
        label
        if i % 5
        else ("false_alarm" if label == "failure" else "failure")
        for i, label in enumerate(human)
    ]
    return human, machine, [f"t{i}" for i in range(count)]


def test_the_interval_contains_the_point_estimate() -> None:
    human, machine, groups = _paired(60)

    low, high = bootstrap_kappa_ci(human, machine, groups, n=500)

    point = cohen_kappa(human, machine)
    assert point is not None
    assert low <= point <= high
    assert -1.0 <= low < high <= 1.0


def test_the_same_seed_gives_the_same_interval() -> None:
    human, machine, groups = _paired(60)

    first = bootstrap_kappa_ci(human, machine, groups, n=300, seed=4)
    second = bootstrap_kappa_ci(human, machine, groups, n=300, seed=4)
    other = bootstrap_kappa_ci(human, machine, groups, n=300, seed=5)

    assert first == second
    assert first != other


def test_cases_of_one_trace_are_resampled_together() -> None:
    human, machine, _ = _paired(40)
    # The same 40 pairs, twice, so each trace holds two identical cases.
    doubled_h, doubled_m = human * 2, machine * 2
    together = [f"t{i % 40}" for i in range(80)]
    apart = [f"t{i}" for i in range(80)]

    grouped = bootstrap_kappa_ci(doubled_h, doubled_m, together, n=500)
    ignored = bootstrap_kappa_ci(doubled_h, doubled_m, apart, n=500)

    assert grouped[1] - grouped[0] > ignored[1] - ignored[0]


def test_perfect_agreement_has_a_point_interval() -> None:
    labels = ["a", "b"] * 10

    assert bootstrap_kappa_ci(
        labels, labels, [f"t{i}" for i in range(20)]
    ) == (
        1.0,
        1.0,
    )


def test_one_trace_cannot_be_resampled() -> None:
    with pytest.raises(ValueError, match="at least 2"):
        bootstrap_kappa_ci(["a", "b"], ["a", "b"], ["t1", "t1"])


@pytest.mark.parametrize(
    ("human", "machine", "groups", "n", "message"),
    [
        (["a"], ["a", "b"], ["t1", "t2"], 10, "same length"),
        (["a", "b"], ["a", "b"], ["t1"], 10, "same length"),
        (["a", "b"], ["a", "b"], ["t1", "t2"], 0, "at least 1"),
    ],
)
def test_bad_input_is_an_error(
    human: list[str],
    machine: list[str],
    groups: list[str],
    n: int,
    message: str,
) -> None:
    with pytest.raises(ValueError, match=message):
        bootstrap_kappa_ci(human, machine, groups, n=n)


def test_the_report_carries_the_interval_when_asked() -> None:
    cases = _cases(8)
    answers = {c.trace_id: Verdict.FAILURE for c in cases}

    plain = asyncio.run(
        evaluate_judge(_ScriptedJudge(answers), cases, min_cases=4)
    )
    boot = asyncio.run(
        evaluate_judge(
            _ScriptedJudge(answers), cases, min_cases=4, bootstrap=200
        )
    )

    assert plain.kappa_ci is None
    assert boot.kappa_ci is not None
    assert boot.kappa_ci[0] <= boot.kappa_ci[1]


def test_the_report_has_no_interval_with_a_single_trace() -> None:
    cases = [_case("t0", "failure"), _case("t0", "false_alarm")]
    answers = {"t0": Verdict.FAILURE}

    report = asyncio.run(
        evaluate_judge(
            _ScriptedJudge(answers), cases, min_cases=2, bootstrap=100
        )
    )

    assert report.kappa_ci is None


def test_a_judge_that_always_says_failure_on_only_failures_is_refused() -> (
    None
):
    cases = [_case(f"t{i}", "failure") for i in range(30)]
    answers = {c.trace_id: Verdict.FAILURE for c in cases}

    with pytest.raises(InsufficientCasesError, match="both classes"):
        asyncio.run(evaluate_judge(_ScriptedJudge(answers), cases))


def test_min_cases_counts_scored_cases_not_uncertain_ones() -> None:
    cases = _cases(30)
    answers = {c.trace_id: Verdict.UNCERTAIN for c in cases}
    answers["t0"] = Verdict.FAILURE

    with pytest.raises(InsufficientCasesError, match="30"):
        asyncio.run(evaluate_judge(_ScriptedJudge(answers), cases))


def test_report_has_tpr_and_tnr_with_failure_as_positive() -> None:
    cases = _cases(8)  # t0,t2,t4,t6 failure; t1,t3,t5,t7 false_alarm
    answers = {
        "t0": Verdict.FAILURE,
        "t1": Verdict.FALSE_ALARM,
        "t2": Verdict.FAILURE,
        "t3": Verdict.FALSE_ALARM,
        "t4": Verdict.FAILURE,
        "t5": Verdict.FALSE_ALARM,
        "t6": Verdict.FALSE_ALARM,
        "t7": Verdict.FAILURE,
    }

    report = asyncio.run(
        evaluate_judge(_ScriptedJudge(answers), cases, min_cases=8)
    )

    assert report.tpr == pytest.approx(0.75)
    assert report.tnr == pytest.approx(0.75)
    assert report.tpr_ci == wilson_interval(3, 4)
    assert report.tnr_ci == wilson_interval(3, 4)
    assert report.better_than_chance


def test_a_judge_no_better_than_chance_is_flagged() -> None:
    cases = _cases(8)
    answers = {c.trace_id: Verdict.FAILURE for c in cases}

    report = asyncio.run(
        evaluate_judge(_ScriptedJudge(answers), cases, min_cases=8)
    )

    assert report.tpr == 1.0
    assert report.tnr == 0.0
    assert not report.better_than_chance


def test_wilson_interval_known_values() -> None:
    assert wilson_interval(0, 10) == pytest.approx((0.0, 0.2775), abs=1e-3)
    assert wilson_interval(10, 10) == pytest.approx((0.7225, 1.0), abs=1e-3)
    assert wilson_interval(5, 10) == pytest.approx((0.2366, 0.7634), abs=1e-3)


def test_wilson_interval_needs_a_positive_total() -> None:
    with pytest.raises(ValueError, match="above 0"):
        wilson_interval(0, 0)
