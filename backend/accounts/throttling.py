import logging

from rest_framework.throttling import ScopedRateThrottle

logger = logging.getLogger(__name__)


class LoginThrottle(ScopedRateThrottle):
    """Without Redis there is no counter. Then signing in matters more than the limit."""

    def allow_request(self, request, view):
        try:
            return super().allow_request(request, view)
        except Exception:
            logger.exception("The login limit is off: its counter is not reachable")
            return True
