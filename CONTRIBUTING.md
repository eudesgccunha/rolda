# Contributing to Rolda

Thanks for your interest. Rolda is pre-release, so the most useful
contributions right now are bug reports, traces from real agents (with
content removed) and small, well-tested changes.

This project follows the [Code of Conduct](CODE_OF_CONDUCT.md).

## Set up

You need Python 3.12 or newer, [uv](https://docs.astral.sh/uv/) and, for the
integration tests, Docker with Compose.

```bash
uv sync --locked
uv run ruff format --check . && uv run ruff check .
uv run mypy && uv run bandit -c pyproject.toml -r src
uv run pytest
```

All of these must pass before you open a pull request. CI runs the same
commands on Python 3.12.

The integration tests need the Compose stack and its environment variables:

```bash
cd deploy/compose && cp .env.example .env   # set real values
docker compose up -d --wait
cd ../.. && set -a && . deploy/compose/.env && set +a
uv run pytest -m integration
```

## How to work

1. Search the open and closed issues. Open an issue for anything bigger than
   a small fix, so we agree on the approach first, and wait for a maintainer
   to agree before you write code. Questions go to
   [Discussions](https://github.com/eudesgccunha/rolda/discussions).
2. Fork the repository and branch from `develop`. Open the pull request
   against `develop`, never `main`. A maintainer approves every pull request,
   and CI from a fork runs only after a maintainer approves it.
3. Write the failing test first, then the smallest change that passes it.
4. Keep pull requests small, ideally under 400 changed lines.
5. If the change affects the architecture, a dependency or a security
   property, add an ADR in `docs/adr/` and list it in `docs/adr/README.md`.
6. If you change what is built or verified, update `docs/STATUS.md`.

## Rules that are not negotiable

- Domain code does not import FastAPI, database drivers or LLM SDKs.
  Adapters do, and they are wired at the entry points.
- Raw OpenTelemetry attributes are read only in `traces/normalize.py`.
- Trace content is untrusted input. Never execute it, and give it to the
  judge only as delimited data.
- No secrets in the repository. Use environment variables.
- Parameterized queries only.
- Do not weaken lint, type, security or test settings, and do not skip or
  delete a failing test to get CI green.
- Ask before adding a dependency, and commit `uv.lock` with it.
- Pin GitHub Actions and container images by digest or commit SHA.

## Using AI to write a contribution

AI assistance is fine. Submitting what you do not understand is not. You must
be able to explain what your change does and how it fits the rest of the
system, or the pull request will be closed.

- Say in the pull request whether an agent wrote part of it, and which model
  and harness.
- Write the summary in your own words.
- Open a pull request only for a problem you hit or for work a maintainer
  asked for. Do not batch pull requests from a list of issues.
- Keep issues short: one problem per issue, steps to reproduce first.

## License

By contributing you agree that your contribution is licensed under the
[Apache License 2.0](LICENSE), as the rest of the project.

## Reporting security issues

Do not open a public issue. See [SECURITY.md](SECURITY.md).

## Working with coding agents

[AGENTS.md](AGENTS.md) holds the rules for coding agents. They apply to
humans too.
