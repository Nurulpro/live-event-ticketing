"""Work that may fail or wait without hurting the request: broadcasts and queueing.

The database is already committed when it starts. Whatever is lost here is found again: browsers notice a
missing seat version, and the periodic sweeps find tickets and webhooks that were never queued.
"""

import logging
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

from django.conf import settings
from django.db import transaction

logger = logging.getLogger(__name__)

MAX_WAITING = 1000
# One thread keeps the broadcasts of this process in order.
_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="after-commit")
_places = threading.BoundedSemaphore(MAX_WAITING)


def run_after_commit(name: str, job: Callable[[], object]) -> None:
    transaction.on_commit(lambda: _start(name, job))


def _start(name: str, job: Callable[[], object]) -> None:
    if not settings.AFTER_COMMIT_IN_BACKGROUND:
        _run(name, job)
    elif _places.acquire(blocking=False):
        _executor.submit(_run_and_leave, name, job)
    else:
        logger.error("Dropped after commit, too many jobs are waiting: %s", name)


def _run_and_leave(name: str, job: Callable[[], object]) -> None:
    try:
        _run(name, job)
    finally:
        _places.release()


def _run(name: str, job: Callable[[], object]) -> None:
    try:
        job()
    except Exception:
        logger.exception("Failed after commit: %s", name)
