"""Split eval cases into a dev set and a test set, by trace.

The split depends only on the trace id, so a trace lands in the same set in
every export and every case of a trace stays together. Tune a judge prompt
on ``dev``. Report the final numbers on ``test``.
"""

import hashlib
from collections.abc import Sequence
from enum import StrEnum
from typing import Final

from rolda.evals.case import EvalCase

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


def judged_cases(
    cases: Sequence[EvalCase],
    split: Split | None = None,
    dev_share: float = 0.5,
) -> list[EvalCase]:
    """The cases a judge is measured on, optionally only those of one set.

    A trace with no incident has no rule for the judge to examine.
    """
    return [
        case
        for case in cases
        if case.rule
        and (split is None or split_of(case.trace_id, dev_share) is split)
    ]
