"""The standing of a trace, one case per acceptance scenario."""

from collections.abc import Sequence
from datetime import UTC, datetime

import pytest

from rolda.detection import Confidence
from rolda.evals import TraceStanding, trace_standing
from rolda.incidents import (
    Incident,
    Label,
    LabelSource,
    ReviewVerdict,
    TraceReview,
)
from rolda.judge import Verdict

NOW = datetime(2026, 12, 3, 12, tzinfo=UTC)

FAIL = Verdict.FAILURE
ALARM = Verdict.FALSE_ALARM
UNSURE = Verdict.UNCERTAIN
CLEAN = ReviewVerdict.CLEAN
MISSED = ReviewVerdict.MISSED_FAILURE

BENIGN = TraceStanding.CONFIRMED_BENIGN
FAILED = TraceStanding.CONFIRMED_FAILURE
PRESUMED = TraceStanding.PRESUMED_BENIGN
UNKNOWN = TraceStanding.UNKNOWN


def _standing(
    verdicts: Sequence[Verdict | None],
    review: ReviewVerdict | None = None,
    source: LabelSource = LabelSource.HUMAN,
) -> TraceStanding:
    incidents = [
        Incident(
            trace_id="t",
            rule=f"r{index}",
            span_id="root",
            evidence="boom",
            confidence=Confidence.HIGH,
            signature=f"agent-a|r{index}|root|boom",
            path=("root",),
            detected_at=NOW,
        )
        for index in range(len(verdicts))
    ]
    labels = [
        Label("t", f"r{index}", source, verdict, "", "ana", NOW)
        for index, verdict in enumerate(verdicts)
        if verdict is not None
    ]
    found = TraceReview("t", review, "ana", NOW) if review else None
    return trace_standing(incidents, labels, found)


@pytest.mark.parametrize(
    ("verdicts", "review", "expected"),
    [
        ([FAIL, ALARM], None, FAILED),
        ([FAIL, None], None, FAILED),
        ([ALARM, None], None, UNKNOWN),
        ([ALARM, UNSURE], None, UNKNOWN),
        ([ALARM, ALARM], None, BENIGN),
        ([], CLEAN, BENIGN),
        ([None], CLEAN, UNKNOWN),
        ([ALARM], CLEAN, BENIGN),
        ([FAIL], CLEAN, FAILED),
        ([], MISSED, FAILED),
        ([ALARM], MISSED, FAILED),
        ([None], MISSED, FAILED),
        ([FAIL], MISSED, FAILED),
        ([], None, PRESUMED),
    ],
)
def test_standing(
    verdicts: Sequence[Verdict | None],
    review: ReviewVerdict | None,
    expected: TraceStanding,
) -> None:
    assert _standing(verdicts, review) is expected


@pytest.mark.parametrize("source", [LabelSource.JUDGE, LabelSource.SIMULATOR])
@pytest.mark.parametrize("verdict", [FAIL, ALARM])
def test_only_human_labels_change_the_standing(
    source: LabelSource, verdict: Verdict
) -> None:
    assert _standing([verdict], source=source) is UNKNOWN
