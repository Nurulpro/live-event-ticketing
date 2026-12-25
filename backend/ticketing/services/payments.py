"""Payments. Only a signed gateway event changes a booking to paid."""

import json
import logging
import secrets
from datetime import datetime

from django.conf import settings
from django.db import transaction

from gateway.client import create_charge
from ticketing import clock
from ticketing.engine import signing
from ticketing.engine.money import POISHA_PER_BDT
from ticketing.models import Booking, Payment, Refund, SeatClaim, WebhookDelivery, WebhookEvent

from . import realtime
from .claims import active, lock_rows
from .errors import DomainError
from .tickets import queue_tickets

logger = logging.getLogger(__name__)


def start_payment(user, reference: str) -> str:
    """Returns the gateway's pay page. A second click gets the same open payment."""
    with transaction.atomic():
        booking = Booking.objects.select_for_update().get(user=user, reference=reference)
        now = clock.now()
        if booking.status != Booking.Status.HELD or booking.hold_expires_at <= now:
            raise DomainError(409, "HOLD_NOT_OPEN", "This hold is not open any more, so it cannot be paid.")
        payment = booking.payments.filter(status=Payment.Status.PENDING).first()
        if payment is None:
            payment = Payment.objects.create(
                booking=booking,
                ref=f"PAY-{secrets.token_urlsafe(18)}",
                amount_bdt=booking.payable // POISHA_PER_BDT,
                created_at=now,
            )
        return create_charge(payment.ref, payment.amount_bdt, f"/bookings/{booking.reference}")


def receive_webhook(raw_body: bytes, timestamp: str, signature: str) -> str:
    """Verifies, records and processes one delivery. Returns the outcome of its event."""
    now = clock.now()
    # The signature first: until it is valid, nothing in the request can be trusted.
    if not signing.is_valid(settings.PAYMENT_WEBHOOK_SECRET, timestamp, raw_body, signature):
        logger.warning("Webhook rejected: bad signature")
        raise DomainError(401, "BAD_SIGNATURE", "The signature is not valid.")
    if not (timestamp.isascii() and timestamp.isdigit() and len(timestamp) <= 12):
        raise DomainError(400, "BAD_TIMESTAMP", "The timestamp is not a number of seconds.")
    if abs(now.timestamp() - int(timestamp)) > settings.WEBHOOK_TOLERANCE_SECONDS:
        logger.warning("Webhook rejected: timestamp %s is too far from the server time", timestamp)
        raise DomainError(401, "STALE_TIMESTAMP", "The timestamp is too far from the server time.")
    body = _parse(raw_body)

    with transaction.atomic():
        # Parallel deliveries of one event wait here on the unique event_id, then on the record lock.
        WebhookEvent.objects.bulk_create(
            [
                WebhookEvent(
                    event_id=body["event_id"],
                    type=body["type"],
                    payment_ref=body["payment_ref"],
                    amount_bdt=body["amount"],
                    received_at=now,
                )
            ],
            ignore_conflicts=True,
        )
        event = WebhookEvent.objects.select_for_update().get(event_id=body["event_id"])
        WebhookDelivery.objects.create(
            event=event, raw_body=raw_body.decode(), signed_timestamp=int(timestamp), received_at=now
        )
        if event.processed_at is None:
            event.outcome, event.detail = _process(event, now)
            event.processed_at = now
            event.save(update_fields=["outcome", "detail", "processed_at"])
        else:
            _requeue_tickets(event)
        return event.outcome


def _parse(raw_body: bytes) -> dict:
    try:
        body = json.loads(raw_body)
        valid = (
            all(
                isinstance(body[k], str) and 0 < len(body[k]) <= 60
                for k in ("event_id", "type", "payment_ref")
            )
            and type(body["amount"]) is int
            and 0 <= body["amount"] < 2**53
        )
    except (ValueError, KeyError, TypeError):
        valid = False
    if not valid:
        raise DomainError(400, "BAD_BODY", "The event is not complete.")
    return body


def _requeue_tickets(event: WebhookEvent) -> None:
    """A retry may mean that we crashed after the commit and before the ticket job was queued."""
    payment = Payment.objects.filter(ref=event.payment_ref, status=Payment.Status.SUCCEEDED).first()
    if payment and payment.booking.tickets_issued_at is None:
        queue_tickets(payment.booking_id)


def _process(event: WebhookEvent, now: datetime) -> tuple[str, str]:
    found = Payment.objects.filter(ref=event.payment_ref).values_list("booking_id", flat=True).first()
    if found is None:
        return "unknown_payment", f"No payment has the reference {event.payment_ref}."
    booking = Booking.objects.select_for_update().get(id=found)
    payment = Payment.objects.select_for_update().get(ref=event.payment_ref)
    settled = payment.status in (Payment.Status.SUCCEEDED, Payment.Status.REFUND_DUE)

    if event.type == "payment.failed":
        if payment.status != Payment.Status.PENDING:
            return "ignored", f"The payment was already {payment.status}."
        _set(payment, Payment.Status.FAILED, "The gateway declined the payment.")
        return "payment_failed", ""
    if event.type != "payment.succeeded":
        return "ignored", f"Unknown event type {event.type}."
    if settled:
        return "ignored", f"The payment was already {payment.status}."
    if event.amount_bdt != payment.amount_bdt:
        problem = f"The gateway reported {event.amount_bdt} BDT, but {payment.amount_bdt} BDT is payable."
        _set(payment, Payment.Status.AMOUNT_MISMATCH, problem)
        _refund_due(payment, Refund.Kind.WRONG_AMOUNT, event.amount_bdt, now)
        return "amount_mismatch", problem
    return _settle(booking, payment, now)


def _settle(booking: Booking, payment: Payment, now: datetime) -> tuple[str, str]:
    """The money arrived. Give the customer the seats, or mark the money for refund."""
    if booking.status in (Booking.Status.HELD, Booking.Status.EXPIRED):
        seats = list(booking.seats.select_related("seat"))
        lock_rows({line.seat.row_id for line in seats})
        on_these_seats = SeatClaim.objects.filter(seat__in=[line.seat_id for line in seats])
        lost = sorted(
            on_these_seats.filter(active(now)).exclude(booking=booking).values_list("seat__label", flat=True)
        )
        if not lost:
            on_these_seats.delete()
            SeatClaim.objects.bulk_create(SeatClaim(seat_id=s.seat_id, booking=booking) for s in seats)
            booking.seats.update(sold_at=now)
            booking.status, booking.paid_at = Booking.Status.PAID, now
            booking.save(update_fields=["status", "paid_at"])
            _set(payment, Payment.Status.SUCCEEDED, "")
            queue_tickets(booking.id)
            realtime.seats_changed(booking.event_id, [s.seat.label for s in seats], realtime.SOLD)
            return "paid", ""
        problem = f"Paid after the hold expired. {', '.join(lost)} already belong to another customer."
        # Seats of this booking that nobody else took must not stay behind as its claims.
        on_these_seats.filter(booking=booking).delete()
        kind = Refund.Kind.LATE_PAYMENT
    elif booking.status == Booking.Status.RELEASED:
        problem, kind = "Paid after the customer had given the seats back.", Refund.Kind.LATE_PAYMENT
    else:
        problem, kind = "A second payment for the same booking.", Refund.Kind.DUPLICATE_PAYMENT

    if kind == Refund.Kind.LATE_PAYMENT:
        booking.status = Booking.Status.REFUND_DUE
        booking.save(update_fields=["status"])
    _set(payment, Payment.Status.REFUND_DUE, problem)
    _refund_due(payment, kind, payment.amount_bdt, now)
    return "refund_due", problem


def _set(payment: Payment, status: str, problem: str) -> None:
    payment.status, payment.problem = status, problem
    payment.save(update_fields=["status", "problem"])


def _refund_due(payment: Payment, kind: str, amount_bdt: int, now: datetime) -> None:
    Refund.objects.get_or_create(
        payment=payment,
        kind=kind,
        defaults={
            "event_id": payment.booking.event_id,
            "booking_id": payment.booking_id,
            "status": Refund.Status.DUE,
            "amount": amount_bdt * POISHA_PER_BDT,
            "created_at": now,
        },
    )
