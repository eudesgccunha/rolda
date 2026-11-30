"""Tests for incident and label counts by agent."""

import asyncio
from datetime import UTC, datetime

from rolda.detection import Confidence
from rolda.incidents import (
    Incident,
    InMemoryIncidentStats,
    InMemoryIncidentStore,
    InMemoryLabelStore,
    Label,
    LabelSource,
)
from rolda.incidents.stats import MAX_AGENTS, fold_agents
from rolda.judge import Verdict

NOW = datetime(2026, 11, 30, 12, tzinfo=UTC)


def _incident(trace_id: str, agent: str, rule: str = "span_error") -> Incident:
    return Incident(
        trace_id=trace_id,
        rule=rule,
        span_id="s",
        evidence="boom",
        confidence=Confidence.HIGH,
        signature=f"{agent}|{rule}|tool|boom",
        path=("s",),
        detected_at=NOW,
    )


def _label(incident: Incident, verdict: Verdict, source: LabelSource) -> Label:
    return Label(
        trace_id=incident.trace_id,
        rule=incident.rule,
        source=source,
        verdict=verdict,
        reason="",
        labeler="ana",
        labeled_at=NOW,
    )


def _world() -> tuple[
    InMemoryIncidentStore, InMemoryLabelStore, InMemoryIncidentStats
]:
    incidents = InMemoryIncidentStore()
    labels = InMemoryLabelStore(incidents)
    return incidents, labels, InMemoryIncidentStats(incidents, labels)


def test_incidents_are_counted_by_agent_and_rule() -> None:
    incidents, _, stats = _world()
    for incident in (
        _incident("t1", "a"),
        _incident("t2", "a"),
        _incident("t3", "a", "tool_loop"),
        _incident("t4", "b"),
    ):
        asyncio.run(incidents.save(incident))

    assert asyncio.run(stats.incident_counts()) == {
        ("a", "span_error"): 2,
        ("a", "tool_loop"): 1,
        ("b", "span_error"): 1,
    }


def test_only_human_labels_are_counted_by_verdict() -> None:
    incidents, labels, stats = _world()
    first, second, third = (
        _incident("t1", "a"),
        _incident("t2", "a"),
        _incident("t3", "a"),
    )
    for incident in (first, second, third):
        asyncio.run(incidents.save(incident))
    asyncio.run(
        labels.upsert(_label(first, Verdict.FAILURE, LabelSource.HUMAN))
    )
    asyncio.run(
        labels.upsert(_label(second, Verdict.FALSE_ALARM, LabelSource.HUMAN))
    )
    asyncio.run(
        labels.upsert(_label(third, Verdict.FALSE_ALARM, LabelSource.JUDGE))
    )

    assert asyncio.run(stats.label_counts()) == {
        ("a", "span_error", "failure"): 1,
        ("a", "span_error", "false_alarm"): 1,
    }


def test_a_relabel_moves_the_count_to_the_new_verdict() -> None:
    incidents, labels, stats = _world()
    incident = _incident("t1", "a")
    asyncio.run(incidents.save(incident))
    asyncio.run(
        labels.upsert(_label(incident, Verdict.FAILURE, LabelSource.HUMAN))
    )
    asyncio.run(
        labels.upsert(_label(incident, Verdict.FALSE_ALARM, LabelSource.HUMAN))
    )

    assert asyncio.run(stats.label_counts()) == {
        ("a", "span_error", "false_alarm"): 1
    }


def test_agents_beyond_the_limit_are_folded_into_other() -> None:
    incidents = {
        (f"agent-{i:03d}", "span_error"): 1000 - i
        for i in range(MAX_AGENTS + 5)
    }
    labeled = {
        ("agent-000", "span_error", "failure"): 2,
        (f"agent-{MAX_AGENTS + 1:03d}", "span_error", "failure"): 3,
        (f"agent-{MAX_AGENTS + 2:03d}", "span_error", "failure"): 4,
    }

    folded_i, folded_l = fold_agents(incidents, labeled)

    assert len({agent for agent, _ in folded_i}) == MAX_AGENTS + 1
    assert folded_i[("other", "span_error")] == sum(
        1000 - i for i in range(MAX_AGENTS, MAX_AGENTS + 5)
    )
    assert folded_l == {
        ("agent-000", "span_error", "failure"): 2,
        ("other", "span_error", "failure"): 7,
    }


def test_few_agents_are_left_alone() -> None:
    incidents = {("a", "span_error"): 3}
    labeled = {("a", "span_error", "failure"): 1}

    assert fold_agents(incidents, labeled) == (incidents, labeled)
