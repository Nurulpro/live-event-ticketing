from collections import deque

from .seating import RowState, new_lonely_seats


def fewest_sales_until_stuck(seat_count: int) -> tuple[int, list[int]]:
    """Question Q6: a breadth-first search over every legal order of single-seat sales in an empty row.

    Returns the smallest number of sales after which the plain rule allows no single seat, and one order.
    """
    start: frozenset[int] = frozenset()
    queue: deque[tuple[frozenset[int], list[int]]] = deque([(start, [])])
    seen = {start}
    while queue:
        sold, order = queue.popleft()
        row = RowState("", seat_count, sold)
        legal = [n for n in range(1, seat_count + 1) if n not in sold and not new_lonely_seats(row, {n})]
        if not legal:
            return len(sold), order
        for number in legal:
            after = sold | {number}
            if after not in seen:
                seen.add(after)
                queue.append((after, [*order, number]))
    raise AssertionError("A row always runs out of legal seats.")
