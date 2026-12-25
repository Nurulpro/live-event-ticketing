from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta

from .money import percent_of


@dataclass(frozen=True)
class RefundTier:
    min_hours_before: int
    bps: int


def refund_bps(tiers: Iterable[RefundTier], starts_at: datetime, at: datetime) -> int:
    """The rate of the strictest tier that is still reached, or 0 when none is."""
    left = starts_at - at
    reached = [tier for tier in tiers if left >= timedelta(hours=tier.min_hours_before)]
    return max(reached, key=lambda tier: tier.min_hours_before).bps if reached else 0


def seat_refund(net_price: int, bps: int) -> int:
    return percent_of(net_price, bps)
