"""Tests for delivering and retrying the alerts of incidents."""

import asyncio
from datetime import UTC, datetime, timedelta

from rolda.alerts import Alert, AlertDeliveryError
from rolda.alerts.delivery import AlertDelivery
from rolda.detection import Confidence
from rolda.incidents import Incident, InMemoryIncidentStore
from rolda.observability import Metrics

T0 = datetime(2026, 11, 26, 10, tzinfo=UTC)


class _Clock:
    now = T0

    def __call__(self) -> datetime:
        return self.now


class _Channel:
    def __init__(self, name: str, failures: int = 0) -> None:
        self.name = name
        self.failures = failures
        self.alerts: list[Alert] = []

    async def send(self, alert: Alert) -> None:
        self.alerts.append(alert)
        if len(self.alerts) <= self.failures:
            raise AlertDeliveryError("down")


def _incident(trace_id: str, minutes: int = 0) -> Incident:
    return Incident(
        trace_id=trace_id,
        rule="span_error",
        span_id="s1",
        evidence="boom",
        confidence=Confidence.HIGH,
        signature="a|span_error|tool|boom",
        path=("root", "tool"),
        detected_at=T0 + timedelta(minutes=minutes),
    )


def _delivery(
    store: InMemoryIncidentStore,
    channels: list[_Channel],
    metrics: Metrics | None = None,
    max_attempts: int = 5,
) -> AlertDelivery:
    return AlertDelivery(
        channels,
        store,
        metrics,
        max_attempts=max_attempts,
        backoff=timedelta(seconds=30),
    )


def _send_new(delivery: AlertDelivery, store: InMemoryIncidentStore) -> None:
    incident = _incident("t1")
    asyncio.run(store.save(incident, delivery.channel_names()))
    asyncio.run(delivery.notify(incident))


def test_only_the_failing_channel_is_retried_with_the_same_hypothesis() -> (
    None
):
    clock = _Clock()
    store = InMemoryIncidentStore(clock=clock)
    good, flaky = _Channel("teams"), _Channel("slack", failures=1)
    delivery = _delivery(store, [good, flaky])

    _send_new(delivery, store)
    clock.now += timedelta(minutes=1)
    asyncio.run(delivery.retry_pending())

    assert len(good.alerts) == 1
    first, second = flaky.alerts
    assert second.hypothesis == first.hypothesis
    assert first.hypothesis == "span_error at root > tool: boom"


def test_attempts_stop_at_the_maximum() -> None:
    clock = _Clock()
    store = InMemoryIncidentStore(clock=clock)
    broken = _Channel("slack", failures=100)
    delivery = _delivery(store, [broken], max_attempts=3)

    _send_new(delivery, store)
    for _ in range(6):
        clock.now += timedelta(hours=1)
        asyncio.run(delivery.retry_pending())

    assert len(broken.alerts) == 3


def test_a_removed_channel_is_dropped_after_the_maximum() -> None:
    clock = _Clock()
    store = InMemoryIncidentStore(clock=clock)
    asyncio.run(store.save(_incident("t1"), ["gone"]))
    delivery = _delivery(store, [], max_attempts=2)

    for _ in range(4):
        clock.now += timedelta(hours=1)
        asyncio.run(delivery.retry_pending())

    left = asyncio.run(
        store.pending(limit=10, max_attempts=99, backoff=timedelta(0))
    )
    assert [d.attempts for d in left] == [2]


def test_every_attempt_is_counted_by_channel_and_result() -> None:
    store = InMemoryIncidentStore()
    metrics = Metrics()
    metrics.describe("rolda_worker_alerts_total", "counter", "x")
    delivery = _delivery(
        store, [_Channel("teams"), _Channel("slack", failures=1)], metrics
    )

    _send_new(delivery, store)

    text = metrics.render()
    assert 'channel="teams",result="ok"' in text
    assert 'channel="slack",result="error"' in text


def test_pending_in_memory_is_ordered_like_the_sql() -> None:
    """Never tried first, then the oldest attempt, then the detection."""
    clock = _Clock()
    store = InMemoryIncidentStore(clock=clock)
    for trace_id, minutes in (("tried", 0), ("late", 2), ("early", 1)):
        asyncio.run(store.save(_incident(trace_id, minutes), ["slack"]))
    asyncio.run(
        store.mark_delivery("tried", "span_error", "slack", delivered=False)
    )
    clock.now += timedelta(hours=1)

    due = asyncio.run(
        store.pending(limit=2, max_attempts=5, backoff=timedelta(0))
    )

    assert [d.incident.trace_id for d in due] == ["early", "late"]
