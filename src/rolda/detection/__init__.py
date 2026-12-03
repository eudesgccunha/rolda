"""Detection (vela): deterministic rules and statistics."""

from rolda.detection.baseline import Baseline
from rolda.detection.catalog import RULES, RuleGroup, RuleSpec, Threshold
from rolda.detection.evaluate import detect
from rolda.detection.model import Confidence, Finding
from rolda.detection.rules import (
    DetectionConfig,
    LatencyOutlier,
    Rule,
    SpanError,
    SpanLatencyOutlier,
    SpanTokenOutlier,
    TokenOutlier,
    ToolLoop,
    default_rules,
)

__all__ = [
    "RULES",
    "Baseline",
    "Confidence",
    "DetectionConfig",
    "Finding",
    "LatencyOutlier",
    "Rule",
    "RuleGroup",
    "RuleSpec",
    "SpanError",
    "SpanLatencyOutlier",
    "SpanTokenOutlier",
    "Threshold",
    "TokenOutlier",
    "ToolLoop",
    "default_rules",
    "detect",
]
