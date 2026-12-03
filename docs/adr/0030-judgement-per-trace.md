# 0030. Human judgement is decided per trace

## Status

Accepted. It updates ADR 0022.

## Context

Labels belong to incidents, but the control and replay sets are used per
trace. Building the sets label by label put one trace with both a `failure`
and a `false_alarm` label in both sets. A review marked clean also stayed in
force after a new incident appeared on the trace.

## Decision

- A trace is a confirmed failure if any incident has a human `failure` label,
  or its review says `missed_failure`. This wins over everything else.
- Otherwise, a trace with incidents is confirmed benign only if every one has
  a human `false_alarm` label. If not, it is unknown. A clean review does not
  count once the trace has an incident.
- A trace with no incident is confirmed benign if reviewed clean, and
  presumed benign if not reviewed.
- Only labels with source `human` count.
- The replay set still measures recall per trace: a confirmed failure counts
  as flagged if any rule fires on it.

## Consequences

- The control set can shrink, possibly below the 30 traces that `calibrate`
  requires by default.
- Control and replay files exported earlier must be exported again.
- Recall per trace can hide a rule that stopped firing, when another rule
  still fires on the same trace.
- A failure that no rule caught cannot be recorded on a trace that has
  incidents. This is a known limitation.
