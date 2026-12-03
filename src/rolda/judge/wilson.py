"""Wilson score interval for a rate."""

import math
from typing import Final

_Z: Final = 1.96


def wilson_interval(hits: int, total: int) -> tuple[float, float]:
    """Return the 95% Wilson interval of ``hits`` out of ``total``."""
    if total <= 0:
        msg = "total must be above 0"
        raise ValueError(msg)
    z2 = _Z**2
    rate = hits / total
    center = rate + z2 / (2 * total)
    spread = _Z * math.sqrt(rate * (1 - rate) / total + z2 / (4 * total**2))
    scale = 1 + z2 / total
    return max(0.0, (center - spread) / scale), min(
        1.0, (center + spread) / scale
    )
