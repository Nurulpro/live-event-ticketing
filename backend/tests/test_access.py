import pytest
from channels.testing import WebsocketCommunicator
from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.test import Client

from ticketing.consumers import SeatMapConsumer
from ticketing.models import Event

from .conftest import Api

pytestmark = pytest.mark.django_db

REPORTS = ("overview", "daily?from=2027-01-01&to=2027-01-02", "bookings", "issues")


def test_tc20_foreign_booking_is_404(event, new_customer):
    booking = new_customer().booking(event, ["C-1", "C-2"])
    stranger = new_customer()
    path = f"/api/bookings/{booking.reference}"
    assert stranger.get(path).status_code == 404
    for action in ("pay", "release", "cancel"):
        assert stranger.post(f"{path}/{action}", {"seats": ["C-1"]}).status_code == 404
    assert stranger.get("/api/bookings").json() == []


@pytest.mark.parametrize("report", REPORTS)
def test_tc20_reports_need_an_organizer(event, organizer, new_customer, report):
    path = f"/api/reports/events/{event.id}/{report}"
    assert new_customer().get(path).status_code == 403
    assert Client().get(path).status_code == 401
    assert Api(organizer).get(path).status_code == 200


def test_organizers_see_only_their_own_events(event, organizer):
    other = Api(get_user_model().objects.create_user("other@test.dev", "pw", "organizer"))
    assert other.get("/api/events").json() == []
    for path in (f"/api/events/{event.id}", f"/api/events/{event.id}/seats"):
        assert other.get(path).status_code == 404
    assert other.get(f"/api/reports/events/{event.id}/overview").status_code == 404
    assert len(Api(organizer).get("/api/events").json()) == 1


def test_an_organizer_cannot_hold_seats(event, organizer):
    assert Api(organizer).hold(event, ["C-1", "C-2"]).status_code == 403


def test_unlisted_events_are_hidden_from_customers(event, new_customer):
    Event.objects.update(is_listed=False)
    customer = new_customer()
    assert customer.get(f"/api/events/{event.id}").status_code == 404
    assert customer.hold(event, ["C-1", "C-2"]).status_code == 404


def test_login_needs_a_csrf_token_and_the_right_password(new_customer):
    new_customer()
    client = Client(enforce_csrf_checks=True)
    data = {"email": "CUSTOMER1@test.dev", "password": "pw"}
    assert client.post("/api/auth/login", data, "application/json").status_code == 403
    client.get("/api/auth/me")
    headers = {"X-CSRFToken": client.cookies["csrftoken"].value}
    wrong = client.post("/api/auth/login", data | {"password": "no"}, "application/json", headers=headers)
    assert wrong.status_code == 400
    right = client.post("/api/auth/login", data, "application/json", headers=headers)
    assert right.json()["user"] == {"email": "customer1@test.dev", "role": "customer"}
    assert client.cookies["sessionid"]["httponly"]


def test_login_works_without_the_counter_of_the_limit(new_customer, monkeypatch):
    new_customer()

    def broken(*args):
        raise ConnectionError("redis is down")

    monkeypatch.setattr("rest_framework.throttling.ScopedRateThrottle.allow_request", broken)
    data = {"email": "customer1@test.dev", "password": "pw"}
    assert Client().post("/api/auth/login", data, "application/json").status_code == 200


async def close_code(user, event_id):
    socket = connect(user, event_id)
    await socket.connect()
    message = await socket.receive_output()
    return message.get("code")


def connect(user, event_id):
    socket = WebsocketCommunicator(SeatMapConsumer.as_asgi(), f"/ws/events/{event_id}")
    socket.scope["user"] = user
    socket.scope["url_route"] = {"kwargs": {"event_id": event_id}}
    return socket


@pytest.mark.django_db(transaction=True)
async def test_websocket_checks_permissions(event):
    from asgiref.sync import sync_to_async

    create = sync_to_async(get_user_model().objects.create_user)
    stranger = await create("other@test.dev", "pw", "organizer")
    assert await close_code(AnonymousUser(), event.id) == 4404
    assert await close_code(stranger, event.id) == 4404
    assert await close_code(await create("c@test.dev", "pw"), event.id + 999) == 4404
