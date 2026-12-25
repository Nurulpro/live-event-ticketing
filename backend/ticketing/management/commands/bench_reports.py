import statistics
import time

from django.core.management.base import BaseCommand, CommandError
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext

from ticketing.api.report_params import encode_cursor
from ticketing.models import Booking, Event

from .make_big_event import SLUG

ROUNDS = 15
LIMIT_MS = 300


class Command(BaseCommand):
    help = (
        "Times every report endpoint on the big event: full request, from URL to JSON, and its SQL queries."
    )

    def add_arguments(self, parser):
        parser.add_argument("--explain", action="store_true", help="Also print the plan of each query")

    def handle(self, *args, explain, **options):
        event = Event.objects.filter(slug=SLUG).select_related("organizer").first()
        if event is None:
            raise CommandError("Run make_big_event first.")
        client = Client(headers={"host": "localhost"})
        client.force_login(event.organizer)
        base = f"/api/reports/events/{event.id}"
        overview = client.get(f"{base}/overview").json()
        days = f"from={overview['first_sale'][:10]}&to={overview['last_sale'][:10]}"
        section = overview["sections"][1]["id"]
        deep = Booking.objects.filter(event=event).order_by("-held_at", "-id")[124_999]
        cursor = encode_cursor(deep.held_at, deep.id)

        slow = 0
        self.stdout.write(f"{'endpoint':<34}{'median ms':>10}{'max ms':>9}{'queries':>9}")
        for name, path in {
            "overview": "overview",
            "daily, all 90 days": f"daily?{days}",
            "sections, all 90 days": f"sections?{days}",
            "bookings, page 1": f"bookings?{days}",
            "bookings, page 1, 100 rows": f"bookings?{days}&size=100",
            "bookings, page 5,001": f"bookings?{days}&cursor={cursor}",
            "bookings, email of one buyer": f"bookings?{days}&email=buyer01234",
            "bookings, email matches all": f"bookings?{days}&email=load.test",
            "bookings, email matches nobody": f"bookings?{days}&email=nobody",
            "bookings, status cancelled": f"bookings?{days}&status=cancelled",
            "bookings, status refund_due": f"bookings?{days}&status=refund_due",
            "bookings, one section": f"bookings?{days}&section={section}",
            "issues": "issues",
        }.items():
            times = []
            for _ in range(ROUNDS):
                started = time.perf_counter()
                response = client.get(f"{base}/{path}")
                times.append((time.perf_counter() - started) * 1000)
                assert response.status_code == 200, response.content
            with CaptureQueriesContext(connection) as queries:
                client.get(f"{base}/{path}")
            worst = max(times)
            slow += worst >= LIMIT_MS
            self.stdout.write(f"{name:<34}{statistics.median(times):>10.1f}{worst:>9.1f}{len(queries):>9}")
            if explain:
                self.explain([q["sql"] for q in queries])
        client.logout()
        if slow:
            raise CommandError(f"{slow} endpoints took {LIMIT_MS} ms or more.")

    def explain(self, statements):
        with connection.cursor() as cursor:
            for sql in statements:
                if "ticketing_booking" in sql or "ticketing_refund" in sql:
                    cursor.execute("EXPLAIN (ANALYZE, BUFFERS) " + sql)
                    self.stdout.write("\n".join(f"      {row[0]}" for row in cursor.fetchall()) + "\n")
