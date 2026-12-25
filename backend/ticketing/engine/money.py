"""Integer money. Amounts are poisha, percentages are basis points (1% = 100 bps)."""

POISHA_PER_BDT = 100
FULL_BPS = 10_000


def percent_of(amount: int, bps: int) -> int:
    """A percentage of a non-negative amount, rounded half-up to one poisha."""
    return (amount * bps + FULL_BPS // 2) // FULL_BPS


def to_whole_bdt(poisha: int) -> int:
    """Whole BDT, rounded half-up."""
    return (poisha + POISHA_PER_BDT // 2) // POISHA_PER_BDT


def format_bdt(poisha: int) -> str:
    return f"{poisha // POISHA_PER_BDT:,}.{poisha % POISHA_PER_BDT:02d}"
