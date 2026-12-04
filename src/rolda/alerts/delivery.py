"""Send the alerts of new incidents and retry the ones that failed."""

import logging
from collections.abc import Sequence
from datetime import timedelta

from rolda.alerts.model import Alert, AlertDeliveryError, Alerter
from rolda.incidents import AlertOutbox, Incident
from rolda.incidents.cause import hypothesis_for
from rolda.observability import Metrics

logger = logging.getLogger(__name__)

_RETRY_LIMIT = 50


class AlertDelivery:
    """At-least-once delivery to every channel (ADR 0014).

    Without an outbox, an alert is sent once and never retried.
    """

    def __init__(
        self,
        alerters: Sequence[Alerter],
        outbox: AlertOutbox | None,
        metrics: Metrics | None,
        *,
        max_attempts: int,
        backoff: timedelta,
    ) -> None:
        self._alerters = alerters
        self._outbox = outbox
        self._metrics = metrics
        self._max_attempts = max_attempts
        self._backoff = backoff

    def channel_names(self) -> list[str]:
        """Channels to queue when a new incident is saved."""
        if self._outbox is None:
            return []
        return [alerter.name for alerter in self._alerters]

    async def notify(self, incident: Incident) -> None:
        """Send the alert of a new incident to every channel."""
        for alerter in self._alerters:
            await self._send(alerter, incident)

    async def retry_pending(self) -> None:
        """Retry alerts that failed before, one channel at a time."""
        if self._outbox is None:
            return
        pending = await self._outbox.pending(
            limit=_RETRY_LIMIT,
            max_attempts=self._max_attempts,
            backoff=self._backoff,
        )
        by_name = {alerter.name: alerter for alerter in self._alerters}
        for delivery in pending:
            alerter = by_name.get(delivery.channel)
            if alerter is None:
                # The channel was removed from the configuration. Count the
                # attempt so the delivery is dropped after the maximum.
                await self._mark(delivery.incident, delivery.channel, False)
                continue
            await self._send(alerter, delivery.incident)

    async def _send(self, alerter: Alerter, incident: Incident) -> None:
        hypothesis = hypothesis_for(
            incident.rule, incident.path, incident.evidence
        )
        try:
            await alerter.send(Alert(incident, hypothesis))
        except AlertDeliveryError:
            logger.exception(
                "alert delivery failed for trace %s", incident.trace_id
            )
            delivered = False
        else:
            delivered = True
        if self._metrics is not None:
            self._metrics.inc(
                "rolda_worker_alerts_total",
                {
                    "channel": alerter.name,
                    "result": "ok" if delivered else "error",
                },
            )
        await self._mark(incident, alerter.name, delivered)

    async def _mark(
        self, incident: Incident, channel: str, delivered: bool
    ) -> None:
        if self._outbox is not None:
            await self._outbox.mark_delivery(
                incident.trace_id,
                incident.rule,
                channel,
                delivered=delivered,
            )
