"""Versioned seat changes.

Every transaction that changes seats raises the event's `seat_version` by one and, after the commit,
broadcasts the change with that version. A browser that sees a gap knows it missed something.
"""

import logging
from collections.abc import Iterable
from datetime import datetime

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.db import connection, transaction

logger = logging.getLogger(__name__)

FREE, HELD, SOLD = "free", "held", "sold"


def group_name(event_id: int) -> str:
    return f"seatmap.{event_id}"


def to_ms(moment: datetime | None) -> int | None:
    return int(moment.timestamp() * 1000) if moment else None


def seats_changed(event_id: int, labels: Iterable[str], status: str, until: datetime | None = None) -> None:
    """Call last inside the transaction: it locks the event record, and holding it briefly matters."""
    with connection.cursor() as cursor:
        cursor.execute(
            "UPDATE ticketing_event SET seat_version = seat_version + 1 WHERE id = %s RETURNING seat_version",
            [event_id],
        )
        version = cursor.fetchone()[0]
    message = {
        "type": "seats",
        "version": version,
        "seats": [{"id": label, "status": status, "until": to_ms(until)} for label in labels],
    }
    transaction.on_commit(lambda: _broadcast(event_id, message))


def _broadcast(event_id: int, message: dict) -> None:
    try:
        async_to_sync(get_channel_layer().group_send)(
            group_name(event_id), {"type": "seatmap.message", "payload": message}
        )
    except Exception:
        # The change is committed. Open maps notice the missing version and reload the snapshot.
        logger.exception("Could not broadcast seat version %s of event %s", message["version"], event_id)
