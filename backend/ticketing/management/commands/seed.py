import json
import os
import secrets
from datetime import datetime
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import transaction

from accounts.models import User
from ticketing import clock
from ticketing.engine.money import POISHA_PER_BDT
from ticketing.engine.signing import sign
from ticketing.models import Booking, Event, Payment
from ticketing.services.holds import create_hold
from ticketing.services.payments import receive_webhook
from ticketing.services.tickets import issue_tickets
from ticketing.services.venues import load_venue

FIXTURES = Path(settings.BASE_DIR) / "fixtures"
DEMO_PASSWORD = "demo-pass-2027"  # public on purpose, listed in the README
ACCOUNTS = {
    "customer@example.com": User.Role.CUSTOMER,
    "customer2@example.com": User.Role.CUSTOMER,
    "organizer@example.com": User.Role.ORGANIZER,
    "organizer2@example.com": User.Role.ORGANIZER,
}


def read_fixture(name: str):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def seed_bookings(event: Event, customer: User) -> list[Booking]:
    """Appendix B, through the same services as a real sale: hold, signed webhook, tickets."""
    bookings = []
    for item in read_fixture("appendix_b.json"):
        with clock.frozen(datetime.fromisoformat(item["at"])):
            booking, _ = create_hold(customer, event, item["seats"], item["coupon"], f"seed-{item['name']}")
            payment = Payment.objects.create(
                booking=booking,
                ref=f"PAY-{secrets.token_urlsafe(18)}",
                amount_bdt=booking.payable // POISHA_PER_BDT,
                created_at=clock.now(),
            )
            body = json.dumps(
                {
                    "event_id": f"evt_{secrets.token_hex(8)}",
                    "type": "payment.succeeded",
                    "payment_ref": payment.ref,
                    "amount": payment.amount_bdt,
                }
            ).encode()
            timestamp = str(int(clock.now().timestamp()))
            receive_webhook(body, timestamp, sign(settings.PAYMENT_WEBHOOK_SECRET, timestamp, body))
            booking.refresh_from_db()
            bookings.append(booking)
    return bookings


class Command(BaseCommand):
    help = "Loads the demo accounts, the Appendix A event with the Appendix B bookings, and a second venue."

    def handle(self, *args, **options):
        # A public server sets its own password. It applies to accounts that do not exist yet.
        password = os.environ.get("SEED_PASSWORD") or DEMO_PASSWORD
        users = {}
        for email, role in ACCOUNTS.items():
            users[email] = User.objects.filter(email=email).first() or User.objects.create_user(
                email, password, role
            )

        if not Event.objects.filter(slug="dhaka-winter-concert").exists():
            with transaction.atomic():
                event = load_venue(
                    read_fixture("venues/dhaka-winter-concert.json"), users["organizer@example.com"]
                )
                bookings = seed_bookings(event, users["customer@example.com"])
            for booking in bookings:
                issue_tickets(booking.id)
            self.stdout.write(f"Seeded {event.name} with {len(bookings)} paid bookings.")
        if not Event.objects.filter(slug="chattogram-acoustic-night").exists():
            event = load_venue(
                read_fixture("venues/chattogram-acoustic-night.json"), users["organizer2@example.com"]
            )
            self.stdout.write(f"Seeded {event.name}.")
