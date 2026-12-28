from rest_framework import serializers

from ticketing import clock
from ticketing.engine.pricing import PriceBreakdown
from ticketing.engine.refunds import refund_bps, seat_refund
from ticketing.models import Booking, Event, Payment
from ticketing.services.realtime import to_ms
from ticketing.services.rules import load_refund_tiers

AMOUNTS = ("gross", "early_bird", "subtotal", "discount", "service_fee", "vat", "payable")


class SeatListField(serializers.ListField):
    def __init__(self, **kwargs):
        super().__init__(child=serializers.CharField(max_length=20), max_length=200, **kwargs)


class HoldRequest(serializers.Serializer):
    event_id = serializers.IntegerField()
    seats = SeatListField()
    coupon = serializers.CharField(max_length=40, required=False, allow_blank=True, default="")


class QuoteRequest(serializers.Serializer):
    seats = SeatListField()
    coupon = serializers.CharField(max_length=40, required=False, allow_blank=True, default="")


class CancelRequest(serializers.Serializer):
    seats = SeatListField()


def event_data(event: Event) -> dict:
    return {
        "id": event.id,
        "name": event.name,
        "venue": event.venue_name,
        "starts_at": event.starts_at,
        "timezone": event.timezone,
    }


def price_data(price: PriceBreakdown | Booking) -> dict:
    return {name: getattr(price, name) for name in AMOUNTS} | {
        "discount_code": price.discount_code,
        "coupon_result": price.coupon_result,
    }


def shown_status(booking: Booking, now) -> str:
    """A hold past its time is expired, whether or not the worker has written it down."""
    if booking.status == Booking.Status.HELD and booking.hold_expires_at <= now:
        return Booking.Status.EXPIRED
    return booking.status


def discount_names(event: Event) -> dict:
    return {promo.code: promo.name for promo in event.promotions.all()}


def awaiting_payment(booking: Booking, payments: list[Payment]) -> bool:
    """Also true when a webhook landed between reading the booking and its payments: the next read is paid."""
    unsettled = booking.status in (Booking.Status.HELD, Booking.Status.EXPIRED)
    return any(
        p.status == Payment.Status.PENDING or (unsettled and p.status == Payment.Status.SUCCEEDED)
        for p in payments
    )


def booking_data(booking: Booking) -> dict:
    """One booking for its owner. Expects seats with seat, section and ticket already loaded."""
    now = clock.now()
    event = booking.event
    bps = refund_bps(load_refund_tiers(event), event.starts_at, now)
    payments = sorted(booking.payments.all(), key=lambda p: p.id)
    paid = booking.status == Booking.Status.PAID
    return {
        "reference": booking.reference,
        "event": event_data(event),
        "status": shown_status(booking, now),
        "held_at": booking.held_at,
        "hold_expires_at": to_ms(booking.hold_expires_at),
        "paid_at": booking.paid_at,
        "coupon": booking.coupon_entered,
        "price": price_data(booking) | {"discount_name": discount_names(event).get(booking.discount_code)},
        "payment_status": payments[-1].status if payments else None,
        "awaiting_payment": awaiting_payment(booking, payments),
        "refund_percent": bps / 100,
        "seats": [
            {
                "id": line.seat.label,
                "section": line.section.name,
                "price": line.price,
                "early_bird": line.early_bird,
                "net_price": line.net_price,
                "cancelled": line.cancelled_at is not None,
                "refund": line.refund,
                "refund_if_cancelled": seat_refund(line.net_price, bps)
                if paid and line.cancelled_at is None
                else None,
                "ticket": line.ticket.code if hasattr(line, "ticket") and not line.cancelled_at else None,
            }
            for line in booking.seats.all()
        ],
    }


def booking_queryset():
    return Booking.objects.select_related("event").prefetch_related(
        "seats__seat",
        "seats__section",
        "seats__ticket",
        "payments",
        "event__refund_tiers",
        "event__promotions",
    )
