# 0022. Review of unflagged traces, control set and replay set

## Status

Accepted.

## Context

Thresholds were calibrated on simulated data (ADR 0009). To calibrate them on
real data, Rolda needs traces that a human confirmed as benign, and a fixed set
of known failures to check that tightening does not lose them.

Labels belong to incidents (`trace_id` and `rule`). A trace that no rule
flagged has no incident, so a human could not say anything about it. The only
benign traces Rolda could name were incidents someone called `false_alarm`,
which are traces the rules already flagged. A set built from them alone is
biased: it never contains a trace the rules were right to ignore, and it cannot
show a failure the rules missed.

## Decision

- A new table `trace_reviews` (migration 007) keeps one human review per
  trace: `clean` or `missed_failure`. A trace that has an incident is labeled
  with `rolda label` instead, and `rolda review` refuses it.
- `rolda review-sample` picks traces from a time window that have no incident
  and no review. The order comes from a hash of the seed and the trace id, so
  the same seed gives the same sample. It prints the behavior of each trace
  (spans, tools, status, tokens, durations), never prompts or messages.
- `rolda export-set --kind control|replay` writes a JSONL file.
  - Control set: incidents a human labeled `false_alarm`, plus traces
    reviewed `clean`.
  - Replay set: incidents a human labeled `failure`, plus traces reviewed
    `missed_failure`.
  - Judge labels never count. A set holds what a person confirmed.
- The eval case gets a version 2 for traces with no incident. `rule` is empty
  and `label` is `clean` or `failure`. Lines with an incident stay version 1,
  so existing exports and the golden file do not change. The parser rejects
  combinations that no review can produce.
- `rolda judge-eval` skips cases with no rule, because the judge examines a
  rule's finding and there is none.
- The three levels of "benign" (confirmed, presumed, unknown) are defined in
  `GLOSSARY.md`.

## Consequences

- The control set is only as good as the reviews. Reviewing needs a person to
  read the behavior of each sampled trace.
- Reviews of unflagged traces give the first honest measure of what the rules
  miss. Until someone runs `review-sample`, the replay set holds only failures
  the rules already found.
- The review store and migration 007 passed their integration test on the
  Compose stack (2026-11-30). No real trace has been reviewed yet.
