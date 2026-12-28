from datetime import timedelta

import pytest
from django.db import IntegrityError, connection, transaction

from ticketing import clock
from ticketing.api.serializers import booking_data, booking_queryset
from ticketing.models import Booking, Payment, Refund, SeatClaim, Ticket, WebhookDelivery, WebhookEvent
from ticketing.services.tickets import bookings_without_tickets, issue_tickets

from .conftest import EARLY, X, dhaka, post_webhook, send_webhook, webhook_body

# transaction=True: the ticket job is queued after a real commit.
pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture
def held(event, new_customer):
    customer = new_customer()
    booking = customer.booking(event, X, "STAGE15")
    return customer, booking, customer.open_payment(booking)


def test_success_makes_paid_with_one_ticket_per_seat(held):
    customer, booking, payment = held
    assert payment.amount_bdt == 7220
    assert send_webhook(payment).json() == {"outcome": "paid"}
    data = customer.get(f"/api/bookings/{booking.reference}").json()
    assert data["status"] == "paid"
    assert len({seat["ticket"] for seat in data["seats"]}) == 5


def test_paying_twice_opens_one_payment(held):
    customer, booking, _ = held
    customer.post(f"/api/bookings/{booking.reference}/pay")
    assert booking.payments.count() == 1


def test_tc17_failed_after_succeeded(held):
    _, booking, payment = held
    send_webhook(payment)
    assert send_webhook(payment, "payment.failed").json() == {"outcome": "ignored"}
    booking.refresh_from_db()
    payment.refresh_from_db()
    assert (booking.status, payment.status) == ("paid", "succeeded")


def test_succeeded_after_failed(held):
    _, booking, payment = held
    send_webhook(payment, "payment.failed")
    booking.refresh_from_db()
    assert booking.status == "held"  # the customer may try again
    send_webhook(payment)
    booking.refresh_from_db()
    assert booking.status == "paid"


def test_tc18_late_payment_for_seats_sold_to_someone_else(event, held, new_customer, at):
    customer, booking, payment = held
    at(EARLY + timedelta(minutes=9))
    winner = new_customer().buy(event, ["C-1", "C-2"])
    assert send_webhook(payment).json() == {"outcome": "refund_due"}

    booking.refresh_from_db()
    payment.refresh_from_db()
    winner.refresh_from_db()
    assert (booking.status, payment.status, winner.status) == ("refund_due", "refund_due", "paid")
    assert "C-1, C-2" in payment.problem
    assert set(SeatClaim.objects.values_list("booking_id", flat=True)) == {winner.id}
    refund = Refund.objects.get()
    assert (refund.kind, refund.status, refund.amount) == ("late_payment", "due", 722_000)
    assert Ticket.objects.filter(booking_seat__booking=booking).count() == 0


def test_d3_late_payment_with_free_seats_is_confirmed(held, at):
    _, booking, payment = held
    at(EARLY + timedelta(minutes=9))
    assert send_webhook(payment).json() == {"outcome": "paid"}
    booking.refresh_from_db()
    assert booking.payable == 722_000  # still the price of the hold


def test_payment_after_release_is_refunded(held):
    customer, booking, payment = held
    customer.post(f"/api/bookings/{booking.reference}/release")
    assert send_webhook(payment).json() == {"outcome": "refund_due"}
    booking.refresh_from_db()
    assert booking.status == "refund_due"


def test_tc19_changed_body_or_old_timestamp(held):
    _, booking, payment = held
    body = webhook_body(payment)
    now = int(clock.now().timestamp())
    from ticketing.engine.signing import sign

    from .conftest import SECRET

    good = sign(SECRET, str(now), body)
    assert post_webhook(body.replace(b"7220", b"7221"), now, good).status_code == 401
    assert post_webhook(body, now - 360).status_code == 401
    assert post_webhook(body, now + 360).status_code == 401
    assert post_webhook(body, now, "0" * 64).status_code == 401
    booking.refresh_from_db()
    payment.refresh_from_db()
    assert (booking.status, payment.status) == ("held", "pending")
    assert not WebhookEvent.objects.exists()
    assert post_webhook(body, now - 300).status_code == 200


def test_wrong_amount_is_not_confirmed_and_visible(event, organizer, held):
    from .conftest import Api

    _, booking, payment = held
    assert send_webhook(payment, amount=7219).json() == {"outcome": "amount_mismatch"}
    booking.refresh_from_db()
    assert booking.status == "held"
    issue = Api(organizer).get(f"/api/reports/events/{event.id}/issues").json()[0]
    assert issue["problem"] == "The gateway reported 7219 BDT, but 7220 BDT is payable."


def test_every_delivery_is_kept_and_cannot_be_deleted(held):
    _, _, payment = held
    for _ in range(3):
        send_webhook(payment)
    assert (WebhookEvent.objects.count(), WebhookDelivery.objects.count()) == (1, 3)
    with pytest.raises(IntegrityError), transaction.atomic():
        WebhookDelivery.objects.all().delete()


def test_unknown_payment_is_recorded(held):
    _, _, payment = held
    payment.ref = "PAY-nobody"
    assert send_webhook(payment).json() == {"outcome": "unknown_payment"}
    assert WebhookEvent.objects.get().detail


def test_c3_crash_before_the_ticket_job(held, monkeypatch):
    """Committed, then crashed: the gateway's retry queues the job again, and so does the sweep."""
    _, booking, payment = held
    with monkeypatch.context() as crashed:
        crashed.setattr("ticketing.services.payments.queue_tickets", lambda booking_id: None)
        send_webhook(payment)
    assert Ticket.objects.count() == 0
    assert bookings_without_tickets() == [booking.id]
    send_webhook(payment)
    assert Ticket.objects.count() == 5
    assert issue_tickets(booking.id) == 0
    assert bookings_without_tickets() == []


def test_d4_illegal_transition_is_stopped_by_the_database(held):
    _, booking, payment = held
    send_webhook(payment)
    with pytest.raises(IntegrityError, match="paid > held"), transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute(
                "UPDATE ticketing_booking SET status = 'held', paid_at = NULL WHERE id = %s", [booking.id]
            )


def test_d1_a_second_claim_or_sale_is_impossible(event, held, new_customer):
    _, booking, payment = held
    send_webhook(payment)
    other = new_customer().booking(event, ["D-1", "D-2"])
    seat_id = booking.seats.first().seat_id
    with pytest.raises(IntegrityError), transaction.atomic():
        SeatClaim.objects.create(seat_id=seat_id, booking=other)
    with pytest.raises(IntegrityError, match="seat_sold_once"), transaction.atomic():
        other.seats.filter(position=0).update(seat_id=seat_id, sold_at=clock.now())


@pytest.mark.parametrize(
    ("moment", "refund"), [("2027-01-12T19:00:00", 256_315), ("2027-01-12T19:00:01", 142_398)]
)
def test_tc13_cancel_two_seats(event, held, new_customer, at, moment, refund):
    customer, booking, payment = held
    send_webhook(payment)
    at(dhaka(moment))
    path = f"/api/bookings/{booking.reference}/cancel"
    response = customer.post(path, {"seats": ["C-1", "G-3"]})
    assert response.json()["refund"] == refund
    assert response.json()["booking"]["status"] == "paid"
    assert customer.post(path, {"seats": ["C-1"]}).status_code == 409  # no second refund
    assert new_customer().hold(event, ["C-1"]).status_code == 201  # back on sale

    rest = customer.post(path, {"seats": ["C-2", "G-1", "G-2"]}).json()
    assert rest["booking"]["status"] == "cancelled"


def test_gateway_retries_with_a_new_signature(held, settings, monkeypatch, at):
    import httpx

    from gateway.delivery import RETRY_DELAYS, deliver
    from gateway.models import Charge, Delivery

    _, booking, payment = held
    sent = []

    def fake_post(url, content, headers, timeout):
        sent.append((content, headers["X-Timestamp"], headers["X-Signature"]))
        return httpx.Response(500)

    monkeypatch.setattr("gateway.delivery.httpx.post", fake_post)
    charge = Charge.objects.get(ref=payment.ref)
    delivery = Delivery.objects.create(
        charge=charge, event_id="evt_retry", type="payment.succeeded", due_at=clock.now()
    )
    for _ in range(10):
        delivery.refresh_from_db()
        if delivery.due_at is None:
            break
        at(delivery.due_at)
        deliver(delivery.id)
        deliver(delivery.id)  # not due yet: does nothing
    assert len(sent) == 1 + len(RETRY_DELAYS) == 6
    assert len({content for content, _, _ in sent}) == 1  # the same event_id
    assert len({signature for _, _, signature in sent}) == 6


def test_unpaid_gateway_page_offers_four_choices(held):
    customer, _, payment = held
    page = customer.get(f"/gateway/pay/{payment.ref}").content.decode()
    assert page.count('name="choice"') == 4
    assert Payment.objects.get().status == "pending"


def test_page_keeps_waiting_when_the_webhook_lands_between_two_reads(held):
    """The booking was read before the webhook and its payments after it: held, but already paid for."""
    _, booking, payment = held
    stale = Booking.objects.select_related("event").get(id=booking.id)
    send_webhook(payment)
    data = booking_data(stale)
    assert (data["status"], data["payment_status"]) == ("held", "succeeded")
    assert data["awaiting_payment"] is True

    fresh = booking_data(booking_queryset().get(id=booking.id))
    assert (fresh["status"], fresh["awaiting_payment"]) == ("paid", False)
