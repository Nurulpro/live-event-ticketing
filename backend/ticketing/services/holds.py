import hashlib
import json
import secrets
from collections.abc import Sequence
from datetime import datetime, timedelta

from django.db import IntegrityError, transaction

from accounts.models import User
from ticketing import clock
from ticketing.engine.pricing import PriceBreakdown, price_booking
from ticketing.engine.seating import RowState, Violation, best_block, check_selection
from ticketing.models import Booking, BookingSeat, Event, Row, Seat, SeatClaim

from . import realtime
from .claims import active, lock_rows, row_states
from .errors import DomainError, RuleViolations, SeatsTaken
from .rules import load_promotions, priced

REFERENCE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def new_reference() -> str:
    return "".join(secrets.choice(REFERENCE_ALPHABET) for _ in range(10))


def create_hold(
    user: User, event: Event, labels: Sequence[str], coupon: str, idempotency_key: str
) -> tuple[Booking, bool]:
    """Holds every seat or none. Returns the booking and whether it is a repeat of an earlier request."""
    labels = list(dict.fromkeys(labels))
    coupon = coupon.strip().upper()
    request_hash = hashlib.sha256(json.dumps([event.id, sorted(labels), coupon]).encode()).hexdigest()

    try:
        with transaction.atomic():
            # One hold at a time per account: this makes the idempotency check and the rate limit exact.
            User.objects.select_for_update(no_key=True).get(pk=user.pk)
            earlier = Booking.objects.filter(user=user, idempotency_key=idempotency_key).first()
            if earlier:
                if earlier.request_hash != request_hash:
                    raise DomainError(
                        422,
                        "IDEMPOTENCY_KEY_REUSED",
                        "This Idempotency-Key was used for a different request.",
                    )
                return earlier, True

            seats = _find_seats(event, labels)
            rows = lock_rows({seat.row_id for seat in seats})
            # Read the clock only after the wait for the locks is over.
            now = clock.now()
            _check_open(event, now)
            _check_rate(user, event, now)
            _check_seats(event, seats, rows, now)
            breakdown = price_booking([priced(s) for s in seats], load_promotions(event), coupon, now)
            return _store(user, event, seats, breakdown, coupon, idempotency_key, request_hash, now), False
    except IntegrityError as error:
        # The unique claim is the last guard. The row locks should make this unreachable.
        if "seatclaim" in str(error):
            raise SeatsTaken(labels) from error
        raise


def quote(
    event: Event, labels: Sequence[str], coupon: str
) -> tuple[PriceBreakdown, list[Violation], list[str]]:
    """Price and rule check without a hold. A preview: only create_hold decides."""
    seats = _find_seats(event, list(dict.fromkeys(labels)))
    now = clock.now()
    rows = list(Row.objects.filter(id__in={seat.row_id for seat in seats}))
    taken = _taken_labels(seats, now)
    violations = [] if taken else _violations(event, seats, rows, now)
    breakdown = price_booking([priced(s) for s in seats], load_promotions(event), coupon, now)
    return breakdown, violations, taken


def suggest(event: Event, size: int, section_id: int | None) -> list[str] | None:
    """The best neighbouring seats of the section, or of the first section that has a place."""
    if not 1 <= size <= event.max_seats_per_booking:
        raise DomainError(422, "BAD_SIZE", f"Choose between 1 and {event.max_seats_per_booking} seats.")
    rows = Row.objects.filter(event=event)
    if section_id is not None:
        rows = rows.filter(section_id=section_id)
    rows = list(rows)
    states = row_states(rows, clock.now())
    by_section: dict[int, list[RowState]] = {}
    for row in rows:
        by_section.setdefault(row.section_id, []).append(states[row.id])
    for section_rows in by_section.values():
        found = best_block(section_rows, size, event.max_seats_per_booking)
        if found:
            return [f"{found[0]}-{number}" for number in found[1]]
    return None


def release_hold(user: User, reference: str) -> Booking:
    with transaction.atomic():
        booking = Booking.objects.select_for_update().get(user=user, reference=reference)
        if booking.status == Booking.Status.HELD:
            _close(booking, Booking.Status.RELEASED)
        elif booking.status not in (Booking.Status.RELEASED, Booking.Status.EXPIRED):
            raise DomainError(409, "NOT_A_HOLD", "This booking is not an open hold any more.")
        return booking


def expire_due_holds(limit: int = 500) -> int:
    """Housekeeping only: an expired claim is already free without this job."""
    done = 0
    due = Booking.objects.filter(status=Booking.Status.HELD, hold_expires_at__lte=clock.now())
    for booking_id in list(due.order_by("hold_expires_at").values_list("id", flat=True)[:limit]):
        with transaction.atomic():
            booking = (
                Booking.objects.select_for_update(skip_locked=True)
                .filter(id=booking_id, status=Booking.Status.HELD)
                .first()
            )
            if booking:
                _close(booking, Booking.Status.EXPIRED)
                done += 1
    return done


def _close(booking: Booking, status: str) -> None:
    booking.status = status
    booking.save(update_fields=["status"])
    lock_rows(set(booking.seats.values_list("seat__row_id", flat=True)))
    claims = SeatClaim.objects.filter(booking=booking)
    # A claim that somebody else took over in the meantime is not in this list.
    labels = list(claims.values_list("seat__label", flat=True))
    claims.delete()
    if labels:
        realtime.seats_changed(booking.event_id, labels, realtime.FREE)


def _find_seats(event: Event, labels: list[str]) -> list[Seat]:
    if not labels:
        raise RuleViolations([Violation("NO_SEATS", (), "Select at least one seat.")])
    seats = list(
        Seat.objects.filter(event=event, label__in=labels)
        .select_related("row__section")
        .order_by("row__position", "number")
    )
    unknown = tuple(sorted(set(labels) - {seat.label for seat in seats}))
    if unknown:
        raise RuleViolations(
            [Violation("UNKNOWN_SEAT", unknown, f"This event has no seat {', '.join(unknown)}.")]
        )
    return seats


def _check_open(event: Event, now: datetime) -> None:
    if now >= event.starts_at:
        raise DomainError(409, "EVENT_STARTED", "This event has started, so its seats are no longer on sale.")


def _check_rate(user: User, event: Event, now: datetime) -> None:
    window = timedelta(seconds=event.hold_limit_window_seconds)
    recent = Booking.objects.filter(user=user, event=event, held_at__gt=now - window, held_at__lte=now)
    times = list(recent.order_by("-held_at").values_list("held_at", flat=True)[: event.hold_limit])
    if len(times) >= event.hold_limit:
        wait = max(1, int((times[-1] + window - now).total_seconds()) + 1)
        raise DomainError(
            429, "TOO_MANY_HOLDS", f"You created many holds. Try again in {wait} seconds.", retry_after=wait
        )


def _taken_labels(seats: Sequence[Seat], now: datetime) -> list[str]:
    taken = set(SeatClaim.objects.filter(active(now), seat__in=seats).values_list("seat_id", flat=True))
    return [seat.label for seat in seats if seat.pk in taken]


def _check_seats(event: Event, seats: Sequence[Seat], rows: Sequence[Row], now: datetime) -> None:
    taken = _taken_labels(seats, now)
    if taken:
        raise SeatsTaken(taken)
    violations = _violations(event, seats, rows, now)
    if violations:
        raise RuleViolations(violations)


def _violations(event: Event, seats: Sequence[Seat], rows: Sequence[Row], now: datetime) -> list[Violation]:
    states = row_states(rows, now)
    selected: dict[str, set[int]] = {}
    for seat in seats:
        selected.setdefault(seat.row.label, set()).add(seat.number)

    section_rows = None
    if len(seats) == 1:  # Decision D2 looks at the whole section, but only for a single seat.
        section = Row.objects.filter(section_id=seats[0].row.section_id)
        section_rows = list(row_states(section, now).values())
    return check_selection(list(states.values()), selected, event.max_seats_per_booking, section_rows)


def _store(
    user: User,
    event: Event,
    seats: Sequence[Seat],
    price: PriceBreakdown,
    coupon: str,
    idempotency_key: str,
    request_hash: str,
    now: datetime,
) -> Booking:
    expires_at = now + timedelta(seconds=event.hold_seconds)
    booking = Booking.objects.create(
        reference=new_reference(),
        event=event,
        user=user,
        customer_email=user.email,
        idempotency_key=idempotency_key,
        request_hash=request_hash,
        held_at=now,
        hold_expires_at=expires_at,
        coupon_entered=coupon,
        coupon_result=price.coupon_result,
        discount_code=price.discount_code,
        gross=price.gross,
        early_bird=price.early_bird,
        subtotal=price.subtotal,
        discount=price.discount,
        service_fee=price.service_fee,
        vat=price.vat,
        payable=price.payable,
    )
    by_label = {seat.label: seat for seat in seats}
    BookingSeat.objects.bulk_create(
        BookingSeat(
            booking=booking,
            seat=by_label[line.seat.label],
            event=event,
            section_id=line.seat.section_id,
            position=index,
            price=line.seat.price,
            early_bird=line.early_bird,
            net_price=line.net,
        )
        for index, line in enumerate(price.seats)
    )
    # Whatever claim is still on these seats has expired: _check_seats ran under the same row locks.
    SeatClaim.objects.filter(seat__in=seats).delete()
    SeatClaim.objects.bulk_create(SeatClaim(seat=s, booking=booking, expires_at=expires_at) for s in seats)
    realtime.seats_changed(event.id, by_label, realtime.HELD, expires_at)
    return booking
