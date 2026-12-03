# Changelog

All notable changes are listed here. The project follows
[Semantic Versioning](https://semver.org) and
[PEP 440](https://peps.python.org/pep-0440/) for pre-releases.

## Unreleased

Tools to calibrate the rules and to measure the judge on real data. They are
tested with simulated and in-memory data only. None of them has run on a real
agent, so no threshold, false-positive rate or kappa is published.

### Added

- `rolda review` and `rolda review-sample`: a human marks traces that no rule
  flagged as `clean` or `missed_failure` (migration 007, ADR 0022).
- `rolda export-set --kind control|replay`: the confirmed benign traces and
  the confirmed failures, as JSONL. The eval case has a version 2 for traces
  with no incident.
- `rolda calibrate`: proposes thresholds that keep the share of flagged benign
  traces under a target, and shows what that costs in known failures
  (ADR 0023).
- The judge answers fixed questions per rule and code decides the verdict
  (ADR 0024). `judge-eval` prints the uncertain rate.
- `judge-eval` prints a 95% bootstrap interval for kappa, resampled by trace
  (ADR 0025).
- Gauges `rolda_incidents` and `rolda_incidents_labeled`, by agent, to watch
  false alarms drift (ADR 0026).
- `judge-eval` prints TPR and TNR with Wilson intervals and warns when the
  judge is no better than chance (ADR 0027).
- Label source `simulator` and `export-evals --source` (default `human`), so
  labels from simulated truth stay out of human exports (ADR 0028).
- `judge-eval --split dev|test` and `--dev-share`: a fixed split of cases by
  trace id, to tune a prompt on one set and report on the other (ADR 0029).

### Changed

- The judge no longer returns a verdict. A reply with a `verdict` field is
  invalid and counts as `uncertain`.
- `judge-eval` skips cases with no rule.
- `export-set` chooses whole traces: a trace with any human `failure` label
  is only in the replay set, and a trace is in the control set only when it is
  confirmed benign. It prints the number of traces included and excluded.
  Export control and replay files again: older ones may hold a trace in both
  (ADR 0030).
- Kappa is undefined, not 1.0, when one class fills every label. `judge-eval`
  refuses human labels with one class and counts the minimum of cases on
  scored cases, not `uncertain` ones (ADR 0027).

## 0.1.0rc1 (pre-release)

The MVP is built and tested, but it is **not yet validated on a real agent**.
Read [docs/STATUS.md](docs/STATUS.md) for what is proven and what is not
before relying on it. In particular, the judge has never been measured against
human labels, so no kappa is published, which the plan asks for before 0.1.0.

### Added

- OTLP ingestion through the OpenTelemetry Collector into ClickHouse, and a
  normalization boundary for the GenAI conventions.
- Six detection rules: span errors, tool loops, and outliers in latency and
  tokens, per trace and per span, with thresholds settable per rule.
- Idempotent incidents in PostgreSQL with a probable cause and a signature.
- Alerts by generic webhook, Slack, Google Chat and Teams, with a per-channel
  outbox and retry.
- Human labels, a JSONL export of evals, an Anthropic judge adapter and a
  command that measures Cohen's kappa.
- An HTTP API with a bearer token.
- Versioned schema migrations, a worker checkpoint, a leader lock, sharding by
  trace id, a readiness probe and Prometheus metrics.
- A container image, Docker Compose services and Kustomize manifests for
  Kubernetes, with an optional bearer token on the OTLP receiver.

### Known limits

- Thresholds were calibrated on simulated data only.
- The Kubernetes tests ran on one local node with throwaway databases.
- The OTLP token is shared and travels in clear text without TLS.
- There is no web interface and no published container image.

See the architecture decisions in [docs/adr](docs/adr/README.md).
