"""Reports, TC-22 (constant number of queries), the data-driven rule, and Appendix B."""

import json
from datetime import datetime

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from ticketing.management.commands.seed import seed_bookings
from ticketing.services.venues import load_venue

from .conftest import FIXTURES, Api

pytestmark = pytest.mark.django_db

RANGE = "from=2026-12-30&to=2027-01-10"


@pytest.fixture
def seeded(event, new_customer):
    return seed_bookings(event, new_customer().user)


def test_q1_payables(seeded):
    assert [b.payable // 100 for b in seeded] == [7508, 7808, 3623, 4117, 7910, 20444]


def test_q2_revenue_per_business_day_with_empty_days(event, organizer, seeded):
    data = Api(organizer).get(f"/api/reports/events/{event.id}/daily?{RANGE}").json()
    assert len(data["days"]) == 12
    revenue = {d["day"]: d["revenue"] // 100 for d in data["days"] if d["bookings"]}
    assert revenue == {
        "2026-12-30": 7508,
        "2026-12-31": 7808 + 3623,
        "2027-01-01": 4117,
        "2027-01-10": 7910 + 20444,
    }


def test_q4_q5_refund_and_occupancy(event, organizer, seeded, at):
    at(datetime.fromisoformat("2027-01-12T13:00:01Z"))
    b2 = seeded[1]
    refund = Api(b2.user).post(f"/api/bookings/{b2.reference}/cancel", {"seats": ["C-3", "C-4"]}).json()
    assert refund["refund"] == 182_160
    data = Api(organizer).get(f"/api/reports/events/{event.id}/sections?from=2026-12-30&to=2027-01-15").json()
    assert [s["name"] for s in data["sections"]] == ["VIP", "GOLD", "SILVER"]
    assert {s["name"]: (s["sold"], s["occupancy"]) for s in data["sections"]} == {
        "VIP": (8, "40.00"),
        "GOLD": (5, "10.42"),
        "SILVER": (7, "7.78"),
    }
    assert data["refunds_paid"] == 182_160


def test_booking_list_search_filter_and_pages(event, organizer, seeded, new_customer, at):
    new_customer().booking(event, ["E-1", "E-2"])
    api = Api(organizer)
    path = f"/api/reports/events/{event.id}/bookings"
    assert api.get(f"{path}?email=CUSTOMER2").json()["total"] == 1
    assert api.get(f"{path}?status=paid").json()["total"] == 6
    vip = next(s["id"] for s in api.get(f"/api/events/{event.id}").json()["sections"] if s["name"] == "VIP")
    assert api.get(f"{path}?section={vip}").json()["total"] == 2

    seen, cursor = [], ""
    while cursor is not None:
        page = api.get(f"{path}?size=2&cursor={cursor}").json()
        seen += [b["reference"] for b in page["bookings"]]
        cursor = page["next"]
    assert len(seen) == len(set(seen)) == 7
    assert api.get(f"{path}?cursor=nonsense").status_code == 400
    assert api.get(f"{path}?email=%25").json()["total"] == 0  # a wildcard is a plain character


def test_tc22_same_number_of_queries_for_10_and_100_rows(event, organizer, new_customer, venue_data):
    big = load_venue(
        venue_data
        | {
            "slug": "big",
            "hold_limit": 1000,
            "sections": [{"name": "S", "price_bdt": 100, "rows": ["R"], "seats_per_row": 400}],
            "promotions": [],
        },
        organizer,
    )
    buyer = new_customer()
    api = Api(organizer)
    base = f"/api/reports/events/{big.id}"
    paths = [f"{base}/daily?{RANGE}", f"{base}/sections?{RANGE}", f"{base}/bookings?size=100"]
    counts = []
    made = 0
    for target in (10, 100):
        while made < target:
            buyer.booking(big, [f"R-{2 * made + 1}", f"R-{2 * made + 2}"])
            made += 1
        for path in paths:
            with CaptureQueriesContext(connection) as queries:
                assert api.get(path).status_code == 200
            counts.append(len(queries))
    assert counts[:3] == counts[3:]


def test_another_venue_works_without_code_changes(organizer, new_customer, at):
    data = json.loads((FIXTURES / "venues/chattogram-acoustic-night.json").read_text(encoding="utf-8"))
    event = load_venue(data, organizer)
    customer = new_customer()
    too_many = customer.hold(event, [f"F1-{n}" for n in range(1, 6)])
    assert "at most 4 seats" in too_many.json()["error"]["message"]
    booking = customer.buy(event, ["BL2-9", "BL2-10", "BL2-11"])
    # 1,800.00 - 5% = 1,710.00; fee 3% = 51.30; VAT 88.07 (88.065); 1,849.37 -> 1,849
    assert (booking.discount, booking.service_fee, booking.vat, booking.payable) == (
        9000,
        5130,
        8807,
        184_900,
    )
