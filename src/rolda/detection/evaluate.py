"""The final findings of a trace."""

from collections.abc import Sequence

from rolda.detection.baseline import Baseline
from rolda.detection.model import Finding
from rolda.detection.rules import Rule
from rolda.detection.suppress import suppress_redundant
from rolda.traces import Trace


def detect(
    trace: Trace, baseline: Baseline, rules: Sequence[Rule]
) -> list[Finding]:
    """Evaluate every rule on a trace and drop the redundant findings."""
    return suppress_redundant(
        [f for rule in rules for f in rule.evaluate(trace, baseline)]
    )
