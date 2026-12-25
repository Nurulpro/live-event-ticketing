import json
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from django.contrib.auth import get_user_model
from django.test import Client

from ticketing import clock
from ticketing.engine.signing import sign
from ticketing.models import Booking, Payment
from ticketing.services.venues import load_venue

DHAKA = ZoneInfo("Asia/Dhaka")
FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"
SECRET = "whsec_fullstack_test"


def dhaka(text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=DHAKA)


EARLY = dhaka("2026-12-31T23:59:59")


def seat_ids(row: str, *numbers: int) -> list[str]:
    return [f"{row}-{n}" for n in numbers]


X = ["C-1", "C-2", "G-1", "G-2", "G-3"]
Y = seat_ids("A", 1, 2, 3, 4, 5, 6)
Z = seat_ids("H", 1, 2, 3, 4)


@pytest.fixture
def at():
    """at(moment) sets the server clock until the end of the test."""
    contexts = []

    def set_clock(moment: datetime) -> None:
        context = clock.frozen(moment)
        context.__enter__()
        contexts.append(context)

    set_clock(EARLY)
    yield set_clock
    for context in reversed(contexts):
        context.__exit__(None, None, None)


@pytest.fixture
def organizer(db):
    return get_user_model().objects.create_user("organizer@test.dev", "pw", "organizer")


@pytest.fixture
def venue_data():
    return json.loads((FIXTURES / "venues/dhaka-winter-concert.json").read_text(encoding="utf-8"))


@pytest.fixture
def event(organizer, venue_data, at):
    return load_venue(venue_data, organizer)


@pytest.fixture
def new_customer(db):
    count = 0

    def create() -> "Api":
        nonlocal count
        count += 1
        return Api(get_user_model().objects.create_user(f"customer{count}@test.dev", "pw"))

    return create


class Api:
    """One signed-in account, talking to the real URLs."""

    def __init__(self, user):
        self.user = user
        self.client = Client()
        self.client.force_login(user)
        self.keys = 0

    def get(self, path):
        return self.client.get(path)

    def post(self, path, data=None, **headers):
        return self.client.post(path, json.dumps(data or {}), "application/json", headers=headers)

    def hold(self, event, seats, coupon="", key=None):
        self.keys += 1
        data = {"event_id": event.id, "seats": seats, "coupon": coupon}
        return self.post("/holds", data, **{"Idempotency-Key": key or f"key-{self.keys}"})

    def booking(self, event, seats, coupon=""):
        response = self.hold(event, seats, coupon)
        assert response.status_code == 201, response.content
        return Booking.objects.get(reference=response.json()["reference"])

    def open_payment(self, booking) -> Payment:
        response = self.post(f"/api/bookings/{booking.reference}/pay")
        assert response.status_code == 200, response.content
        return booking.payments.get(status="pending")

    def buy(self, event, seats, coupon=""):
        booking = self.booking(event, seats, coupon)
        payment = self.open_payment(booking)
        assert send_webhook(payment).status_code == 200
        booking.refresh_from_db()
        assert booking.status == "paid"
        return booking


def webhook_body(payment, kind="payment.succeeded", event_id=None, amount=None) -> bytes:
    return json.dumps(
        {
            "event_id": event_id or f"evt_{kind}_{payment.ref}",
            "type": kind,
            "payment_ref": payment.ref,
            "amount": payment.amount_bdt if amount is None else amount,
        },
        separators=(",", ":"),
    ).encode()


def post_webhook(body: bytes, timestamp: int | None = None, signature: str | None = None):
    stamp = str(int(clock.now().timestamp()) if timestamp is None else timestamp)
    headers = {"X-Timestamp": stamp, "X-Signature": signature or sign(SECRET, stamp, body)}
    return Client().post("/webhooks/payment", body, "application/json", headers=headers)


def send_webhook(payment, kind="payment.succeeded", **options):
    return post_webhook(webhook_body(payment, kind, **options))
