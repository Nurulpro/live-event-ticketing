"""The only clock of the application. No other module reads the time."""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime

from django.utils import timezone

_frozen: datetime | None = None


def now() -> datetime:
    return _frozen or timezone.now()


@contextmanager
def frozen(at: datetime) -> Iterator[None]:
    """For tests and seeds: every thread sees `at` until the block ends."""
    global _frozen
    if at.tzinfo is None:
        raise ValueError("The clock needs an aware datetime.")
    previous, _frozen = _frozen, at
    try:
        yield
    finally:
        _frozen = previous
