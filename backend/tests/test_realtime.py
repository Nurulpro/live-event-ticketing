"""TC-21 at protocol level. The browser part is in frontend/e2e."""

import time

import pytest
from asgiref.sync import sync_to_async

from .conftest import EARLY
from .test_access import connect

pytestmark = pytest.mark.django_db(transaction=True)


def apply(seats, message):
    for seat in message["seats"]:
        if seat["status"] == "free":
            seats.pop(seat["id"], None)
        else:
            seats[seat["id"]] = seat["status"]


async def test_tc21_push_within_a_second_and_catch_up_after_a_gap(event, new_customer):
    customer = await sync_to_async(new_customer)()
    hold, buy = sync_to_async(customer.booking), sync_to_async(customer.buy)
    snapshot_view = sync_to_async(lambda: customer.get(f"/api/events/{event.id}/seats").json())

    online = connect(customer.user, event.id)
    assert (await online.connect())[0]
    assert await online.receive_json_from() == {"type": "version", "version": 0}

    started = time.monotonic()
    await hold(event, ["C-1", "C-2"])
    message = await online.receive_json_from(timeout=1)
    assert time.monotonic() - started < 1
    assert message["version"] == 1
    assert message["seats"][0] == {
        "id": "C-1",
        "status": "held",
        "until": int(EARLY.timestamp() * 1000) + 480_000,
    }

    # This browser saw version 1 and then lost its network.
    offline_version = message["version"]
    await buy(event, ["D-1", "D-2"])
    seats = {}
    apply(seats, message)
    for expected in (2, 3):
        change = await online.receive_json_from(timeout=1)
        assert change["version"] == expected
        apply(seats, change)

    back = connect(customer.user, event.id)
    await back.connect()
    hello = await back.receive_json_from()
    assert hello["version"] > offline_version  # this is how it notices
    snapshot = await snapshot_view()
    assert snapshot["version"] == hello["version"] == 3
    assert {s["id"]: s["status"] for s in snapshot["seats"]} == seats
    await online.send_json_to({"type": "sync"})
    assert await online.receive_json_from() == {"type": "version", "version": 3}
    await online.disconnect()
    await back.disconnect()


def test_a_broken_broadcast_does_not_break_the_hold(event, new_customer, monkeypatch):
    def broken():
        raise ConnectionError("redis is down")

    monkeypatch.setattr("ticketing.services.realtime.get_channel_layer", broken)
    assert new_customer().hold(event, ["C-1", "C-2"]).status_code == 201
    event.refresh_from_db()
    assert event.seat_version == 1
