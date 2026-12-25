"""Pure rules: no database. TC-08 to TC-13, the seat rules, and the worked questions of ANSWERS.md."""

import random
from collections import deque
from datetime import UTC, datetime, timedelta

import pytest

from ticketing.engine.money import percent_of, to_whole_bdt
from ticketing.engine.pricing import (
    BookingDiscount,
    Charges,
    CouponResult,
    EarlyBird,
    PricedSeat,
    Promotions,
    price_booking,
    split_discount,
)
from ticketing.engine.refunds import RefundTier, refund_bps, seat_refund
from ticketing.engine.seating import RowState, best_block, check_selection, new_lonely_seats
from ticketing.engine.signing import is_valid, sign

from .conftest import EARLY, SECRET, dhaka

VIP, GOLD, SILVER = 1, 2, 3
ROWS = {"A": (VIP, 0), "C": (GOLD, 2), "D": (GOLD, 3), "G": (SILVER, 6), "H": (SILVER, 7)}
PRICES = {VIP: 350_000, GOLD: 225_000, SILVER: 127_500}
NEW_YEAR = dhaka("2027-01-01T00:00:00")
RULES = Promotions(
    (EarlyBird("P1", 1200, frozenset({GOLD, SILVER}), NEW_YEAR),),
    (
        BookingDiscount("P2", 800, priority=1, min_seats=4),
        BookingDiscount(
            "P3",
            1500,
            priority=2,
            coupon_code="STAGE15",
            min_subtotal=500_000,
            cap=60_000,
            valid_until=dhaka("2027-01-10T00:00:00"),
        ),
    ),
    Charges(250, 4_000, 15_000, 500),
)
TIERS = [RefundTier(72, 9000), RefundTier(24, 5000)]
STARTS = dhaka("2027-01-15T19:00:00")


def seats(*labels):
    result = []
    for label in labels:
        row, number = label.split("-")
        section, position = ROWS[row]
        result.append(PricedSeat(label, section, position, int(number), PRICES[section]))
    return result


X = seats("C-1", "C-2", "G-1", "G-2", "G-3")
Y = seats(*[f"A-{n}" for n in range(1, 7)])
Z = seats(*[f"H-{n}" for n in range(1, 5)])


def test_tc08_early_bird_and_coupon():
    price = price_booking(X, RULES, "STAGE15", EARLY)
    assert (price.early_bird, price.subtotal) == (99_900, 732_600)
    assert percent_of(price.subtotal, 800) == 58_608
    assert (price.discount, price.discount_code) == (60_000, "P3")
    assert (price.service_fee, price.vat, price.payable) == (15_000, 34_380, 722_000)
    assert price.coupon_result == CouponResult.APPLIED


def test_tc09_one_second_later_group_wins():
    price = price_booking(X, RULES, "STAGE15", NEW_YEAR)
    assert (price.early_bird, price.subtotal) == (0, 832_500)
    assert (price.discount, price.discount_code) == (66_600, "P2")
    assert (price.service_fee, price.vat, price.payable) == (15_000, 39_045, 819_900)
    assert price.coupon_result == CouponResult.OTHER_DISCOUNT_BETTER


def test_tc10_vip():
    price = price_booking(Y, RULES, "STAGE15", NEW_YEAR)
    assert (price.discount, price.vat, price.payable) == (168_000, 97_350, 2_044_400)


def test_tc11_subtotal_too_low_for_the_coupon():
    price = price_booking(Z, RULES, "STAGE15", EARLY)
    assert (price.subtotal, price.discount, price.discount_code) == (448_800, 35_904, "P2")
    assert (price.service_fee, price.vat, price.payable) == (10_322, 21_161, 444_400)
    assert price.coupon_result == CouponResult.SUBTOTAL_TOO_LOW


def test_tc12_net_prices_per_seat():
    price = price_booking(list(reversed(X)), RULES, "STAGE15", EARLY)
    assert {line.seat.label: line.net for line in price.seats} == {
        "C-1": 181_783,
        "C-2": 181_784,
        "G-1": 103_011,
        "G-2": 103_011,
        "G-3": 103_011,
    }
    assert sum(line.net for line in price.seats) == 672_600


@pytest.mark.parametrize(
    ("at", "expected"),
    [("2027-01-12T19:00:00", (163_605, 92_710)), ("2027-01-12T19:00:01", (90_892, 51_506))],
)
def test_tc13_refund_tiers(at, expected):
    bps = refund_bps(TIERS, STARTS, dhaka(at))
    assert (seat_refund(181_783, bps), seat_refund(103_011, bps)) == expected


def test_refund_tier_edges():
    def rate(**left):
        return refund_bps(TIERS, STARTS, STARTS - timedelta(**left))

    assert [rate(hours=72), rate(hours=71, minutes=59)] == [9000, 5000]
    assert [rate(hours=24), rate(hours=23, minutes=59), rate(hours=-1)] == [5000, 0, 0]


def test_equal_discounts_pick_the_lower_priority():
    rules = Promotions(
        (),
        (
            BookingDiscount("P3", 1000, priority=2, coupon_code="TEN"),
            BookingDiscount("P2", 1000, priority=1, min_seats=2),
        ),
        RULES.charges,
    )
    assert price_booking(Z, rules, "ten", EARLY).discount_code == "P2"


def test_fee_floor_and_unknown_coupon():
    price = price_booking(seats("G-1"), RULES, "NOPE", EARLY)
    assert price.service_fee == 4_000
    assert price.coupon_result == CouponResult.UNKNOWN


def test_rounding_is_half_up():
    assert [percent_of(1, 5000), percent_of(3, 5000), percent_of(1, 4999)] == [1, 2, 0]
    assert [to_whole_bdt(149), to_whole_bdt(150)] == [1, 2]


def test_split_always_adds_up():
    generator = random.Random(7)
    for _ in range(2000):
        prices = [generator.randint(1, 500_000) for _ in range(generator.randint(1, 6))]
        discount = generator.randint(0, sum(prices))
        shares = split_discount(prices, discount)
        assert sum(shares) == discount
        assert all(0 <= share <= price for share, price in zip(shares, prices, strict=True))


# Seat rules


def row(count, *taken, label="C"):
    return RowState(label, count, frozenset(taken))


def test_tc02_and_tc03_in_the_engine():
    assert new_lonely_seats(row(12, 1, 2, 3, 4), {6, 7}) == [5]
    assert new_lonely_seats(row(12, 1, 2, 3, 4), {5, 6}) == []
    assert new_lonely_seats(row(12), {2, 3, 5}) == [1, 4]


def test_tc04_already_lonely_seat():
    assert new_lonely_seats(row(12, 1, 3), {2}) == []
    assert new_lonely_seats(row(12, 1, 3), {4, 5}) == []


def test_all_violations_are_returned_together():
    found = check_selection([row(12)], {"C": {2, 3, 4, 5, 6, 7, 9}}, 6)
    assert [(v.rule, v.seats) for v in found][1] == ("LONELY_SEAT", ("C-1", "C-8"))
    assert found[0].rule == "MAX_SEATS"


def test_d2_single_seat_of_the_last_pair():
    last_pair = row(6, 1, 2, 3, 4)
    assert check_selection([last_pair], {"C": {5}}, 6, [last_pair]) == []
    # Another row of the section still has a proper single seat, so the rule stays.
    assert check_selection([last_pair], {"C": {5}}, 6, [last_pair, row(6, label="D")])[0].seats == ("C-6",)


def test_best_block_prefers_front_and_centre_and_obeys_the_rules():
    rows = [row(10, label="A"), row(10, label="B")]
    assert best_block(rows, 2, 6) == ("A", [5, 6])
    assert best_block([row(4)], 3, 6) is None
    assert best_block([row(4)], 2, 6) == ("C", [1, 2])


def fewest_sales_until_stuck(count: int) -> tuple[int, list[int]]:
    """Q6: shortest path over all legal single-seat sales, until no single seat is allowed."""
    start: frozenset[int] = frozenset()
    queue, seen = deque([(start, [])]), {start}
    while queue:
        sold, order = queue.popleft()
        state = RowState("C", count, sold)
        legal = [n for n in range(1, count + 1) if n not in sold and not new_lonely_seats(state, {n})]
        if not legal:
            return len(sold), order
        for number in legal:
            after = sold | {number}
            if after not in seen:
                seen.add(after)
                queue.append((after, [*order, number]))
    raise AssertionError("unreachable")


def test_q6_fewest_single_sales():
    fewest, order = fewest_sales_until_stuck(12)
    assert fewest == 4
    assert len(order) == 4


# Signature


def test_appendix_c_signature():
    body = b'{"event_id":"evt_1001","type":"payment.succeeded","payment_ref":"PAY-1001","amount":7220}'
    expected = "80b3d49b457bfe360e0575fcdb493bc3e406db312494266eddb9018c71d6d7d4"
    assert sign(SECRET, "1798700000", body) == expected
    assert not is_valid(SECRET, "1798700001", body, expected)


def test_price_does_not_depend_on_the_zone_of_the_clock():
    utc = datetime(2026, 12, 31, 18, 0, tzinfo=UTC)
    assert price_booking(X, RULES, "", utc) == price_booking(X, RULES, "", NEW_YEAR)
