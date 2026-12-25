"""Loads the rules of an event from the database into the engine's value objects."""

from ticketing.engine.pricing import BookingDiscount, Charges, EarlyBird, PricedSeat, Promotions
from ticketing.engine.refunds import RefundTier
from ticketing.models import Event, Promotion, Seat


def load_promotions(event: Event) -> Promotions:
    early, discounts = [], []
    for promo in event.promotions.prefetch_related("sections"):
        if promo.kind == Promotion.Kind.EARLY_BIRD:
            sections = frozenset(section.id for section in promo.sections.all())
            early.append(EarlyBird(promo.code, promo.bps, sections, promo.valid_until))
        else:
            discounts.append(
                BookingDiscount(
                    code=promo.code,
                    bps=promo.bps,
                    priority=promo.priority,
                    coupon_code=promo.coupon_code,
                    min_seats=promo.min_seats,
                    min_subtotal=promo.min_subtotal,
                    cap=promo.cap,
                    valid_until=promo.valid_until,
                )
            )
    charges = Charges(event.service_fee_bps, event.service_fee_min, event.service_fee_max, event.vat_bps)
    return Promotions(tuple(early), tuple(discounts), charges)


def load_refund_tiers(event: Event) -> list[RefundTier]:
    return [RefundTier(tier.min_hours_before, tier.bps) for tier in event.refund_tiers.all()]


def priced(seat: Seat) -> PricedSeat:
    """Expects a seat loaded with its row and section."""
    row = seat.row
    return PricedSeat(seat.label, row.section_id, row.position, seat.number, row.section.price)
