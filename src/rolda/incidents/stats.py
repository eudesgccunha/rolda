"""Counts of incidents and human labels, by agent, for drift metrics."""

from collections.abc import Mapping
from typing import Final

MAX_AGENTS: Final = 100
OTHER: Final = "other"

IncidentCounts = Mapping[tuple[str, str], int]
LabelCounts = Mapping[tuple[str, str, str], int]


def fold_agents(
    incidents: IncidentCounts, labeled: LabelCounts
) -> tuple[dict[tuple[str, str], int], dict[tuple[str, str, str], int]]:
    """Keep the busiest ``MAX_AGENTS`` agents and fold the rest into "other".

    The agent name comes from trace content, which is untrusted. A flood of
    made-up names must not grow the number of metric series without limit.
    """
    totals: dict[str, int] = {}
    for (agent, _), count in incidents.items():
        totals[agent] = totals.get(agent, 0) + count
    ranked = sorted(totals, key=lambda agent: (-totals[agent], agent))
    kept = set(ranked[:MAX_AGENTS])

    def name(agent: str) -> str:
        return agent if agent in kept else OTHER

    folded_incidents: dict[tuple[str, str], int] = {}
    for (agent, rule), count in incidents.items():
        key = (name(agent), rule)
        folded_incidents[key] = folded_incidents.get(key, 0) + count
    folded_labels: dict[tuple[str, str, str], int] = {}
    for (agent, rule, verdict), count in labeled.items():
        label_key = (name(agent), rule, verdict)
        folded_labels[label_key] = folded_labels.get(label_key, 0) + count
    return folded_incidents, folded_labels
