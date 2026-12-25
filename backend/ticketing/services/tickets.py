import logging
import secrets

from django.db import transaction

from ticketing import clock
from ticketing.models import Booking, Ticket

logger = logging.getLogger(__name__)


def queue_tickets(booking_id: int) -> None:
    """After the commit. If the queue is down, the periodic sweep finds the booking."""

    def send() -> None:
        from ticketing.tasks import issue_tickets_task

        try:
            issue_tickets_task.delay(booking_id)
        except Exception:
            logger.exception("Could not queue the tickets of booking %s", booking_id)

    transaction.on_commit(send)


def issue_tickets(booking_id: int) -> int:
    """Safe to run twice, also at the same time: the booking lock orders the runs."""
    with transaction.atomic():
        booking = Booking.objects.select_for_update().get(id=booking_id)
        if booking.paid_at is None or booking.tickets_issued_at is not None:
            return 0
        now = clock.now()
        lines = booking.seats.filter(ticket__isnull=True, cancelled_at__isnull=True)
        tickets = Ticket.objects.bulk_create(
            Ticket(booking_seat=line, code=secrets.token_hex(12).upper(), created_at=now) for line in lines
        )
        booking.tickets_issued_at = now
        booking.save(update_fields=["tickets_issued_at"])
        return len(tickets)


def bookings_without_tickets(limit: int = 200) -> list[int]:
    missing = Booking.objects.filter(status=Booking.Status.PAID, tickets_issued_at__isnull=True)
    return list(missing.order_by("id").values_list("id", flat=True)[:limit])
