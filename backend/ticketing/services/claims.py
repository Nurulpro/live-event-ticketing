"""Locks and claims. Lock order everywhere: user, booking, payment, rows (by id), event."""

from collections.abc import Collection, Iterable
from datetime import datetime

from django.db.models import Q

from ticketing.engine.seating import RowState
from ticketing.models import Row, SeatClaim


def active(now: datetime) -> Q:
    return Q(expires_at__isnull=True) | Q(expires_at__gt=now)


def lock_rows(row_ids: Collection[int]) -> list[Row]:
    return list(Row.objects.select_for_update().filter(id__in=row_ids).order_by("id"))


def row_states(rows: Iterable[Row], now: datetime) -> dict[int, RowState]:
    rows = sorted(rows, key=lambda row: row.position)
    taken: dict[int, set[int]] = {row.id: set() for row in rows}
    claims = SeatClaim.objects.filter(active(now), seat__row__in=list(taken))
    for row_id, number in claims.values_list("seat__row_id", "seat__number"):
        taken[row_id].add(number)
    return {row.id: RowState(row.label, row.seat_count, frozenset(taken[row.id])) for row in rows}
