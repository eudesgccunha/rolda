"""Split eval cases into a dev set and a test set, by trace.

The split depends only on the trace id, so a trace lands in the same set in
every export and every case of a trace stays together. Tune a judge prompt
on ``dev``. Report the final numbers on ``test``.
"""

import hashlib
from enum import StrEnum
from typing import Final

_SCALE: Final = 2**64


class Split(StrEnum):
    """The two sets a trace can belong to."""

    DEV = "dev"
    TEST = "test"


def split_of(trace_id: str, dev_share: float = 0.5) -> Split:
    """Return the set of ``trace_id``, with ``dev_share`` of traces in dev."""
    if not 0 < dev_share < 1:
        msg = "dev_share must be above 0 and below 1"
        raise ValueError(msg)
    digest = hashlib.sha256(trace_id.encode("utf-8")).digest()
    position = int.from_bytes(digest[:8], "big") / _SCALE
    return Split.DEV if position < dev_share else Split.TEST
