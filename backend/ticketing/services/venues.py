"""Loads an event with its venue, prices and rules from a JSON file. This is the only way in."""

from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from django.db import connection, transaction

from ticketing.models import Event, Promotion, RefundTier, Row, Section


def _poisha(bdt) -> int:
    return _exact(Decimal(str(bdt)) * 100, bdt)


def _bps(percent) -> int:
    return _exact(Decimal(str(percent)) * 100, percent)


def _exact(value: Decimal, source) -> int:
    if value != int(value) or value < 0:
        raise ValueError(f"{source!r} needs at most two decimals and must not be negative.")
    return int(value)


@transaction.atomic
def load_venue(data: dict, organizer) -> Event:
    zone = ZoneInfo(data["timezone"])

    def moment(text: str | None) -> datetime | None:
        """A time without an offset is local time at the venue."""
        if text is None:
            return None
        value = datetime.fromisoformat(text)
        return value if value.tzinfo else value.replace(tzinfo=zone)

    event = Event.objects.create(
        organizer=organizer,
        slug=data["slug"],
        name=data["name"],
        venue_name=data["venue"],
        starts_at=moment(data["starts_at"]),
        timezone=data["timezone"],
        is_listed=data.get("is_listed", True),
        max_seats_per_booking=data["max_seats_per_booking"],
        hold_seconds=data["hold_seconds"],
        hold_limit=data["hold_limit"],
        hold_limit_window_seconds=data["hold_limit_window_seconds"],
        service_fee_bps=_bps(data["service_fee"]["percent"]),
        service_fee_min=_poisha(data["service_fee"]["min_bdt"]),
        service_fee_max=_poisha(data["service_fee"]["max_bdt"]),
        vat_bps=_bps(data["vat_percent"]),
    )
    RefundTier.objects.bulk_create(
        RefundTier(event=event, min_hours_before=t["min_hours_before"], bps=_bps(t["percent"]))
        for t in data["refund_tiers"]
    )

    sections: dict[str, Section] = {}
    rows = []
    for item in data["sections"]:
        section = Section.objects.create(
            event=event, name=item["name"], price=_poisha(item["price_bdt"]), position=len(sections)
        )
        sections[section.name] = section
        for row in item["rows"]:
            # A row is a label with the section's seats_per_row, or it brings its own seat count.
            row = row if isinstance(row, dict) else {"label": row, "seats": item["seats_per_row"]}
            rows.append(
                Row(
                    event=event,
                    section=section,
                    label=row["label"],
                    position=len(rows),
                    seat_count=row["seats"],
                )
            )
    Row.objects.bulk_create(rows)
    with connection.cursor() as cursor:
        # One statement instead of one object per seat: a large arena has hundreds of thousands.
        cursor.execute(
            "INSERT INTO ticketing_seat (event_id, row_id, number, label) "
            "SELECT event_id, id, number, label || '-' || number "
            "FROM ticketing_row, generate_series(1, seat_count) AS number "
            "WHERE event_id = %s ORDER BY position, number",
            [event.id],
        )

    for priority, item in enumerate(data["promotions"]):
        promotion = Promotion.objects.create(
            event=event,
            code=item["code"],
            name=item["name"],
            kind=item["kind"],
            bps=_bps(item["percent"]),
            priority=item.get("priority", priority),
            coupon_code=item["coupon_code"].upper() if item.get("coupon_code") else None,
            min_seats=item.get("min_seats", 0),
            min_subtotal=_poisha(item.get("min_subtotal_bdt", 0)),
            cap=_poisha(item["cap_bdt"]) if item.get("cap_bdt") is not None else None,
            valid_until=moment(item.get("valid_until")),
        )
        promotion.sections.set([sections[name] for name in item.get("sections", [])])
    return event
