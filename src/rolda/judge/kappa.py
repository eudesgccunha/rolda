"""Cohen's kappa: agreement between two raters, corrected for chance."""

import hashlib
from collections import Counter
from collections.abc import Iterator, Sequence
from typing import Final

MIN_TRACES: Final = 2


def cohen_kappa(first: Sequence[str], second: Sequence[str]) -> float | None:
    """Return Cohen's kappa for two equally long label sequences.

    1.0 is perfect agreement, 0.0 is what chance alone would give and
    negative values mean systematic disagreement. With a single label in
    both sequences chance agreement is already 1.0 and kappa is undefined, so
    the result is ``None``.
    """
    if len(first) != len(second):
        msg = "sequences must have the same length"
        raise ValueError(msg)
    if not first:
        msg = "cannot score an empty sequence"
        raise ValueError(msg)
    total = len(first)
    observed = sum(a == b for a, b in zip(first, second, strict=True)) / total
    counts_a = Counter(first)
    counts_b = Counter(second)
    expected = sum(counts_a[label] * counts_b[label] for label in counts_a) / (
        total * total
    )
    if expected == 1.0:
        return None
    return (observed - expected) / (1.0 - expected)


def _draws(seed: int, bound: int) -> Iterator[int]:
    """Yield an endless, repeatable stream of integers below ``bound``.

    Built on a hash, not on ``random``, so the same seed always gives the
    same interval and no pseudo-random generator is involved.
    """
    counter = 0
    while True:
        digest = hashlib.sha256(f"{seed}:{counter}".encode()).digest()
        for start in range(0, len(digest), 4):
            yield int.from_bytes(digest[start : start + 4], "big") % bound
        counter += 1


def bootstrap_kappa_ci(
    first: Sequence[str],
    second: Sequence[str],
    groups: Sequence[str],
    *,
    n: int = 1000,
    seed: int = 0,
) -> tuple[float, float]:
    """Return a 95% percentile interval for kappa, resampling by group.

    ``groups`` names the trace of each pair. Cases of one trace are not
    independent, so whole traces are drawn with replacement, never single
    cases. The same ``seed`` gives the same interval.
    """
    if not len(first) == len(second) == len(groups):
        msg = "sequences must have the same length"
        raise ValueError(msg)
    if n < 1:
        msg = "n must be at least 1"
        raise ValueError(msg)
    pairs: dict[str, list[tuple[str, str]]] = {}
    for a, b, group in zip(first, second, groups, strict=True):
        pairs.setdefault(group, []).append((a, b))
    if len(pairs) < MIN_TRACES:
        msg = f"need at least {MIN_TRACES} traces to resample"
        raise ValueError(msg)
    traces = list(pairs.values())
    draws = _draws(seed, len(traces))
    kappas: list[float] = []
    for _ in range(n):
        chosen = [pair for _ in traces for pair in traces[next(draws)]]
        kappa = cohen_kappa([a for a, _ in chosen], [b for _, b in chosen])
        if kappa is not None:
            kappas.append(kappa)
    if not kappas:
        msg = "every resample had a single label, kappa is undefined"
        raise ValueError(msg)
    kappas.sort()
    count = len(kappas)
    return kappas[int(0.025 * count)], kappas[
        min(count - 1, int(0.975 * count))
    ]
