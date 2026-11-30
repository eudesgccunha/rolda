"""Tests for the judge's fixed questions and how answers are combined."""

import pytest

from rolda.detection import DetectionConfig, default_rules
from rolda.judge import Verdict
from rolda.judge.graph import (
    Answer,
    GraphAnswerError,
    aggregate,
    questions_for,
)

YES, NO, UNSURE = Answer.YES, Answer.NO, Answer.UNSURE


def _all(rule: str, *, failure: bool) -> dict[str, Answer]:
    """Answer every question of a rule so that it points one way."""
    return {
        q.id: q.failure_when if failure else _opposite(q.failure_when)
        for q in questions_for(rule)
    }


def _opposite(answer: Answer) -> Answer:
    return NO if answer is YES else YES


@pytest.mark.parametrize(
    "rule", [rule.name for rule in default_rules(DetectionConfig())]
)
def test_every_rule_has_questions_with_unique_ids(rule: str) -> None:
    questions = questions_for(rule)

    assert questions
    assert len({q.id for q in questions}) == len(questions)
    assert all(q.text and q.failure_when is not UNSURE for q in questions)


def test_an_unknown_rule_gets_the_generic_question() -> None:
    [question] = questions_for("a_rule_added_later")

    assert question.id == "real_failure"


def test_failure_needs_every_answer_to_point_to_failure() -> None:
    answers = _all("span_error", failure=True)

    assert aggregate("span_error", answers) is Verdict.FAILURE


def test_false_alarm_needs_every_answer_to_point_to_a_false_alarm() -> None:
    answers = _all("span_error", failure=False)

    assert aggregate("span_error", answers) is Verdict.FALSE_ALARM


def test_disagreement_between_questions_is_uncertain() -> None:
    answers = _all("span_error", failure=True)
    first = questions_for("span_error")[0]
    answers[first.id] = _opposite(first.failure_when)

    assert aggregate("span_error", answers) is Verdict.UNCERTAIN


def test_one_unsure_answer_makes_the_verdict_uncertain() -> None:
    answers = _all("tool_loop", failure=True)
    answers[questions_for("tool_loop")[0].id] = UNSURE

    assert aggregate("tool_loop", answers) is Verdict.UNCERTAIN


def test_a_missing_answer_is_an_error() -> None:
    answers = _all("span_error", failure=True)
    del answers[questions_for("span_error")[0].id]

    with pytest.raises(GraphAnswerError, match="missing"):
        aggregate("span_error", answers)


def test_an_unknown_answer_id_is_an_error() -> None:
    answers = _all("span_error", failure=True)
    answers["invented"] = YES

    with pytest.raises(GraphAnswerError, match="invented"):
        aggregate("span_error", answers)
