"""Trace standing: what human judgement says about a whole trace."""

from collections.abc import Sequence
from enum import StrEnum

from rolda.incidents import (
    Incident,
    Label,
    LabelSource,
    ReviewVerdict,
    TraceReview,
)
from rolda.judge import Verdict


class TraceStanding(StrEnum):
    """A trace has exactly one."""

    CONFIRMED_FAILURE = "confirmed_failure"
    CONFIRMED_BENIGN = "confirmed_benign"
    PRESUMED_BENIGN = "presumed_benign"
    UNKNOWN = "unknown"


def trace_standing(
    incidents: Sequence[Incident],
    labels: Sequence[Label],
    review: TraceReview | None,
) -> TraceStanding:
    """Decide the standing of one trace from its own records.

    Only human labels count. See ADR 0030.
    """
    human = {
        label.rule: label.verdict
        for label in labels
        if label.source is LabelSource.HUMAN
    }
    verdict = review.verdict if review else None
    if (
        Verdict.FAILURE in human.values()
        or verdict is ReviewVerdict.MISSED_FAILURE
    ):
        return TraceStanding.CONFIRMED_FAILURE
    if incidents:
        if all(human.get(i.rule) is Verdict.FALSE_ALARM for i in incidents):
            return TraceStanding.CONFIRMED_BENIGN
        return TraceStanding.UNKNOWN
    if verdict is ReviewVerdict.CLEAN:
        return TraceStanding.CONFIRMED_BENIGN
    return TraceStanding.PRESUMED_BENIGN
