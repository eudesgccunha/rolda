"""Run the worker: ``python -m rolda.entrypoints``."""

import asyncio
import contextlib
import logging
import os
import signal
import sys
from datetime import timedelta

from psycopg_pool import AsyncConnectionPool

from rolda.adapters.clickhouse import ClickHouseSpanSource
from rolda.adapters.postgres import (
    PostgresCheckpointStore,
    PostgresIncidentStats,
    PostgresIncidentStore,
    PostgresLeadership,
)
from rolda.detection import default_rules
from rolda.entrypoints import wiring
from rolda.entrypoints.settings import Settings, SettingsError, load_settings
from rolda.entrypoints.worker import (
    Worker,
    WorkerConfig,
    register_worker_metrics,
    serve,
)
from rolda.observability import Metrics
from rolda.observability.status_server import StatusServer
from rolda.traces import Shard


def main() -> None:
    """Wire the adapters and run the worker loop."""
    logging.basicConfig(level=logging.INFO)
    try:
        settings = load_settings(os.environ)
    except SettingsError as exc:
        print(f"error: {exc}", file=sys.stderr)
        raise SystemExit(2) from exc
    pool = wiring.postgres_pool(settings)
    incidents = PostgresIncidentStore(settings.postgres_dsn, pool)
    metrics = Metrics()
    register_worker_metrics(metrics)
    worker = Worker(
        source=ClickHouseSpanSource(
            settings, Shard(settings.shard_count, settings.shard_index)
        ),
        store=incidents,
        outbox=incidents,
        rules=default_rules(settings.detection),
        config=WorkerConfig(),
        alerters=wiring.alerters(settings),
        metrics=metrics,
        stats=PostgresIncidentStats(settings.postgres_dsn, pool),
    )
    asyncio.run(_serve(worker, settings, metrics, pool))


def _worker_name(settings: Settings) -> str:
    """Name the checkpoint and the lock. One shard keeps the old name."""
    if settings.shard_count == 1:
        return "worker"
    return f"worker-{settings.shard_index}"


async def _serve(
    worker: Worker,
    settings: Settings,
    metrics: Metrics,
    pool: AsyncConnectionPool,
) -> None:
    """Run until SIGTERM or SIGINT, then release the lock and return."""
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for signum in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(signum, stop.set)

    async def sleep(seconds: float) -> None:
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(stop.wait(), seconds)

    status = StatusServer(
        metrics,
        host=settings.status_host,
        port=settings.status_port,
        # A window that takes this long without the loop moving is stuck.
        max_age=max(5 * settings.interval, timedelta(minutes=5)),
    )
    try:
        await status.start()
    except OSError:
        logging.getLogger(__name__).warning(
            "status server could not listen on %s:%d; continuing without it",
            settings.status_host,
            settings.status_port,
        )
    await pool.open()
    try:
        await serve(
            worker,
            settings,
            sleep=sleep,
            checkpoints=PostgresCheckpointStore(settings.postgres_dsn, pool),
            leadership=PostgresLeadership(settings.postgres_dsn),
            name=_worker_name(settings),
            stop=stop,
            metrics=metrics,
        )
    finally:
        await status.stop()
        await pool.close()


if __name__ == "__main__":
    main()
