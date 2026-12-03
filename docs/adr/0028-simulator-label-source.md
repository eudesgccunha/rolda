# 0028. A label source for simulated truth

## Status

Accepted. It extends ADR 0008 and ADR 0007.

## Context

`examples/support_agent/label_from_truth.py` wrote labels with source `human`.
`export-evals` exports every `human` label, so labels taken from a simulator's
ground truth ended up in the same file as labels from a person. A judge scored
on that file measured the simulator, not agreement with a human.

## Decision

- `LabelSource` gains `simulator`. Migration 008 widens the check on
  `labels.source` to `human`, `judge` and `simulator`.
- `export-evals` takes `--source`. The default is `human`, so a plain export
  never contains simulator labels.
- `label_from_truth.py` writes source `simulator`.
- No change to the export format. An export file holds one source, so
  `judge-eval` has no mixed file to warn about.

## Consequences

- Rows already written by `label_from_truth.py` keep source `human`. Relabel
  them with the script, or delete them, before a real export.
- `export-set` and the gauges still count `human` only. Simulator labels never
  reach calibration or drift counts.
