"""Propose thresholds that meet a false-positive target (ADR 0023).

The input is a set of traces that a human confirmed as benign. A proposal
only ever tightens a threshold: calibration answers whether the current
values flag too many benign traces, and by how much to raise them. It never
makes a rule more sensitive, because a small control set cannot justify it.
"""

import math
from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import Any

from rolda.detection.baseline import Baseline
from rolda.detection.catalog import RULE_SPECS, RULES, RuleGroup, Threshold
from rolda.detection.evaluate import detect
from rolda.detection.rules import DetectionConfig, default_rules
from rolda.traces import Trace

MIN_CONTROL_TRACES = 30
_WILSON_Z = 1.96

TUNABLE_RULES = tuple(s.name for s in RULES if s.threshold is not None)


class InsufficientControlError(ValueError):
    """Raised when there are too few confirmed benign traces."""


@dataclass(frozen=True, slots=True)
class FlagCounts:
    """How many traces the rules flag, and which rule flagged them."""

    flagged: int
    by_rule: dict[str, int]


@dataclass(frozen=True, slots=True)
class Proposal:
    """One threshold that has to rise to meet the target."""

    rule: str
    env: str
    current: float
    proposed: float


@dataclass(frozen=True, slots=True)
class ReplayRecall:
    """How many known failures the rules flag, before and after."""

    total: int
    before: int
    after: int


@dataclass(frozen=True, slots=True)
class CalibrationReport:
    """What calibration found."""

    total: int
    allowed: int
    before: FlagCounts
    after: FlagCounts
    proposals: tuple[Proposal, ...]
    config: DetectionConfig
    met: bool
    replay: ReplayRecall | None


def wilson_upper(flagged: int, total: int) -> float:
    """Return the upper end of the 95% Wilson interval of a rate."""
    if total <= 0:
        msg = "total must be above 0"
        raise ValueError(msg)
    z2 = _WILSON_Z**2
    rate = flagged / total
    center = rate + z2 / (2 * total)
    spread = _WILSON_Z * math.sqrt(
        rate * (1 - rate) / total + z2 / (4 * total**2)
    )
    return min(1.0, (center + spread) / (1 + z2 / total))


def _threshold(rule: str) -> Threshold:
    threshold = RULE_SPECS[rule].threshold
    if threshold is None:
        msg = f"rule {rule} has no threshold"
        raise ValueError(msg)
    return threshold


def _value(config: DetectionConfig, rule: str) -> float:
    if RULE_SPECS[rule].group is RuleGroup.OUTLIER:
        return config.z_for(rule)
    value: float = getattr(config, _threshold(rule).field)
    return value


def _raised(config: DetectionConfig, rule: str) -> DetectionConfig | None:
    """Return the config with one rule a step stricter, or None at the top."""
    threshold = _threshold(rule)
    value = _value(config, rule) + threshold.step
    if value > threshold.maximum:
        return None
    change: dict[str, Any] = {threshold.field: value}
    return replace(config, **change)


def _scan(
    config: DetectionConfig, baseline: Baseline, traces: Sequence[Trace]
) -> FlagCounts:
    rules = default_rules(config)
    by_rule: dict[str, int] = {}
    flagged = 0
    for trace in traces:
        findings = detect(trace, baseline, rules)
        if findings:
            flagged += 1
        for name in {f.rule for f in findings}:
            by_rule[name] = by_rule.get(name, 0) + 1
    return FlagCounts(flagged, dict(sorted(by_rule.items())))


def _proposals(
    start: DetectionConfig, end: DetectionConfig
) -> tuple[Proposal, ...]:
    found: list[Proposal] = []
    for rule in TUNABLE_RULES:
        before, after = _value(start, rule), _value(end, rule)
        if after != before:
            env = _threshold(rule).env
            found.append(Proposal(rule, env, before, after))
    return tuple(found)


def calibrate(
    *,
    benign: Sequence[Trace],
    baseline: Baseline,
    config: DetectionConfig,
    target: float,
    replay: Sequence[Trace] | None = None,
    min_traces: int = MIN_CONTROL_TRACES,
) -> CalibrationReport:
    """Raise thresholds, one step at a time, until the target is met.

    ``target`` is the share of benign traces the rules may flag. Each step
    raises the rule that flags the most benign traces. When only rules that
    cannot be tuned remain (an error span has no threshold), the report says
    the target is not met.
    """
    if not 0 < target < 1:
        msg = "target must be between 0 and 1, exclusive"
        raise ValueError(msg)
    if len(benign) < min_traces:
        msg = (
            f"need at least {min_traces} confirmed benign traces, "
            f"got {len(benign)}"
        )
        raise InsufficientControlError(msg)
    allowed = math.floor(target * len(benign) + 1e-9)
    before = _scan(config, baseline, benign)
    current, after = config, before
    while after.flagged > allowed:
        steps = [
            (after.by_rule[rule], rule, step)
            for rule in TUNABLE_RULES
            if after.by_rule.get(rule, 0) > 0
            and (step := _raised(current, rule)) is not None
        ]
        if not steps:
            break
        _, _, current = max(steps, key=lambda item: item[0])
        after = _scan(current, baseline, benign)
    recall = None
    if replay is not None:
        recall = ReplayRecall(
            total=len(replay),
            before=_scan(config, baseline, replay).flagged,
            after=_scan(current, baseline, replay).flagged,
        )
    return CalibrationReport(
        total=len(benign),
        allowed=allowed,
        before=before,
        after=after,
        proposals=_proposals(config, current),
        config=current,
        met=after.flagged <= allowed,
        replay=recall,
    )
