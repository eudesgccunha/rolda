"""Propose thresholds that meet a false-positive target (ADR 0023).

The input is a set of traces that a human confirmed as benign. A proposal
only ever tightens a threshold: calibration answers whether the current
values flag too many benign traces, and by how much to raise them. It never
makes a rule more sensitive, because a small control set cannot justify it.
"""

import math
from collections.abc import Sequence
from dataclasses import dataclass, replace

from rolda.detection.baseline import Baseline
from rolda.detection.rules import DetectionConfig, default_rules
from rolda.detection.suppress import suppress_redundant
from rolda.traces import Trace

MIN_CONTROL_TRACES = 30
Z_STEP = 0.5
Z_MAX = 12.0
REPEATS_MAX = 20
_WILSON_Z = 1.96

# rule -> environment variable that sets its threshold
_Z_RULES = (
    ("latency_outlier", "ROLDA_Z_LATENCY"),
    ("span_latency_outlier", "ROLDA_Z_SPAN_LATENCY"),
    ("token_outlier", "ROLDA_Z_TOKENS"),
    ("span_token_outlier", "ROLDA_Z_SPAN_TOKENS"),
)
_ENV = dict(_Z_RULES)
_LOOP_ENV = "ROLDA_TOOL_LOOP_REPEATS"
TUNABLE_RULES = ("tool_loop", *_ENV)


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


def _value(config: DetectionConfig, rule: str) -> float:
    if rule == "tool_loop":
        return float(config.tool_loop_repeats)
    return config.z_for(rule)


def _raised(config: DetectionConfig, rule: str) -> DetectionConfig | None:
    """Return the config with one rule a step stricter, or None at the top."""
    if rule == "tool_loop":
        if config.tool_loop_repeats + 1 > REPEATS_MAX:
            return None
        return replace(config, tool_loop_repeats=config.tool_loop_repeats + 1)
    value = config.z_for(rule) + Z_STEP
    if value > Z_MAX:
        return None
    if rule == "latency_outlier":
        return replace(config, latency_z=value)
    if rule == "span_latency_outlier":
        return replace(config, span_latency_z=value)
    if rule == "token_outlier":
        return replace(config, token_z=value)
    return replace(config, span_token_z=value)


def _scan(
    config: DetectionConfig, baseline: Baseline, traces: Sequence[Trace]
) -> FlagCounts:
    rules = default_rules(config)
    by_rule: dict[str, int] = {}
    flagged = 0
    for trace in traces:
        findings = suppress_redundant(
            [f for rule in rules for f in rule.evaluate(trace, baseline)]
        )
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
            env = _LOOP_ENV if rule == "tool_loop" else _ENV[rule]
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
