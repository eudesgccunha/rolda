"""Fixed questions for the judge, and how the answers become a verdict.

The judge model answers a short list of yes/no questions about one trace.
Code, not the model, turns the answers into a verdict. A verdict is
``failure`` or ``false_alarm`` only when every answer points the same way.
Anything else is ``uncertain`` (ADR 0024).

The questions are a first draft. Tune them on cases kept apart from the ones
used to measure kappa.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Final

from rolda.judge.base import Verdict


class Answer(StrEnum):
    """One answer to one question."""

    YES = "yes"
    NO = "no"
    UNSURE = "unsure"


class GraphAnswerError(ValueError):
    """Raised when the answers do not match the questions."""


@dataclass(frozen=True, slots=True)
class Question:
    """A yes/no question and the answer that points to a real failure."""

    id: str
    text: str
    failure_when: Answer


_GENERIC: Final = (
    Question(
        "real_failure",
        "Did the agent fail at what it was doing in this trace?",
        Answer.YES,
    ),
)

_OUTLIER: Final = (
    Question(
        "extra_work",
        "Do the spans show extra work that explains the size, such as more "
        "tool calls or model calls than a typical run?",
        Answer.NO,
    ),
    Question(
        "one_span_dominates",
        "Does a single span account for most of the time or tokens?",
        Answer.YES,
    ),
)

_BY_RULE: Final[Mapping[str, tuple[Question, ...]]] = {
    "span_error": (
        Question(
            "unrecovered",
            "After the failing span, does no later span of the same "
            "operation succeed?",
            Answer.YES,
        ),
        Question(
            "blocks_result",
            "Does the failing span sit on the path to the final result, "
            "not on a side call the agent could skip?",
            Answer.YES,
        ),
    ),
    "tool_loop": (
        Question(
            "no_progress",
            "Between the repeated calls, do the other spans show no change "
            "in tool, status or token use?",
            Answer.YES,
        ),
        Question(
            "retrying_errors",
            "Are the repeated calls retries of calls that returned an error?",
            Answer.NO,
        ),
    ),
    "latency_outlier": _OUTLIER,
    "span_latency_outlier": _OUTLIER,
    "token_outlier": _OUTLIER,
    "span_token_outlier": _OUTLIER,
}


def questions_for(rule: str) -> tuple[Question, ...]:
    """Return the questions for a rule. An unknown rule gets one."""
    return _BY_RULE.get(rule, _GENERIC)


def aggregate(rule: str, answers: Mapping[str, Answer]) -> Verdict:
    """Combine the answers. Raise ``GraphAnswerError`` if they do not fit."""
    questions = questions_for(rule)
    expected = {q.id for q in questions}
    missing = sorted(expected - set(answers))
    unknown = sorted(set(answers) - expected)
    if missing:
        msg = f"missing answer: {missing[0]}"
        raise GraphAnswerError(msg)
    if unknown:
        msg = f"unknown answer: {unknown[0]}"
        raise GraphAnswerError(msg)
    points_to_failure = [answers[q.id] is q.failure_when for q in questions]
    decided = all(answers[q.id] is not Answer.UNSURE for q in questions)
    if decided and all(points_to_failure):
        return Verdict.FAILURE
    if decided and not any(points_to_failure):
        return Verdict.FALSE_ALARM
    return Verdict.UNCERTAIN
