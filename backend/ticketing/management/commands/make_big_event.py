import random
import secrets
from datetime import timedelta

from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction

from accounts.models import User
from ticketing import clock
from ticketing.engine.pricing import PricedSeat, price_booking
from ticketing.engine.refunds import seat_refund
from ticketing.models import Event, Section
from ticketing.services.holds import new_reference
from ticketing.services.rules import load_promotions
from ticketing.services.venues import load_venue

SLUG = "load-test-arena"
SEATS_PER_ROW = 100
DAYS = 90
SECTIONS = {"Floor": 4000, "Lower ring": 2500, "Upper ring": 1500, "Standing back": 800}
BOOKING_COLUMNS = (
    "id reference event_id user_id customer_email status idempotency_key request_hash held_at "
    "hold_expires_at paid_at tickets_issued_at coupon_entered coupon_result discount_code "
    "gross early_bird subtotal discount service_fee vat payable"
).split()
LINE_COLUMNS = (
    "booking_id seat_id event_id section_id position price early_bird net_price sold_at cancelled_at refund"
).split()
REFUND_COLUMNS = "event_id booking_id payment_id kind status amount created_at".split()


def copy_rows(table: str, columns: list[str], rows) -> None:
    with connection.cursor() as cursor:
        with cursor.copy(f"COPY {table} ({', '.join(columns)}) FROM STDIN") as copy:
            for row in rows:
                copy.write_row(row)
    settle(table)


def settle(table: str) -> None:
    """Fresh statistics, and the foreign keys checked table by table instead of all at the commit."""
    with connection.cursor() as cursor:
        cursor.execute(f"ANALYZE {table}")
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
        cursor.execute("SET CONSTRAINTS ALL DEFERRED")


class Command(BaseCommand):
    help = "Creates an unlisted event with many paid bookings, for the reports. Prices come from the engine."

    def add_arguments(self, parser):
        parser.add_argument("--bookings", type=int, default=200_000)
        parser.add_argument("--customers", type=int, default=20_000)
        parser.add_argument("--organizer", default="organizer@example.com")

    def handle(self, *args, bookings, customers, organizer, **options):
        if Event.objects.filter(slug=SLUG).exists():
            raise CommandError(f"The event {SLUG} exists already.")
        owner = User.objects.get(email=organizer, role=User.Role.ORGANIZER)
        with transaction.atomic():
            event = self.make_event(owner, bookings)
            settle("ticketing_seat")
            self.stdout.write(f"{event.seats.count():,} seats")
            buyers = self.make_customers(customers)
            settle("accounts_user")
            self.fill(event, bookings, buyers)
        with connection.cursor() as cursor:
            # What autovacuum would do a little later: statistics, and index-only scans.
            cursor.execute("VACUUM ANALYZE ticketing_booking, ticketing_bookingseat, ticketing_refund")
            cursor.execute("ANALYZE")
        self.stdout.write(f"{bookings:,} paid bookings for event {event.id} ({event.name})")

    def make_event(self, owner, bookings) -> Event:
        # Two seats per booking on average, and a tenth of the hall stays empty.
        rows = -(-bookings * 2 * 11 // 10 // SEATS_PER_ROW // len(SECTIONS)) + 1
        data = {
            "slug": SLUG,
            "name": "Load Test Arena",
            "venue": "Test only",
            "starts_at": (clock.now() + timedelta(days=60)).isoformat(),
            "timezone": "Asia/Dhaka",
            "is_listed": False,
            "max_seats_per_booking": 6,
            "hold_seconds": 480,
            "hold_limit": 10,
            "hold_limit_window_seconds": 60,
            "service_fee": {"percent": "2.5", "min_bdt": 40, "max_bdt": 150},
            "vat_percent": "5",
            "refund_tiers": [{"min_hours_before": 72, "percent": "90"}],
            "promotions": [
                {"code": "TRIO", "name": "Three or more", "kind": "group", "percent": "8", "min_seats": 3}
            ],
            "sections": [
                {
                    "name": name,
                    "price_bdt": price,
                    "rows": [f"{name[0]}{number}" for number in range(1, rows + 1)],
                    "seats_per_row": SEATS_PER_ROW,
                }
                for name, price in SECTIONS.items()
            ],
        }
        return load_venue(data, owner)

    def make_customers(self, count) -> list[tuple[int, str]]:
        User.objects.bulk_create(
            [User(email=f"buyer{n:05}@load.test", role="customer", password="!") for n in range(count)],
            batch_size=5000,
            ignore_conflicts=True,
        )
        return list(User.objects.filter(email__endswith="@load.test").values_list("id", "email"))

    def fill(self, event, count, customers):
        generator = random.Random(2027)
        rules = load_promotions(event)
        sections = list(Section.objects.filter(event=event))
        free = {
            s.id: iter(
                event.seats.filter(row__section=s)
                .order_by("row__position", "number")
                .values_list("id", flat=True)
            )
            for s in sections
        }
        end = clock.now()
        times = sorted(end - timedelta(seconds=generator.randrange(DAYS * 86_400)) for _ in range(count))

        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT nextval(pg_get_serial_sequence('ticketing_booking', 'id')) "
                "FROM generate_series(1, %s)",
                [count],
            )
            ids = [row[0] for row in cursor.fetchall()]

        prices = {
            (s.id, size): price_booking(
                [PricedSeat("", s.id, 0, n, s.price) for n in range(size)], rules, "", end
            )
            for s in sections
            for size in (1, 2, 3)
        }
        bookings, lines, refunds = [], [], []
        for index, (booking_id, paid_at) in enumerate(zip(ids, times, strict=True)):
            section = sections[index % len(sections)]
            price = prices[section.id, 1 + (index // len(sections)) % 3]
            user_id, email = generator.choice(customers)
            cancelled = generator.random() < 0.02
            cancelled_at = min(end, paid_at + timedelta(hours=5)) if cancelled else None
            refunded = 0
            for position, seat in enumerate(price.seats):
                refund = seat_refund(seat.net, 9000) if cancelled else None
                refunded += refund or 0
                lines.append(
                    (booking_id, next(free[section.id]), event.id, section.id, position, section.price)
                    + (seat.early_bird, seat.net, paid_at, cancelled_at, refund)
                )
            if cancelled:
                refunds.append((event.id, booking_id, None, "cancellation", "paid", refunded, cancelled_at))
            held_at = paid_at - timedelta(seconds=generator.randrange(20, 400))
            bookings.append(
                (booking_id, new_reference(), event.id, user_id, email, "cancelled" if cancelled else "paid")
                + (f"load-{booking_id}", secrets.token_hex(8), held_at, held_at + timedelta(minutes=8))
                + (paid_at, paid_at, "", "none", price.discount_code, price.gross, price.early_bird)
                + (price.subtotal, price.discount, price.service_fee, price.vat, price.payable)
            )
        copy_rows("ticketing_booking", BOOKING_COLUMNS, bookings)
        copy_rows("ticketing_bookingseat", LINE_COLUMNS, lines)
        copy_rows("ticketing_refund", REFUND_COLUMNS, refunds)
        with connection.cursor() as cursor:
            cursor.execute(
                "INSERT INTO ticketing_seatclaim (seat_id, booking_id) SELECT seat_id, booking_id "
                "FROM ticketing_bookingseat WHERE event_id = %s AND cancelled_at IS NULL",
                [event.id],
            )
            settle("ticketing_seatclaim")
            cursor.execute(
                "INSERT INTO ticketing_ticket (booking_seat_id, code, created_at) "
                "SELECT id, upper(md5(random()::text || id)), sold_at "
                "FROM ticketing_bookingseat WHERE event_id = %s",
                [event.id],
            )
