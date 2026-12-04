"""What the rest of the code needs to know about each rule."""

from dataclasses import dataclass
from enum import StrEnum


class RuleGroup(StrEnum):
    """A primary finding explains the outlier findings of its trace."""

    PRIMARY = "primary"
    OUTLIER = "outlier"


@dataclass(frozen=True, slots=True)
class Threshold:
    """The setting that tunes one rule."""

    field: str  # attribute of DetectionConfig
    env: str
    step: float  # how much calibration raises it at a time
    maximum: float


@dataclass(frozen=True, slots=True)
class RuleSpec:
    """One rule of the catalog."""

    name: str
    group: RuleGroup
    threshold: Threshold | None = None


def _z(field: str, env: str) -> Threshold:
    return Threshold(field, env, step=0.5, maximum=12.0)


# The order is the order of the default rules. Calibration breaks ties by it.
RULES = (
    RuleSpec("span_error", RuleGroup.PRIMARY),
    RuleSpec(
        "tool_loop",
        RuleGroup.PRIMARY,
        Threshold(
            "tool_loop_repeats", "ROLDA_TOOL_LOOP_REPEATS", step=1, maximum=20
        ),
    ),
    RuleSpec(
        "latency_outlier",
        RuleGroup.OUTLIER,
        _z("latency_z", "ROLDA_Z_LATENCY"),
    ),
    RuleSpec(
        "span_latency_outlier",
        RuleGroup.OUTLIER,
        _z("span_latency_z", "ROLDA_Z_SPAN_LATENCY"),
    ),
    RuleSpec(
        "token_outlier",
        RuleGroup.OUTLIER,
        _z("token_z", "ROLDA_Z_TOKENS"),
    ),
    RuleSpec(
        "span_token_outlier",
        RuleGroup.OUTLIER,
        _z("span_token_z", "ROLDA_Z_SPAN_TOKENS"),
    ),
)
RULE_SPECS = {spec.name: spec for spec in RULES}
