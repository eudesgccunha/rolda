# 0025. Bootstrap interval for kappa, by trace

## Status

Accepted.

## Context

`judge-eval` printed one kappa. With 30 to 100 labeled cases a single number
hides how little it tells. Several cases can also come from one trace (one per
rule), so they are not independent.

## Decision

- `judge-eval` also prints a 95% percentile interval for kappa. It resamples
  whole traces with replacement, never single cases, and recomputes kappa on
  the pooled cases each time.
- `--bootstrap N` sets the number of resamples. The default is 1000 and 0
  turns the interval off.
- The draws come from a SHA-256 stream of the seed and a counter, not from
  `random`. The same seed gives the same interval, and no pseudo-random
  generator is involved.
- The interval is left out when fewer than 2 traces were scored.
- The minimum of 30 cases, and `uncertain` left out of kappa, are unchanged
  (ADR 0008).

## Consequences

- The interval will be wide on a small set. That is information, not a flaw.
- The plan (SPEC section 6) asks for kappa above 0.6. This ADR does not change
  that gate. An open question for the maintainer: judge it on the lower end of
  the interval, not the point value. With 30 to 100 cases a point value of 0.6
  can have a lower end far below it.
- Resampling traces assumes traces are independent of each other. Traces of
  one long session are not, and the interval does not account for that.
