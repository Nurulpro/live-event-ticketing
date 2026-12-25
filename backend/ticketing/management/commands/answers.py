from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

from django.core.management.base import BaseCommand
from django.db import transaction

from accounts.models import User
from ticketing import clock, reports
from ticketing.engine.exhaustion import fewest_sales_until_stuck
from ticketing.engine.money import FULL_BPS, format_bdt
from ticketing.engine.refunds import refund_bps
from ticketing.engine.signing import sign
from ticketing.services.cancellations import cancel_seats
from ticketing.services.rules import load_refund_tiers
from ticketing.services.venues import load_venue

from .seed import read_fixture, seed_bookings

NAMES = [f"B{n}" for n in range(1, 7)]
Q4_TIME = datetime(2027, 1, 12, 13, 0, 1, tzinfo=UTC)


class Command(BaseCommand):
    help = "Prints the answers Q1 to Q7 from the real engine, services and reports. Changes nothing."

    def handle(self, *args, **options):
        with transaction.atomic():
            organizer = User.objects.create_user("answers-organizer@example.com", None, "organizer")
            customer = User.objects.create_user("answers-customer@example.com", None, "customer")
            event = load_venue(
                read_fixture("venues/dhaka-winter-concert.json") | {"slug": "answers"}, organizer
            )
            bookings = dict(zip(NAMES, seed_bookings(event, customer), strict=True))
            self.database_answers(event, customer, bookings)
            transaction.set_rollback(True)

        fewest, order = fewest_sales_until_stuck(12)
        picture = "".join("X" if n in order else "." for n in range(1, 13))
        self.stdout.write(f"\nQ6  {fewest} seats, for example sold in the order {order}: {picture}")

        body = b'{"event_id":"evt_1002","type":"payment.failed","payment_ref":"PAY-1002","amount":4060}'
        self.stdout.write(f"\nQ7  {sign('whsec_fullstack_test', '1798700300', body)}")

    def database_answers(self, event, customer, bookings):
        out = self.stdout.write
        zone = ZoneInfo(event.timezone)
        out("Q1")
        for name, b in bookings.items():
            out(
                f"  {name}  {b.payable // 100:>7,} BDT   discount {b.discount_code}, coupon {b.coupon_result}"
            )
        out(f"  Sum {sum(b.payable for b in bookings.values()) // 100:>7,} BDT")

        out("\nQ2")
        daily = reports.daily_sales(event, date(2026, 12, 30), date(2027, 1, 10))
        for day in daily["days"]:
            out(f"  {day['day']}  {day['revenue'] // 100:>7,} BDT  {day['bookings']} bookings")
        for name, b in bookings.items():
            local, utc = b.paid_at.astimezone(zone).date(), b.paid_at.astimezone(UTC).date()
            if local != utc:
                out(f"  Wrong day in UTC: {name} belongs to {local}, UTC says {utc}")

        out("\nQ3  (poisha before rounding, then rounded)")
        b = bookings["B5"]
        net = b.subtotal - b.discount
        out(f"  gross {format_bdt(b.gross)}, early bird {format_bdt(b.early_bird)}")
        out(f"  discount {b.discount_code}: {b.subtotal * 800 / FULL_BPS} -> {b.discount}")
        out(f"  service fee: {net * 250 / FULL_BPS} -> limits -> {b.service_fee}")
        out(f"  VAT: {(net + b.service_fee) * 500 / FULL_BPS} -> {b.vat}")
        out(f"  sum {format_bdt(net + b.service_fee + b.vat)} -> payable {b.payable // 100:,} BDT")
        out(f"  coupon: {b.coupon_result}")

        with clock.frozen(Q4_TIME):
            bps = refund_bps(load_refund_tiers(event), event.starts_at, Q4_TIME)
            booking, refund = cancel_seats(customer, bookings["B2"].reference, ["C-3", "C-4"])
        each = ", ".join(format_bdt(s.refund) for s in booking.seats.filter(cancelled_at__isnull=False))
        out(
            f"\nQ4  {event.starts_at - Q4_TIME} left, tier {bps // 100}%: {each}, in total {format_bdt(refund)} BDT"
        )

        out("\nQ5")
        for s in reports.section_sales(event, date(2026, 12, 30), date(2027, 1, 15))["sections"]:
            out(f"  {s['name']:<7} {s['sold']:>2} of {s['capacity']}  {s['occupancy']}%")
