"""TC-05 to TC-07 and TC-15 to TC-16 with real threads, each with its own PostgreSQL connection."""

import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
from django.db import connections

from ticketing.models import Booking, SeatClaim, Ticket, WebhookDelivery, WebhookEvent
from ticketing.services.tickets import issue_tickets

from .conftest import post_webhook as post_raw_webhook
from .conftest import seat_ids, webhook_body

pytestmark = pytest.mark.django_db(transaction=True)


def at_once(*calls):
    """Starts all calls behind one barrier and returns their results in order."""
    barrier = threading.Barrier(len(calls))

    def run(call):
        try:
            connections["default"].ensure_connection()
            barrier.wait(timeout=30)
            return call()
        finally:
            connections.close_all()

    with ThreadPoolExecutor(len(calls)) as pool:
        return list(pool.map(run, calls))


def clear_venue():
    from django.db import connection

    with connection.cursor() as cursor:
        cursor.execute("TRUNCATE ticketing_booking CASCADE")


def test_tc05_fifty_customers_one_hold(event, new_customer):
    customers = [new_customer() for _ in range(50)]
    responses = at_once(*[lambda c=c: c.hold(event, ["C-1", "C-2"]) for c in customers])
    codes = sorted(r.status_code for r in responses)
    assert codes == [201] + [409] * 49
    assert all(r.json()["error"]["taken"] == ["C-1", "C-2"] for r in responses if r.status_code == 409)
    assert (Booking.objects.count(), SeatClaim.objects.count()) == (1, 2)


def test_tc06_never_leaves_e3_alone(event, new_customer):
    first, second = new_customer(), new_customer()
    event.__class__.objects.update(hold_limit=100)
    event.refresh_from_db()
    for _ in range(20):
        a, b = at_once(lambda: first.hold(event, ["E-1", "E-2"]), lambda: second.hold(event, ["E-4", "E-5"]))
        assert sorted([a.status_code, b.status_code]) == [201, 422]
        loser = a if a.status_code == 422 else b
        assert loser.json()["error"]["violations"][0]["seats"] == ["E-3"]
        clear_venue()


def test_tc07_opposite_order_no_deadlock(event, new_customer):
    first, second = new_customer(), new_customer()
    event.__class__.objects.update(hold_limit=100)
    event.refresh_from_db()
    for _ in range(20):
        responses = at_once(
            lambda: first.hold(event, ["C-1", "C-2", "C-3"]),
            lambda: second.hold(event, ["C-3", "C-2", "C-1"]),
        )
        assert sorted(r.status_code for r in responses) == [201, 409]
        clear_venue()


def test_opposite_order_over_many_rows(event, new_customer):
    first, second = new_customer(), new_customer()
    seats = [label for row in "CDG" for label in seat_ids(row, 1, 2)]
    responses = at_once(lambda: first.hold(event, seats), lambda: second.hold(event, list(reversed(seats))))
    assert sorted(r.status_code for r in responses) == [201, 409]


def test_tc15_double_click_in_parallel(event, new_customer):
    customer = new_customer()
    responses = at_once(*[lambda: customer.hold(event, ["C-1", "C-2"], key="double") for _ in range(4)])
    assert [r.status_code for r in responses] == [201] * 4
    assert len({r.content for r in responses}) == 1
    assert Booking.objects.count() == 1


def test_tc16_same_event_three_times(event, new_customer):
    customer = new_customer()
    booking = customer.booking(event, ["C-1", "C-2", "C-3"])
    body = webhook_body(customer.open_payment(booking))
    responses = at_once(*[lambda: post_raw_webhook(body)] * 3)
    assert [r.status_code for r in responses] == [200] * 3
    booking.refresh_from_db()
    assert booking.status == "paid"
    assert Ticket.objects.count() == 3
    assert (WebhookEvent.objects.count(), WebhookDelivery.objects.count()) == (1, 3)


def test_ticket_job_twice_at_once(event, new_customer, monkeypatch):
    monkeypatch.setattr("ticketing.services.payments.queue_tickets", lambda booking_id: None)
    booking = new_customer().buy(event, ["C-1", "C-2"])
    assert Ticket.objects.count() == 0
    assert sorted(at_once(*[lambda: issue_tickets(booking.id)] * 3)) == [0, 0, 2]
    assert Ticket.objects.count() == 2


def test_two_payments_for_one_booking_settle_once(event, new_customer):
    customer = new_customer()
    booking = customer.booking(event, ["C-1", "C-2"])
    first = customer.open_payment(booking)
    first.status = "failed"
    first.save()
    second = customer.open_payment(booking)
    responses = at_once(*[lambda p=p: post_raw_webhook(webhook_body(p)) for p in (first, second)])
    assert sorted(r.json()["outcome"] for r in responses) == ["paid", "refund_due"]
