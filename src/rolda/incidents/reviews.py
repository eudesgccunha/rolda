"""Reviews: what a human decided about a trace that has no incident."""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum


class ReviewVerdict(StrEnum):
    """Outcome of reviewing a trace no rule flagged."""

    CLEAN = "clean"
    MISSED_FAILURE = "missed_failure"


@dataclass(frozen=True, slots=True)
class TraceReview:
    """A human verdict on one trace. Unique per trace."""

    trace_id: str
    verdict: ReviewVerdict
    reviewer: str
    reviewed_at: datetime
