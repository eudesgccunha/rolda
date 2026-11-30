# 0026. Incident and verdict gauges for drift

## Status

Accepted.

## Context

Thresholds that worked on one traffic mix can raise many false alarms on
another. The only way to see it was to list incidents by hand. Labels arrive
from the CLI and the API, not from the worker, so the worker cannot count them
as they happen.

## Decision

- The worker reports two gauges on `/metrics`:
  - `rolda_incidents{agent,rule}`: incidents stored.
  - `rolda_incidents_labeled{agent,rule,verdict}`: incidents with a human
    label, by verdict.
  The false-alarm share of an agent is the second with
  `verdict="false_alarm"` divided by the first.
- They are gauges read from PostgreSQL, not counters, because a relabel moves
  an incident from one verdict to another. `Metrics.replace` swaps all series
  of a gauge so a stale one disappears.
- Judge labels are left out. Drift is about what people confirmed.
- The counts are read at most every 30 seconds, at the end of a window. A
  failing read is logged and never fails the window.
- The agent name comes from trace content, which is untrusted. The 100 agents
  with the most incidents keep their name and the rest are folded into
  `agent="other"`, so a flood of made-up names cannot grow the series without
  limit.
- The counts come from a new read port, `IncidentStats`, with an in-memory
  and a PostgreSQL adapter.

## Consequences

- Only the leader runs windows, so only the leader exports these gauges. Query
  them with `max by (agent, rule) (...)` over the replicas.
- The counts cover all incidents, not a time window. To see change over time,
  use the metric's history in Prometheus.
- Nothing alerts on these gauges. They are for a person to look at.
- The PostgreSQL adapter passed its integration test on the Compose stack
  (2026-11-30). The gauges have not been read from a running worker's
  `/metrics`.
