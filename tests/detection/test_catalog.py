"""Tests for the catalog of rules."""

import importlib.util
from pathlib import Path

from rolda.detection import (
    RULES,
    DetectionConfig,
    RuleGroup,
    default_rules,
)
from rolda.detection.calibrate import TUNABLE_RULES
from rolda.entrypoints.settings import load_settings

_REQUIRED = {
    "CLICKHOUSE_USER": "u",
    "CLICKHOUSE_PASSWORD": "p",
    "POSTGRES_USER": "u",
    "POSTGRES_PASSWORD": "p",
}


def test_catalog_lists_the_default_rules_in_order() -> None:
    names = [rule.name for rule in default_rules(DetectionConfig())]

    assert [spec.name for spec in RULES] == names


def test_catalog_groups_the_rules() -> None:
    primary = {s.name for s in RULES if s.group is RuleGroup.PRIMARY}

    assert primary == {"span_error", "tool_loop"}


def test_calibrate_keeps_its_tie_order() -> None:
    assert TUNABLE_RULES == (
        "tool_loop",
        "latency_outlier",
        "span_latency_outlier",
        "token_outlier",
        "span_token_outlier",
    )


def test_settings_read_the_variable_of_every_tunable_rule() -> None:
    for spec in RULES:
        if spec.threshold is None:
            continue

        settings = load_settings(_REQUIRED | {spec.threshold.env: "9"})

        assert getattr(settings.detection, spec.threshold.field) == 9


def test_score_counts_both_token_rules_for_a_token_blowup() -> None:
    path = Path(__file__).parents[2] / "examples/support_agent/score.py"
    spec = importlib.util.spec_from_file_location("score", path)
    assert spec is not None
    assert spec.loader is not None
    score = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(score)

    assert score.EXPECTED["token_blowup"] == {
        "token_outlier",
        "span_token_outlier",
    }
