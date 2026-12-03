# Rolda

Open source, self-hosted observability for AI agents in production.

Rolda receives OpenTelemetry traces from your agents, detects failures
(errors, tool loops, slow or token-hungry runs), alerts your team, points at
the probable cause and turns confirmed failures into eval cases.

> **Status: v0.1, pre-release.** The MVP is built and tested, but it has not
> been validated on a real agent yet. Read [docs/STATUS.md](docs/STATUS.md)
> for what is proven and what is not before relying on it.

## What it does

- **Ingests** OTLP traces (gRPC and HTTP) through the standard
  OpenTelemetry Collector into ClickHouse.
- **Detects** with deterministic rules: span errors, tool loops, and
  outliers in latency and tokens, per trace and per span.
- **Records incidents** in PostgreSQL, one per trace and rule, so
  reprocessing never duplicates them.
- **Explains** each incident with the path from the root span to the
  culprit and a signature that groups similar failures.
- **Alerts** through a generic webhook, Slack, Google Chat or Teams.
- **Collects labels** from humans (and optionally a judge) and exports
  them as an eval file in JSONL.
- **Calibrates** thresholds against traces a human confirmed benign, and
  reports how often an agent's incidents turn out to be false alarms.
- **Serves an HTTP API** to list incidents, read a trace's behavior and
  record labels.

It reads behavior: spans, tools, status, tokens and durations. Prompt and
response content is not stored or used. A span's error message is kept in the
incident and shown in alerts and the API, unredacted, so keep secrets out of
your error messages.

```mermaid
flowchart LR
    A[Your agents] -->|OTLP| C[OTel Collector]
    C --> CH[(ClickHouse)]
    CH --> W[worker: rules]
    W --> PG[(PostgreSQL)]
    W --> N[Alerts]
    PG --> API[HTTP API]
    CH --> API
```

## Quick start

You need Docker with Compose, and [uv](https://docs.astral.sh/uv/) with
Python 3.12 or newer to run the tests and tools.

```bash
git clone https://github.com/eudesgccunha/rolda.git
cd rolda/deploy/compose
cp .env.example .env     # then set real passwords and a long API token
docker compose --profile app up -d --build --wait
curl http://127.0.0.1:8000/health   # liveness
curl http://127.0.0.1:8000/ready    # checks both databases
```

This starts ClickHouse, PostgreSQL, the Collector (OTLP on `127.0.0.1:4317`
and `4318`), the worker and the API. `docker compose up` without
`--profile app` starts only the infrastructure. If port 8000 is taken, set
`ROLDA_API_HOST_PORT`.

Point your agent's OTLP exporter at `http://127.0.0.1:4318/v1/traces`. To require
a bearer token, set `COLLECTOR_CONFIG=collector.auth.yaml` and
`ROLDA_OTLP_TOKEN` in `.env` (ADR 0021). See
[docs/instrumentation.md](docs/instrumentation.md) for the attributes Rolda
reads. To try it without an agent, run the simulated one:

```bash
uv run --no-project \
  --with opentelemetry-sdk \
  --with opentelemetry-exporter-otlp-proto-http \
  python examples/support_agent/run.py
```

Its model is simulated and its tools are real code. See
[examples/support_agent/README.md](examples/support_agent/README.md).

## Using it

List incidents (the token is `ROLDA_API_TOKEN` from your `.env`):

```bash
curl -H "Authorization: Bearer $ROLDA_API_TOKEN" \
  "http://127.0.0.1:8000/incidents?limit=10"
```

Label an incident, export the labeled set and measure the judge:

```bash
uv run python -m rolda.entrypoints.cli label <trace_id> <rule> failure --reason "real outage"
uv run python -m rolda.entrypoints.cli export-evals --out evals.jsonl
ANTHROPIC_API_KEY=... uv run python -m rolda.entrypoints.cli judge-eval --evals evals.jsonl
```

The CLI needs the same `POSTGRES_*` and `CLICKHOUSE_*` variables as the
worker in the environment.

`export-evals` exports labels from one source, `human` by default. Use
`--source` to export `judge` or `simulator` labels (ADR 0028).

`judge-eval` needs at least 30 scored cases (`uncertain` answers do not
count) and human labels of both classes, because kappa on less means nothing.
It prints kappa with a 95% bootstrap interval (`--bootstrap N`, default 1000,
0 turns it off), the true positive and true negative rates with 95% Wilson
intervals, and the share of answers that were `uncertain`. It warns when the
judge is no better than chance (ADR 0027).

To tune the judge's prompt, run `judge-eval --split dev`, and report the final
numbers from `--split test`. The split is fixed by trace id, `--dev-share`
sets its size (default 0.5), and the minimum applies to each set (ADR 0029).

### Calibrating the rules

The defaults come from simulated data. To check them on your own traffic, a
person has to say which traces are fine:

```bash
CLI="uv run python -m rolda.entrypoints.cli"
$CLI review-sample --n 30 --hours 24      # traces no rule flagged, with their behavior
$CLI review <trace_id> clean              # or: missed_failure
$CLI export-set --kind control --out control.jsonl
$CLI export-set --kind replay  --out replay.jsonl
$CLI calibrate --control control.jsonl --replay replay.jsonl --target 0.05
```

`export-set` chooses whole traces. A trace with any `failure` label, or a
`missed_failure` review, goes only to the replay set. A trace goes to the
control set only if every incident is labeled `false_alarm`, or it has no
incident and was reviewed `clean` (ADR 0030). The command prints how many
traces it included and left out.

`calibrate` prints the environment variables to set and never changes
anything itself. It needs at least 30 confirmed benign traces, shows an upper
bound for the false-positive rate (a small set gives a wide one), and shows
how many known failures the new thresholds still catch. Exit code 3 means the
target cannot be met, for example because `span_error` flags benign traces.
See ADR 0022 and ADR 0023. Calibration has not run on a real agent yet.

### Watching false alarms

The worker's `/metrics` has `rolda_incidents{agent,rule}` and
`rolda_incidents_labeled{agent,rule,verdict}` (human labels only). Divide the
`false_alarm` series by the first to see the false-alarm share per agent. Only
the leader worker reports them, so read them with `max by (agent, rule)`
(ADR 0026).

## Configuration

Everything comes from the environment. Secrets never go in the repository.

| Variable | Default | Meaning |
|---|---|---|
| `CLICKHOUSE_USER`, `CLICKHOUSE_PASSWORD` | required | ClickHouse credentials |
| `POSTGRES_USER`, `POSTGRES_PASSWORD` | required | PostgreSQL credentials |
| `ROLDA_API_TOKEN` | required for the API | Bearer token, at least 16 characters |
| `ROLDA_API_HOST`, `ROLDA_API_PORT` | `127.0.0.1`, `8000` | API bind address |
| `ROLDA_API_DOCS` | `false` | Serve the OpenAPI docs |
| `ROLDA_WINDOW_SECONDS`, `ROLDA_INTERVAL_SECONDS` | `300`, `60` | Worker first-run lookback and period |
| `ROLDA_MAX_CATCHUP_SECONDS`, `ROLDA_CHUNK_SECONDS` | `86400`, `3600` | Longest outage the worker catches up on, and the size of each catch-up step |
| `ROLDA_CLICKHOUSE_HOST/PORT`, `ROLDA_POSTGRES_HOST/PORT` | loopback | Database addresses |
| `COLLECTOR_CONFIG`, `ROLDA_OTLP_TOKEN` | `collector.yaml`, none | Compose: `collector.auth.yaml` plus a token requires a bearer token on OTLP |
| `ROLDA_JUDGE_MODEL` | `claude-haiku-5-5` | Model for `judge-eval` |
| `ROLDA_STATUS_HOST`, `ROLDA_STATUS_PORT` | `127.0.0.1`, `9100` | Worker `/healthz` and `/metrics` |
| `ROLDA_POSTGRES_POOL_SIZE` | `5` | Most PostgreSQL connections per process |
| `ROLDA_SHARD_COUNT`, `ROLDA_SHARD_INDEX` | `1`, `0` | Split traces between workers. The index can be `auto` (pod ordinal) |

Alert channels. Each is optional and must be an http or https URL. These
URLs are secrets, and Rolda never logs them.

| Variable | Channel |
|---|---|
| `ROLDA_WEBHOOK_URL` | Generic JSON webhook |
| `ROLDA_SLACK_WEBHOOK_URL` | Slack incoming webhook |
| `ROLDA_GOOGLE_CHAT_WEBHOOK_URL` | Google Chat incoming webhook |
| `ROLDA_TEAMS_WEBHOOK_URL` | Teams Workflows webhook (Adaptive Card) |

Detection thresholds. The defaults come from simulated data, so check them
on your own traces. Lower values catch more and raise more false alarms.

| Variable | Default | Meaning |
|---|---|---|
| `ROLDA_Z_THRESHOLD` | 3.5 | Shared robust z-score threshold |
| `ROLDA_Z_LATENCY` | shared | Whole-trace latency |
| `ROLDA_Z_SPAN_LATENCY` | 3.0 | One slow model or tool call |
| `ROLDA_Z_TOKENS` | shared | Tokens of a whole trace |
| `ROLDA_Z_SPAN_TOKENS` | shared | Tokens of one model call |
| `ROLDA_MIN_SAMPLES` | 30 | History needed before an outlier rule runs |
| `ROLDA_TOOL_LOOP_REPEATS` | 3 | Same tool and arguments this many times is a loop |

## Kubernetes

Kustomize manifests for the API, the sharded worker and a collector with a disk
queue are in [`deploy/k8s`](deploy/k8s/README.md). They do not include the
databases. See ADR 0020 for what was tested and what was not.

## Security

- Every Compose port is bound to `127.0.0.1`. The databases have no network
  authentication, so keep them off public networks. The OTLP receiver can
  require a bearer token (on by default in Kubernetes), but it travels in
  clear text without TLS.
- The API needs a bearer token and refuses to start without one. Put TLS in
  front of it before exposing it.
- Trace content is untrusted input. It may contain prompt injection, so it
  is stored and shown as data, never run, and it reaches the judge only as
  delimited data with a validated answer.
- Queries are parameterized. Images and CI actions are pinned by digest or
  commit.

To report a vulnerability, read [SECURITY.md](SECURITY.md).

## Development

```bash
uv sync --locked
uv run ruff format --check . && uv run ruff check .
uv run mypy && uv run bandit -c pyproject.toml -r src
uv run pytest                    # unit tests
uv run pytest -m integration     # needs the Compose stack and its env vars
```

Read [CONTRIBUTING.md](CONTRIBUTING.md), the
[Code of Conduct](CODE_OF_CONDUCT.md) and [AGENTS.md](AGENTS.md) (the
rules for coding agents, which humans can follow too).

## Documentation

- [docs/STATUS.md](docs/STATUS.md): what works, what is proven, what is next
- [docs/SPEC.md](docs/SPEC.md): the MVP plan ([Portuguese original](docs/SPEC.pt-BR.md))
- [docs/adr/](docs/adr/README.md): architecture decisions
- [GLOSSARY.md](GLOSSARY.md): the terms used in the code and the docs
- [docs/instrumentation.md](docs/instrumentation.md): instrumenting an agent

## License

Rolda is licensed under the [Apache License 2.0](LICENSE). It includes an
express patent grant. Contributions are accepted under the same license.
