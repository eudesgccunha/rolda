"""Tests for choosing which cases a judge is measured on."""

from rolda.evals import EvalCase, Split, judged_cases, split_of


def _case(trace_id: str, rule: str = "span_error") -> EvalCase:
    return EvalCase(
        trace_id=trace_id,
        rule=rule,
        signature="s",
        label="failure",
        expected="incident",
        spans=(),
    )


def test_cases_without_a_rule_are_left_out() -> None:
    cases = [_case("t1"), _case("t2", rule="")]

    assert [c.trace_id for c in judged_cases(cases)] == ["t1"]


def test_split_keeps_one_set_by_trace() -> None:
    cases = [_case(f"t{i}") for i in range(40)]

    dev = judged_cases(cases, Split.DEV, 0.5)
    test = judged_cases(cases, Split.TEST, 0.5)

    assert dev
    assert test
    assert len(dev) + len(test) == 40
    assert all(split_of(c.trace_id, 0.5) is Split.DEV for c in dev)
