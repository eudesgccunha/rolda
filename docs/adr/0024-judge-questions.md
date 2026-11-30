# 0024. The judge answers fixed questions and code decides

## Status

Accepted. It replaces the answer format of ADR 0008. The rest of ADR 0008
stands: the judge sees behavior only, trace content is delimited data, and an
invalid answer is `uncertain`.

## Context

The judge returned a verdict itself. One call with one rubric gives one noisy
verdict, with no way to see why two runs disagree, and a model that can be
steered by trace content decides the outcome directly.

## Decision

- Each rule has a short, fixed list of yes/no questions (`judge/graph.py`).
  The model answers each with `yes`, `no` or `unsure`, and a one sentence
  reason, in a single call.
- Each question knows which answer points to a real failure.
- Code combines the answers. The verdict is `failure` only when every answer
  points to failure, `false_alarm` only when every answer points the other
  way, and `uncertain` otherwise. One `unsure` is enough for `uncertain`.
- The model no longer returns a verdict. A reply with a `verdict` field, a
  missing or extra question id, or a value other than yes, no or unsure is
  invalid and becomes `uncertain`.
- Questions per rule (a first draft):
  - `span_error`: `unrecovered`, `blocks_result`.
  - `tool_loop`: `no_progress`, `retrying_errors`.
  - The four outlier rules: `extra_work`, `one_span_dominates`.
  - Any other rule: `real_failure`.
- The questions are constants in the code. No trace content goes into them.
- `rolda judge-eval` prints the uncertain rate next to kappa. A judge that
  abstains often can look good on agreement, and ADR 0008 already kept
  `uncertain` out of kappa.

## Consequences

- The cost per trace is unchanged: one call.
- Requiring all answers to agree makes `uncertain` more common. That is the
  intended trade: fewer confident mistakes, more work for a person.
- The questions are untested against a real model. Some may not be answerable
  from behavior alone (`blocks_result`, for one). Tune them on cases kept
  apart from the ones used to measure kappa, as the plan says.
- No kappa is published, as before.
