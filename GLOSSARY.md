# Rolda domain language

Terms used in the specification, the code and the decision records. This file
is a glossary only. Decisions live in `docs/adr/`.

## Core terms

**Trace**
: One run of an agent, made of spans that share a trace id. The unit that
rules score and that incidents point at.

**Rule**
: A deterministic check that reads one trace and the agent's baseline and
reports findings.

**Finding**
: Suspicious behaviour that a rule reports on one trace, before it is stored.

**Suppression**
: Dropping the outlier findings of a trace that has an error or a loop,
because that already explains them.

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
: A trace that a human judged as a whole to have no failure: every one of its
incidents is labeled `false_alarm`, or it has no incident and a human reviewed
it and marked it clean. Never a confirmed failure.

**Presumed benign**
: A trace with no incident and no human review. It may hide a failure that no
rule caught, so it only gives an upper bound.

**Unknown**
: Every trace that is not confirmed benign, presumed benign or a confirmed
failure. For example, one with an incident not yet labeled or labeled
`uncertain`, even if it was reviewed clean before that incident appeared.

**Confirmed failure**
: A trace with at least one incident that a human labeled `failure`, or a trace
that a human reviewed as `missed_failure`. Other labels on the same trace do
not cancel it.

**Trace standing**
: What human judgement says about a whole trace: confirmed failure, confirmed
benign, presumed benign or unknown. A trace has exactly one.

## Measurement

**False-positive target**
: The share of benign traces that a rule set may flag. Thresholds are tuned to
meet it.

**Control set**
: A fixed set of confirmed benign traces, kept apart from the data used to
tune thresholds. It measures the false-positive rate.

**Replay set**
: A fixed set of confirmed failures. It measures how many of these traces the
rules still flag.

**Drift**
: A change in how often an agent's incidents are false alarms. Watched by
comparing human-confirmed false alarms with all incidents, per agent.

**Uncertain rate**
: The share of judge answers that are `uncertain`. Reported next to kappa,
because a judge that abstains often can look good on agreement.
