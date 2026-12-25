from datetime import timedelta

import pytest

from ticketing import clock
from ticketing.models import Booking, SeatClaim
from ticketing.services.holds import expire_due_holds

from .conftest import EARLY, seat_ids

pytestmark = pytest.mark.django_db


def error(response):
    return response.json()["error"]


def lonely(response):
    return next(v["seats"] for v in error(response)["violations"] if v["rule"] == "LONELY_SEAT")


def test_tc01_seven_seats(event, new_customer):
    response = new_customer().hold(event, seat_ids("C", 1, 2, 3, 4, 5, 6, 7))
    assert response.status_code == 422
    assert [v["rule"] for v in error(response)["violations"]] == ["MAX_SEATS"]
    assert not Booking.objects.exists()


def test_tc02_leaves_one_alone(event, new_customer):
    new_customer().buy(event, seat_ids("C", 1, 2, 3, 4))
    customer = new_customer()
    blocked = customer.hold(event, ["C-6", "C-7"])
    assert blocked.status_code == 422
    assert lonely(blocked) == ["C-5"]
    assert customer.hold(event, ["C-5", "C-6"]).status_code == 201


def test_tc03_both_lonely_seats_listed(event, new_customer):
    response = new_customer().hold(event, ["D-2", "D-3", "D-5"])
    assert response.status_code == 422
    assert lonely(response) == ["D-1", "D-4"]


def test_tc04_seat_that_was_already_alone(event, new_customer):
    # The plain rule would refuse F-1 and F-3 as a selection, so they are bought together with F-2 ...
    first = new_customer().buy(event, ["F-1", "F-2", "F-3"])
    owner = first.user
    # ... which is then cancelled and goes back on sale.
    from ticketing.services.cancellations import cancel_seats

    cancel_seats(owner, first.reference, ["F-2"])
    assert new_customer().hold(event, ["F-2"]).status_code == 201


def test_taken_seats_answer_409_with_exactly_those(event, new_customer):
    new_customer().booking(event, ["C-1", "C-2"])
    response = new_customer().hold(event, ["C-2", "C-3", "C-4"])
    assert response.status_code == 409
    assert error(response)["taken"] == ["C-2"]


def test_a_refused_hold_keeps_nothing(event, new_customer):
    new_customer().booking(event, ["C-1", "C-2"])
    new_customer().hold(event, ["G-1", "G-2", "C-2"])
    assert SeatClaim.objects.count() == 2


def test_tc14_expired_hold_is_free_without_the_worker(event, new_customer, at):
    old = new_customer().booking(event, ["C-1", "C-2"])
    at(EARLY + timedelta(minutes=8) - timedelta(seconds=1))
    other = new_customer()
    assert other.hold(event, ["C-1", "C-2"]).status_code == 409
    at(EARLY + timedelta(minutes=8))
    assert other.hold(event, ["C-1", "C-2"]).status_code == 201
    old.refresh_from_db()
    assert old.status == "held"  # nobody has written the expiry down yet
    expire_due_holds()
    old.refresh_from_db()
    assert old.status == "expired"
    assert SeatClaim.objects.count() == 2  # the sweep leaves the new owner's claims alone


def test_expired_hold_reads_as_expired(event, new_customer, at):
    customer = new_customer()
    booking = customer.booking(event, ["C-1", "C-2"])
    at(EARLY + timedelta(minutes=8))
    assert customer.get(f"/api/bookings/{booking.reference}").json()["status"] == "expired"
    assert customer.get(f"/api/events/{event.id}/seats").json()["seats"] == []
    assert customer.post(f"/api/bookings/{booking.reference}/pay").status_code == 409


def test_tc15_same_key_returns_the_same_hold(event, new_customer):
    customer = new_customer()
    first = customer.hold(event, ["C-1", "C-2"], key="click")
    second = customer.hold(event, ["C-1", "C-2"], key="click")
    assert (first.status_code, second.status_code) == (201, 201)
    assert first.json() == second.json()
    assert Booking.objects.count() == 1


def test_same_key_with_other_seats_is_refused(event, new_customer):
    customer = new_customer()
    customer.hold(event, ["C-1", "C-2"], key="click")
    response = customer.hold(event, ["D-1", "D-2"], key="click")
    assert (response.status_code, error(response)["code"]) == (422, "IDEMPOTENCY_KEY_REUSED")


def test_key_is_required_and_belongs_to_one_account(event, new_customer):
    data = {"event_id": event.id, "seats": ["C-1", "C-2"]}
    assert new_customer().post("/holds", data).status_code == 400
    assert new_customer().hold(event, ["C-1", "C-2"], key="same").status_code == 201
    assert new_customer().hold(event, ["D-1", "D-2"], key="same").status_code == 201


def test_unknown_and_empty_selection(event, new_customer):
    customer = new_customer()
    response = customer.hold(event, ["I-1", "C-13", "C-1"])
    assert response.status_code == 422
    assert error(response)["violations"][0]["seats"] == ["C-13", "I-1"]
    assert customer.hold(event, []).status_code == 422


def test_hold_rate_limit_counts_per_account(event, new_customer, at):
    customer = new_customer()
    for _ in range(event.hold_limit):
        booking = customer.booking(event, seat_ids("C", 1, 2))
        customer.post(f"/api/bookings/{booking.reference}/release")
    response = customer.hold(event, seat_ids("C", 1, 2))
    assert response.status_code == 429
    assert response["Retry-After"] == "61"
    assert new_customer().hold(event, seat_ids("D", 1, 2)).status_code == 201
    at(clock.now() + timedelta(seconds=event.hold_limit_window_seconds))
    assert customer.hold(event, seat_ids("C", 1, 2)).status_code == 201


def test_release_frees_the_seats(event, new_customer):
    customer = new_customer()
    booking = customer.booking(event, ["C-1", "C-2"])
    response = customer.post(f"/api/bookings/{booking.reference}/release")
    assert response.json()["status"] == "released"
    assert new_customer().hold(event, ["C-1", "C-2"]).status_code == 201


def test_no_sale_after_the_start(event, new_customer, at):
    at(event.starts_at)
    assert error(new_customer().hold(event, ["C-1", "C-2"]))["code"] == "EVENT_STARTED"


def test_price_is_fixed_when_the_hold_is_created(event, new_customer, at):
    customer = new_customer()
    booking = customer.booking(event, ["C-1", "C-2", "G-1", "G-2", "G-3"], "stage15")
    at(EARLY + timedelta(minutes=2))  # the early bird is over now
    assert customer.get(f"/api/bookings/{booking.reference}").json()["price"]["payable"] == 722_000


def test_quote_previews_price_and_violations(event, new_customer):
    customer = new_customer()
    data = customer.post(f"/api/events/{event.id}/quote", {"seats": ["D-2", "D-3", "D-5"]}).json()
    assert data["violations"][0]["seats"] == ["D-1", "D-4"]
    assert data["price"]["gross"] == 675_000


def test_suggestion_can_be_held(event, new_customer):
    customer = new_customer()
    for _ in range(6):
        seats = customer.get(f"/api/events/{event.id}/suggest?seats=3").json()["seats"]
        assert customer.hold(event, seats).status_code == 201
