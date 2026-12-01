# 0029. A dev and test split of eval cases, by trace

## Status

Accepted. It extends ADR 0008 and ADR 0025.

## Context

A judge prompt tuned on the same cases that report its kappa gives a number
that is too good. With 30 to 100 cases there is no spare data, so the split
has to be fixed before the first tuning round and must not move when new
labels arrive.

## Decision

- The split is a function of the trace id: a SHA-256 hash of it, read as a
  position between 0 and 1, goes to `dev` below `--dev-share` (default 0.5) and
  to `test` above it.
- It is by trace, not by case, so the cases of one trace stay in one set.
  This matches the resampling by trace of ADR 0025.
- The export format does not change. The split is computed when `judge-eval`
  reads the file, so older files and new labels need no migration.
- `judge-eval --split dev|test` keeps only that set and prints which one it
  used. Tune the prompt on `dev`. Report the final kappa, TPR and TNR on
  `test`.

## Consequences

- Changing `--dev-share` moves traces between sets. A trace in dev at a small
  share stays in dev at a larger one, but a number tuned at one share is not
  comparable to a number at another. Fix the share once.
- Each set is smaller than the file, so the minimum of 30 scored cases and the
  two-class rule of ADR 0027 apply to each set. A small file may not support
  both.
- Nothing stops a person from running `--split test` while tuning. The flag
  shows which set a number came from. It does not enforce the discipline.
