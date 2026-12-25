from collections.abc import Sequence

from django.db import transaction

from ticketing import clock
from ticketing.engine.refunds import refund_bps, seat_refund
from ticketing.models import Booking, Refund, SeatClaim

from . import realtime
from .claims import lock_rows
from .errors import DomainError
from .rules import load_refund_tiers


def cancel_seats(user, reference: str, labels: Sequence[str]) -> tuple[Booking, int]:
    """Cancels some or all seats of a paid booking. Returns the booking and the refund in poisha."""
    with transaction.atomic():
        booking = Booking.objects.select_for_update().get(user=user, reference=reference)
        if booking.status != Booking.Status.PAID:
            raise DomainError(409, "NOT_PAID", "Only a paid booking can be cancelled.")
        lines = {line.seat.label: line for line in booking.seats.select_related("seat")}
        wanted = list(dict.fromkeys(labels))
        unknown = [label for label in wanted if label not in lines]
        if unknown or not wanted:
            raise DomainError(422, "NOT_IN_BOOKING", "Choose seats of this booking.", seats=unknown)
        gone = [label for label in wanted if lines[label].cancelled_at]
        if gone:
            raise DomainError(409, "ALREADY_CANCELLED", f"{', '.join(gone)} already cancelled.", seats=gone)

        chosen = [lines[label] for label in wanted]
        lock_rows({line.seat.row_id for line in chosen})
        now = clock.now()
        bps = refund_bps(load_refund_tiers(booking.event), booking.event.starts_at, now)
        for line in chosen:
            line.cancelled_at = now
            line.refund = seat_refund(line.net_price, bps)
            line.save(update_fields=["cancelled_at", "refund"])
        total = sum(line.refund for line in chosen)
        if total:
            Refund.objects.create(
                event_id=booking.event_id,
                booking=booking,
                kind=Refund.Kind.CANCELLATION,
                status=Refund.Status.PAID,
                amount=total,
                created_at=now,
            )
        SeatClaim.objects.filter(booking=booking, seat__in=[line.seat_id for line in chosen]).delete()
        if all(line.cancelled_at for line in lines.values()):
            booking.status = Booking.Status.CANCELLED
            booking.save(update_fields=["status"])
        realtime.seats_changed(booking.event_id, wanted, realtime.FREE)
        return booking, total
