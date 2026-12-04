"""Build the adapters the entrypoints share from the settings.

The adapters are imported inside each function, so a command loads only the
database driver it needs.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import TYPE_CHECKING

from rolda.entrypoints.settings import (
    Settings,
    load_postgres_dsn,
    load_settings,
)

if TYPE_CHECKING:
    from psycopg_pool import AsyncConnectionPool

    from rolda.adapters.clickhouse import ClickHouseSpanSource
    from rolda.adapters.postgres import (
        PostgresIncidentStore,
        PostgresLabelStore,
        PostgresReviewStore,
    )
    from rolda.alerts import Alerter


def postgres_pool(settings: Settings) -> AsyncConnectionPool:
    """A closed pool. The caller opens and closes it."""
    from psycopg_pool import AsyncConnectionPool

    return AsyncConnectionPool(
        settings.postgres_dsn,
        min_size=1,
        max_size=settings.postgres_pool_size,
        open=False,
    )


def alerters(settings: Settings) -> list[Alerter]:
    """One alerter for each channel that has a URL."""
    from rolda.adapters.webhook import (
        GoogleChatAlerter,
        SlackAlerter,
        TeamsAlerter,
        WebhookAlerter,
    )

    channels: list[tuple[str | None, Callable[[str], Alerter]]] = [
        (settings.webhook_url, WebhookAlerter),
        (settings.slack_webhook_url, SlackAlerter),
        (settings.google_chat_webhook_url, GoogleChatAlerter),
        (settings.teams_webhook_url, TeamsAlerter),
    ]
    return [build(url) for url, build in channels if url]


def label_store(env: Mapping[str, str]) -> PostgresLabelStore:
    """The label store, for commands that need no ClickHouse."""
    from rolda.adapters.postgres import PostgresLabelStore

    return PostgresLabelStore(load_postgres_dsn(env))


def incident_store(env: Mapping[str, str]) -> PostgresIncidentStore:
    """The incident store, for commands that need no ClickHouse."""
    from rolda.adapters.postgres import PostgresIncidentStore

    return PostgresIncidentStore(load_postgres_dsn(env))


def review_store(env: Mapping[str, str]) -> PostgresReviewStore:
    """The review store, for commands that need no ClickHouse."""
    from rolda.adapters.postgres import PostgresReviewStore

    return PostgresReviewStore(load_postgres_dsn(env))


def span_source(env: Mapping[str, str]) -> ClickHouseSpanSource:
    """The span source. It needs the full settings."""
    from rolda.adapters.clickhouse import ClickHouseSpanSource

    return ClickHouseSpanSource(load_settings(env))
