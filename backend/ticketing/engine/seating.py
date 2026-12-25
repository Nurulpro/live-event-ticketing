"""Seat selection rules. Pure: the caller passes the state of the rows it has locked."""

from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass


@dataclass(frozen=True)
class RowState:
    label: str
    seat_count: int
    taken: frozenset[int]


@dataclass(frozen=True)
class Violation:
    rule: str
    seats: tuple[str, ...]
    message: str


def seat_label(row: str, number: int) -> str:
    return f"{row}-{number}"


def lonely_seats(seat_count: int, taken: Collection[int]) -> set[int]:
    """Free seats with a taken seat or a wall on both sides."""

    def blocked(number: int) -> bool:
        return number < 1 or number > seat_count or number in taken

    return {n for n in range(1, seat_count + 1) if n not in taken and blocked(n - 1) and blocked(n + 1)}


def new_lonely_seats(row: RowState, selected: Collection[int]) -> list[int]:
    after = lonely_seats(row.seat_count, row.taken | set(selected))
    return sorted(after - lonely_seats(row.seat_count, row.taken))


def free_blocks(row: RowState) -> list[list[int]]:
    blocks: list[list[int]] = []
    for number in range(1, row.seat_count + 1):
        if number in row.taken:
            continue
        if blocks and blocks[-1][-1] == number - 1:
            blocks[-1].append(number)
        else:
            blocks.append([number])
    return blocks


def only_pairs_left(section_rows: Iterable[RowState]) -> bool:
    """True when no single seat of the section can be booked under the plain rule.

    A block of 1 is bookable (it is already lonely) and so is an end seat of a block of 3 or more.
    Only blocks of exactly 2 leave a single customer without any choice.
    """
    return all(len(block) == 2 for row in section_rows for block in free_blocks(row))


def check_selection(
    rows: Sequence[RowState],
    selected: Mapping[str, Collection[int]],
    max_seats: int,
    section_rows: Sequence[RowState] | None = None,
) -> list[Violation]:
    """All violations at once. `section_rows` switches on decision D2 for a one-seat selection."""
    violations = []
    count = sum(len(numbers) for numbers in selected.values())
    if count > max_seats:
        labels = tuple(seat_label(row.label, n) for row in rows for n in sorted(selected.get(row.label, ())))
        violations.append(
            Violation("MAX_SEATS", labels, f"A booking has at most {max_seats} seats. You selected {count}.")
        )

    lonely = tuple(
        seat_label(row.label, n) for row in rows for n in new_lonely_seats(row, selected.get(row.label, ()))
    )
    last_pairs = count == 1 and section_rows is not None and only_pairs_left(section_rows)
    if lonely and not last_pairs:
        names = lonely[0] if len(lonely) == 1 else f"{', '.join(lonely[:-1])} and {lonely[-1]}"
        violations.append(Violation("LONELY_SEAT", lonely, f"This selection leaves {names} alone."))
    return violations


def best_block(rows: Sequence[RowState], size: int, max_seats: int) -> tuple[str, list[int]] | None:
    """Neighbouring seats for `size` people: near the front, near the middle, and within the rules."""
    best: tuple[float, str, list[int]] | None = None
    for depth, row in enumerate(rows):
        for block in free_blocks(row):
            for start in range(len(block) - size + 1):
                numbers = block[start : start + size]
                centre = (numbers[0] + numbers[-1]) / 2
                score = depth * 1.5 + abs(centre - (row.seat_count + 1) / 2)
                if best is not None and score >= best[0]:
                    continue
                if not check_selection([row], {row.label: numbers}, max_seats, rows):
                    best = (score, row.label, numbers)
    return (best[1], best[2]) if best else None
