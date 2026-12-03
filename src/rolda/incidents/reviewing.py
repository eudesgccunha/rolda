"""Record a review. Only a trace without incidents can be reviewed."""

from rolda.incidents.ports import IncidentStore, ReviewStore
from rolda.incidents.reviews import TraceReview


class TraceHasIncidentError(ValueError):
    """A trace with an incident is judged by labeling the incident."""


async def record_review(
    incidents: IncidentStore, reviews: ReviewStore, review: TraceReview
) -> None:
    """Store the review, or raise ``TraceHasIncidentError``."""
    if await incidents.for_trace(review.trace_id):
        msg = f"trace {review.trace_id} has an incident"
        raise TraceHasIncidentError(msg)
    await reviews.upsert(review)
