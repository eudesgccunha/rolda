# 0027. TPR and TNR, and kappa left undefined for one class

## Status

Accepted. It updates ADR 0008 and ADR 0025. The rest of both stands.

## Context

Two cases gave a misleading `judge-eval` report.

- A judge that always answered `failure`, scored on human labels that were all
  `failure`, got kappa 1.0. Chance agreement was already 1.0, so kappa has no
  meaning there.
- The minimum of 30 cases was checked before `uncertain` answers were left
  out. A judge that answered `uncertain` for 29 of 30 cases got a kappa from
  one case.

Kappa alone also hides which kind of error the judge makes.

## Decision

- `cohen_kappa` returns `None` when chance agreement is 1.0. The bootstrap
  skips resamples with that result.
- `judge-eval` refuses the run when the human labels of the scored cases have
  one class only, and tells the user both classes are needed.
- The minimum of cases counts the scored cases, not the cases read. The check
  on cases read stays, so a file that is too small is refused before any judge
  call is paid for.
- The report adds the true positive rate and the true negative rate, with the
  failure as the positive class, each with a 95% Wilson interval.
- The report warns when TPR plus TNR is 1 or less: the judge is no better than
  chance.

## Consequences

- The judge is called for every case before the scored minimum can fail, so a
  run with many `uncertain` answers still costs its calls.
- The `judgy` library estimates a success rate. Invert the classes before
  using its correction with these rates.
- The Wilson interval is a second copy of `detection/calibrate.py`'s upper
  bound. Merge them if a third use appears.
