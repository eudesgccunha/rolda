# 0023. Calibrating thresholds against a control set

## Status

Accepted.

## Context

ADR 0009 says the thresholds are a starting point and should be checked on
real data. There was no way to ask "at what threshold do my confirmed benign
traces stop being flagged?". People would change the environment variables by
feel.

## Decision

`rolda calibrate --control FILE [--replay FILE] [--target 0.05]
[--min-traces 30]` proposes thresholds and prints them as environment
variables. It never writes configuration.

- The input is the control set from ADR 0022. Only its trace ids are used. The
  spans are read from the span store, so the agent name and the tool
  arguments are the ones the worker sees. The eval file does not hold them,
  and without the agent name the outlier rules would never fire and the
  false-positive rate would look better than it is.
- The rules that run are the real ones. A copy of their logic would drift.
- The start is the thresholds in force: the environment of the process, not
  the code defaults.
- It only tightens. Each step raises the rule that flags the most benign
  traces: 0.5 for a z-score (up to 12), 1 for `ROLDA_TOOL_LOOP_REPEATS` (up to
  20). It stops when the flagged traces are at most `floor(target * n)`.
  Raising never lowers a threshold, because a small control set cannot justify
  making a rule more sensitive.
- Flags are counted after the redundancy filter, as in the worker (a trace
  with an error or a loop does not also blame its outlier rules).
- The baseline is the 7 day history, built as the worker builds it. It
  includes the control traces themselves, as in production.
- It needs at least 30 confirmed benign traces. Traces whose spans are gone
  are skipped and counted in the output.
- The report shows the flagged count before and after, a 95% Wilson upper
  bound for the rate, the flagged count by rule and, with `--replay`, how many
  known failures are still flagged before and after.
- Exit code: 0 target met, 1 bad input or too few traces, 2 usage error,
  3 target not met. A rule with no threshold, such as `span_error`, can leave
  the target out of reach.
- Presumed benign traces (no incident, no review) are not used to bound the
  rate. They passed the current rules unflagged by construction, so any equal
  or stricter threshold also leaves them unflagged. The number would always be
  zero and would mislead.

## Consequences

- With 30 to 100 traces the upper bound is wide (0 of 40 flagged still allows
  a rate near 9%). The report shows it so a small set is not mistaken for
  proof.
- Tightening can lose real failures. The replay recall shows by how much.
- Thresholds are per rule, not per agent. An agent with an odd baseline can
  still be noisy.
- Verified with in-memory data only. It has not run on a real store.
