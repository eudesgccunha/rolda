"""Pick traces for a human to review: no incident, not reviewed yet."""

import hashlib
from datetime import datetime

from rolda.incidents import IncidentStore, ReviewStore
from rolda.traces import SpanSource


def _rank(seed: int, trace_id: str) -> str:
    """Return a stable pseudo-random sort key for one trace and seed."""
    return hashlib.sha256(f"{seed}:{trace_id}".encode()).hexdigest()


async def sample_traces(
    spans: SpanSource,
    incidents: IncidentStore,
    reviews: ReviewStore,
    *,
    start: datetime,
    end: datetime,
    n: int,
    seed: int,
) -> list[str]:
    """Return up to ``n`` trace ids from the window, chosen by ``seed``.

    A trace with an incident is labeled through its incident, and a trace
    that already has a review is not asked about again. The same seed over
    the same data gives the same sample.
    """
    in_window = sorted(
        {s.trace_id for s in await spans.spans_between(start, end)},
        key=lambda trace_id: _rank(seed, trace_id),
    )
    reviewed = {r.trace_id for r in await reviews.reviews()}
    picked: list[str] = []
    for trace_id in in_window:
        if len(picked) == n:
            break
        if trace_id in reviewed or await incidents.for_trace(trace_id):
            continue
        picked.append(trace_id)
    return picked
