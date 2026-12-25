import json
import logging
from datetime import timedelta

import httpx
from django.conf import settings
from django.db import transaction

from ticketing import clock
from ticketing.engine.signing import sign

from .models import Delivery

logger = logging.getLogger(__name__)

RETRY_DELAYS = (2, 5, 15, 45, 120)  # seconds: five retries after the first attempt


def deliver(delivery_id: int) -> None:
    """Sends one webhook if it is due. The next attempt is planned first, so a crash cannot lose it."""
    with transaction.atomic():
        delivery = (
            Delivery.objects.select_for_update(skip_locked=True)
            .filter(id=delivery_id, due_at__lte=clock.now())
            .first()
        )
        if delivery is None:
            return
        attempt = delivery.attempts
        delivery.attempts = attempt + 1
        delivery.due_at = (
            clock.now() + timedelta(seconds=RETRY_DELAYS[attempt]) if attempt < len(RETRY_DELAYS) else None
        )
        delivery.save(update_fields=["attempts", "due_at"])

    charge = delivery.charge
    body = json.dumps(
        {
            "event_id": delivery.event_id,
            "type": delivery.type,
            "payment_ref": charge.ref,
            "amount": charge.amount_bdt,
        },
        separators=(",", ":"),
    ).encode()
    timestamp = str(int(clock.now().timestamp()))
    headers = {
        "Content-Type": "application/json",
        "X-Timestamp": timestamp,
        "X-Signature": sign(settings.PAYMENT_WEBHOOK_SECRET, timestamp, body),
    }
    try:
        response = httpx.post(settings.GATEWAY_WEBHOOK_URL, content=body, headers=headers, timeout=1.5)
        delivered, result = response.is_success, f"HTTP {response.status_code}"
    except httpx.HTTPError as error:
        delivered, result = False, type(error).__name__
    logger.info("Webhook %s attempt %s: %s", delivery.event_id, attempt + 1, result)

    changes = {"last_result": result}
    if delivered:
        changes |= {"delivered_at": clock.now(), "due_at": None}
    Delivery.objects.filter(id=delivery.id).update(**changes)
