"""Organizer reports. Aggregates run in PostgreSQL; the number of queries never depends on the rows."""

from datetime import date

from django.db import connection
from django.db.models import Count, Exists, Max, Min, OuterRef, Prefetch, Q, Sum

from . import clock
from .api.report_params import BookingListParams, day_bounds, encode_cursor
from .models import Booking, BookingSeat, Event, Payment, Refund, Section

COUNT_LIMIT = 10_000


def overview(event: Event) -> dict:
    sales = Booking.objects.filter(event=event, paid_at__isnull=False).aggregate(
        first=Min("paid_at"), last=Max("paid_at")
    )
    return {
        "id": event.id,
        "name": event.name,
        "timezone": event.timezone,
        "first_sale": sales["first"],
        "last_sale": sales["last"],
        "sections": list(event.sections.values("id", "name")),
    }


# The edges of each day are converted to instants once per day. Converting every paid_at to a local date
# gives the same result, but costs one time-zone conversion per booking.
DAILY_SQL = """
    SELECT days.day::date, COALESCE(sales.revenue, 0), sales.bookings
    FROM generate_series(%(first)s::date, %(last)s::date, interval '1 day') AS days(day)
    CROSS JOIN LATERAL (
        SELECT SUM(payable) AS revenue, COUNT(*) AS bookings
        FROM ticketing_booking
        WHERE event_id = %(event)s
          AND paid_at >= days.day::timestamp AT TIME ZONE %(zone)s
          AND paid_at < (days.day::timestamp + interval '1 day') AT TIME ZONE %(zone)s
    ) AS sales
    ORDER BY 1
"""


def daily_sales(event: Event, first: date, last: date) -> dict:
    """Revenue is the payable of every booking that was paid that day; refunds are reported apart."""
    with connection.cursor() as cursor:
        cursor.execute(
            DAILY_SQL,
            {
                "first": first,
                "last": last,
                "zone": event.timezone,
                "event": event.id,
            },
        )
        days = [
            {"day": day, "revenue": int(revenue), "bookings": bookings}
            for day, revenue, bookings in cursor.fetchall()
        ]
    return {
        "days": days,
        "revenue": sum(d["revenue"] for d in days),
        "bookings": sum(d["bookings"] for d in days),
    }


def section_sales(event: Event, first: date, last: date) -> dict:
    """Seats sold in the range and not cancelled, against the capacity of the section."""
    start, end = day_bounds(event, first, last)
    sold = dict(
        BookingSeat.objects.filter(
            event=event, sold_at__gte=start, sold_at__lt=end, cancelled_at__isnull=True
        )
        .order_by()
        .values_list("section_id")
        .annotate(Count("id"))
    )
    sections = []
    capacities = Section.objects.filter(event=event).annotate(capacity=Sum("rows__seat_count"))
    for section in capacities.order_by("position"):
        count, capacity = sold.get(section.id, 0), section.capacity or 0
        hundredths = (count * 10_000 * 2 + capacity) // (2 * capacity) if capacity else 0
        sections.append(
            {
                "id": section.id,
                "name": section.name,
                "sold": count,
                "capacity": capacity,
                "occupancy": f"{hundredths // 100}.{hundredths % 100:02d}",
            }
        )
    refunds = Refund.objects.filter(event=event, created_at__gte=start, created_at__lt=end).aggregate(
        paid=Sum("amount", filter=Q(status=Refund.Status.PAID)),
        due=Sum("amount", filter=Q(status=Refund.Status.DUE)),
    )
    return {
        "sections": sections,
        "refunds_paid": int(refunds["paid"] or 0),
        "refunds_due": int(refunds["due"] or 0),
    }


def booking_list(event: Event, params: BookingListParams) -> dict:
    """Newest first. The cursor is the last row of the previous page, so no page is slower than page 1."""
    now = clock.now()
    bookings = Booking.objects.filter(event=event)
    if params.start:
        bookings = bookings.filter(held_at__gte=params.start, held_at__lt=params.end)
    if params.email:
        bookings = bookings.filter(customer_email__contains=params.email)
    if params.status == Booking.Status.HELD:
        bookings = bookings.filter(status=params.status, hold_expires_at__gt=now)
    elif params.status == Booking.Status.EXPIRED:
        bookings = bookings.filter(
            Q(status=params.status) | Q(status=Booking.Status.HELD, hold_expires_at__lte=now)
        )
    elif params.status:
        bookings = bookings.filter(status=params.status)
    if params.section_id:
        in_section = BookingSeat.objects.filter(booking=OuterRef("pk"), section_id=params.section_id)
        bookings = bookings.filter(Exists(in_section))

    total = bookings.order_by()[: COUNT_LIMIT + 1].count()
    if params.after:
        held_at, booking_id = params.after
        # The first condition is redundant for the result, but it is what the index can start from.
        bookings = bookings.filter(held_at__lte=held_at).filter(Q(held_at__lt=held_at) | Q(id__lt=booking_id))
    page = list(
        bookings.order_by("-held_at", "-id").prefetch_related(
            Prefetch("seats", BookingSeat.objects.select_related("seat"))
        )[: params.size + 1]
    )
    more, page = len(page) > params.size, page[: params.size]
    return {
        "total": min(total, COUNT_LIMIT),
        "total_is_exact": total <= COUNT_LIMIT,
        "next": encode_cursor(page[-1].held_at, page[-1].id) if more else None,
        "bookings": [
            {
                "reference": booking.reference,
                "email": booking.customer_email,
                "status": Booking.Status.EXPIRED
                if booking.status == Booking.Status.HELD and booking.hold_expires_at <= now
                else booking.status,
                "held_at": booking.held_at,
                "paid_at": booking.paid_at,
                "payable": booking.payable,
                "refunded": sum(line.refund or 0 for line in booking.seats.all()),
                "seats": [
                    {"id": line.seat.label, "cancelled": line.cancelled_at is not None}
                    for line in booking.seats.all()
                ],
            }
            for booking in page
        ],
    }


def payment_issues(event: Event) -> list[dict]:
    """Payments that did not confirm a booking, with the reason in words."""
    problems = (Payment.Status.AMOUNT_MISMATCH, Payment.Status.REFUND_DUE)
    payments = Payment.objects.filter(booking__event=event, status__in=problems).select_related("booking")
    return [
        {
            "payment_ref": payment.ref,
            "booking": payment.booking.reference,
            "email": payment.booking.customer_email,
            "status": payment.status,
            "problem": payment.problem,
            "created_at": payment.created_at,
        }
        for payment in payments.order_by("-id")[:100]
    ]
