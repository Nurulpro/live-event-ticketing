import base64
import json
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from ticketing.models import Booking, Event
from ticketing.services.errors import DomainError

MAX_DAYS = 370
PAGE_SIZE, MAX_PAGE_SIZE = 25, 100


def _bad(message: str) -> DomainError:
    return DomainError(400, "INVALID_REQUEST", message)


class RangeParams:
    @staticmethod
    def read(params, event: Event) -> tuple[date, date]:
        """First and last business day, both included."""
        try:
            first, last = date.fromisoformat(params["from"]), date.fromisoformat(params["to"])
        except (KeyError, ValueError):
            raise _bad("Give from and to as YYYY-MM-DD.") from None
        if last < first or (last - first).days >= MAX_DAYS or not 2000 <= first.year <= last.year < 9000:
            raise _bad(f"The range must be 1 to {MAX_DAYS} days long.")
        return first, last


def day_bounds(event: Event, first: date, last: date) -> tuple[datetime, datetime]:
    """The range as instants. Comparing instants, not dates, lets the index work."""
    zone = ZoneInfo(event.timezone)
    return (
        datetime.combine(first, time.min, zone),
        datetime.combine(last + timedelta(days=1), time.min, zone),
    )


@dataclass(frozen=True)
class BookingListParams:
    start: datetime | None
    end: datetime | None
    email: str
    status: str
    section_id: int | None
    size: int
    after: tuple[datetime, int] | None

    @classmethod
    def read(cls, params, event: Event) -> "BookingListParams":
        start = end = None
        if params.get("from") or params.get("to"):
            start, end = day_bounds(event, *RangeParams.read(params, event))
        status = params.get("status", "")
        if status and status not in Booking.Status.values:
            raise _bad("Unknown status.")
        try:
            size = min(max(int(params.get("size") or PAGE_SIZE), 1), MAX_PAGE_SIZE)
            section_id = int(params["section"]) if params.get("section") else None
        except ValueError:
            raise _bad("size and section are numbers.") from None
        return cls(
            start,
            end,
            params.get("email", "").strip().lower()[:254],
            status,
            section_id,
            size,
            decode_cursor(params["cursor"]) if params.get("cursor") else None,
        )


def encode_cursor(held_at: datetime, booking_id: int) -> str:
    return base64.urlsafe_b64encode(json.dumps([held_at.isoformat(), booking_id]).encode()).decode()


def decode_cursor(cursor: str) -> tuple[datetime, int]:
    try:
        held_at, booking_id = json.loads(base64.urlsafe_b64decode(cursor))
        moment = datetime.fromisoformat(held_at)
        if moment.tzinfo is None or type(booking_id) is not int:
            raise ValueError
        return moment, booking_id
    except (ValueError, TypeError):
        raise _bad("The cursor is not valid.") from None
