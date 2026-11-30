# Rolda domain language

Terms used in the specification, the code and the decision records. This file
is a glossary only. Decisions live in `docs/adr/`.

## Core terms

**Trace**
: One run of an agent, made of spans that share a trace id. The unit that
rules score and that incidents point at.

**Incident**
: A finding by one rule on one trace. Unique per trace and rule.

**Label**
: A verdict on one incident, from one source (human or judge).

**Verdict**
: `failure`, `false_alarm` or `uncertain`. `uncertain` is not a weak
`false_alarm`: it means no decision, and it never counts as agreement.

**Review**
: A human verdict on a trace that has no incident: `clean`, or
`missed_failure` when a failure escaped every rule. One per trace.

## Benign traces

A trace is benign when the agent did nothing wrong in it. Rolda knows this at
three levels of certainty. Never mix them.

**Confirmed benign**
: A trace with an incident that a human labeled `false_alarm`, or a trace that
a human reviewed and marked clean.

**Presumed benign**
: A trace with no incident and no human review. It may hide a failure that no
rule caught, so it only gives an upper bound.

**Unknown**
: Every other trace: with an incident not yet labeled, or labeled `uncertain`.

## Measurement

**False-positive target**
: The share of benign traces that a rule set may flag. Thresholds are tuned to
meet it.

**Control set**
: A fixed set of confirmed benign traces, kept apart from the data used to
tune thresholds. It measures the false-positive rate.

**Replay set**
: A fixed set of traces with a human `failure` label. It measures how many
known failures the rules still catch.

**Drift**
: A change in how often an agent's incidents are false alarms. Watched by
comparing human-confirmed false alarms with all incidents, per agent.

**Uncertain rate**
: The share of judge answers that are `uncertain`. Reported next to kappa,
because a judge that abstains often can look good on agreement.
