"""Pricing. Pure: no database, no clock, integer poisha only."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from .money import POISHA_PER_BDT, percent_of, to_whole_bdt


@dataclass(frozen=True)
class PricedSeat:
    label: str
    section_id: int
    row_position: int
    number: int
    price: int


@dataclass(frozen=True)
class EarlyBird:
    code: str
    bps: int
    section_ids: frozenset[int]
    valid_until: datetime | None = None


@dataclass(frozen=True)
class BookingDiscount:
    """A group or coupon discount. `priority` breaks a tie: the lower one wins."""

    code: str
    bps: int
    priority: int
    coupon_code: str | None = None
    min_seats: int = 0
    min_subtotal: int = 0
    cap: int | None = None
    valid_until: datetime | None = None


@dataclass(frozen=True)
class Charges:
    service_fee_bps: int
    service_fee_min: int
    service_fee_max: int
    vat_bps: int


@dataclass(frozen=True)
class Promotions:
    """Every price rule of one event, loaded from its database rows."""

    early_birds: tuple[EarlyBird, ...]
    discounts: tuple[BookingDiscount, ...]
    charges: Charges


class CouponResult(StrEnum):
    NONE = "none"
    APPLIED = "applied"
    UNKNOWN = "unknown"
    EXPIRED = "expired"
    TOO_FEW_SEATS = "too_few_seats"
    SUBTOTAL_TOO_LOW = "subtotal_too_low"
    OTHER_DISCOUNT_BETTER = "other_discount_better"


@dataclass(frozen=True)
class SeatPrice:
    seat: PricedSeat
    early_bird: int
    discount_share: int
    net: int


@dataclass(frozen=True)
class PriceBreakdown:
    gross: int
    early_bird: int
    subtotal: int
    discount: int
    discount_code: str | None
    service_fee: int
    vat: int
    payable: int
    coupon_result: CouponResult
    seats: tuple[SeatPrice, ...]


def price_booking(
    seats: Sequence[PricedSeat], promotions: Promotions, coupon: str | None, at: datetime
) -> PriceBreakdown:
    if not seats:
        raise ValueError("A booking needs at least one seat.")
    ordered = sorted(seats, key=lambda seat: (seat.row_position, seat.number))
    entered = (coupon or "").strip().upper()

    early = [_early_bird(seat, promotions.early_birds, at) for seat in ordered]
    after_early = [seat.price - off for seat, off in zip(ordered, early, strict=True)]
    gross = sum(seat.price for seat in ordered)
    subtotal = sum(after_early)

    candidates = [
        (_discount_amount(rule, subtotal), -rule.priority, rule)
        for rule in promotions.discounts
        if _refusal(rule, entered, len(ordered), subtotal, at) is None
    ]
    discount, _, winner = max(candidates, key=lambda c: c[:2], default=(0, 0, None))

    shares = split_discount(after_early, discount)
    net_total = subtotal - discount
    charges = promotions.charges
    service_fee = min(
        max(percent_of(net_total, charges.service_fee_bps), charges.service_fee_min), charges.service_fee_max
    )
    vat = percent_of(net_total + service_fee, charges.vat_bps)

    return PriceBreakdown(
        gross=gross,
        early_bird=sum(early),
        subtotal=subtotal,
        discount=discount,
        discount_code=winner.code if winner else None,
        service_fee=service_fee,
        vat=vat,
        payable=to_whole_bdt(net_total + service_fee + vat) * POISHA_PER_BDT,
        coupon_result=_coupon_result(promotions.discounts, winner, entered, len(ordered), subtotal, at),
        seats=tuple(
            SeatPrice(seat, off, share, price - share)
            for seat, off, share, price in zip(ordered, early, shares, after_early, strict=True)
        ),
    )


def split_discount(prices: Sequence[int], discount: int) -> list[int]:
    """Largest remainder: round every share down, then hand out what is left, one poisha each."""
    total = sum(prices)
    if total == 0:
        return [0] * len(prices)
    shares = [discount * price // total for price in prices]
    left_over = discount - sum(shares)
    # sorted() is stable, so equal remainders keep the seat order: the earlier seat first.
    by_remainder = sorted(range(len(prices)), key=lambda i: -(discount * prices[i] % total))
    for index in by_remainder[:left_over]:
        shares[index] += 1
    return shares


def _early_bird(seat: PricedSeat, rules: tuple[EarlyBird, ...], at: datetime) -> int:
    return max(
        (
            percent_of(seat.price, rule.bps)
            for rule in rules
            if seat.section_id in rule.section_ids and _is_open(rule.valid_until, at)
        ),
        default=0,
    )


def _is_open(valid_until: datetime | None, at: datetime) -> bool:
    return valid_until is None or at < valid_until


def _discount_amount(rule: BookingDiscount, subtotal: int) -> int:
    amount = percent_of(subtotal, rule.bps)
    return amount if rule.cap is None else min(amount, rule.cap)


def _refusal(
    rule: BookingDiscount, entered: str, seat_count: int, subtotal: int, at: datetime
) -> CouponResult | None:
    """Why this rule does not apply, or None when it does."""
    if rule.coupon_code is not None and rule.coupon_code.upper() != entered:
        return CouponResult.UNKNOWN
    if not _is_open(rule.valid_until, at):
        return CouponResult.EXPIRED
    if seat_count < rule.min_seats:
        return CouponResult.TOO_FEW_SEATS
    if subtotal < rule.min_subtotal:
        return CouponResult.SUBTOTAL_TOO_LOW
    return None


def _coupon_result(
    rules: tuple[BookingDiscount, ...],
    winner: BookingDiscount | None,
    entered: str,
    seat_count: int,
    subtotal: int,
    at: datetime,
) -> CouponResult:
    if not entered:
        return CouponResult.NONE
    rule = next((r for r in rules if r.coupon_code is not None and r.coupon_code.upper() == entered), None)
    if rule is None:
        return CouponResult.UNKNOWN
    if rule is winner:
        return CouponResult.APPLIED
    return _refusal(rule, entered, seat_count, subtotal, at) or CouponResult.OTHER_DISCOUNT_BETTER
