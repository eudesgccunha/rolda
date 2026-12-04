"""The adapters the entrypoints share, built from the settings."""

import pytest

from rolda.entrypoints import wiring
from rolda.entrypoints.settings import SettingsError, load_settings

ENV = {
    "POSTGRES_USER": "u",
    "POSTGRES_PASSWORD": "p",
    "CLICKHOUSE_USER": "c",
    "CLICKHOUSE_PASSWORD": "q",
}


def test_every_configured_url_gets_its_channel_in_order() -> None:
    settings = load_settings(
        ENV
        | {
            "ROLDA_TEAMS_WEBHOOK_URL": "https://teams.example",
            "ROLDA_WEBHOOK_URL": "https://hook.example",
            "ROLDA_SLACK_WEBHOOK_URL": "https://slack.example",
        }
    )

    names = [alerter.name for alerter in wiring.alerters(settings)]

    assert names == ["webhook", "slack", "teams"]


def test_no_url_means_no_channel() -> None:
    assert wiring.alerters(load_settings(ENV)) == []


def test_the_pool_takes_its_size_from_the_settings_and_starts_closed() -> None:
    settings = load_settings(ENV | {"ROLDA_POSTGRES_POOL_SIZE": "3"})

    pool = wiring.postgres_pool(settings)

    assert (pool.min_size, pool.max_size, pool.closed) == (1, 3, True)


@pytest.mark.parametrize(
    "build", [wiring.label_store, wiring.incident_store, wiring.review_store]
)
def test_a_postgres_store_needs_only_postgres_variables(build: object) -> None:
    env = {k: v for k, v in ENV.items() if k.startswith("POSTGRES")}

    assert callable(build)
    assert build(env) is not None


def test_the_span_source_needs_the_clickhouse_variables() -> None:
    with pytest.raises(SettingsError, match="CLICKHOUSE_USER"):
        wiring.span_source({"POSTGRES_USER": "u", "POSTGRES_PASSWORD": "p"})
    assert wiring.span_source(ENV) is not None
