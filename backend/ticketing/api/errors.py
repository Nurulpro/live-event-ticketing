import logging

from django.core.exceptions import ObjectDoesNotExist
from django.http import Http404
from rest_framework import exceptions
from rest_framework.response import Response
from rest_framework.views import exception_handler as drf_handler

from ticketing.services.errors import DomainError

logger = logging.getLogger(__name__)
ApiError = DomainError

CODES = {401: "NOT_SIGNED_IN", 403: "FORBIDDEN", 404: "NOT_FOUND", 429: "TOO_MANY_REQUESTS"}


def body(code: str, message: str, **extra) -> dict:
    return {"error": {"code": code, "message": message, **extra}}


def exception_handler(error, context):
    """One error shape for the whole API: {"error": {"code", "message", ...}}."""
    if isinstance(error, DomainError):
        response = Response(body(error.code, error.message, **error.extra), status=error.status)
        if "retry_after" in error.extra:
            response["Retry-After"] = str(error.extra["retry_after"])
        return response
    if isinstance(error, Http404 | ObjectDoesNotExist):
        error = exceptions.NotFound()
    response = drf_handler(error, context)
    if response is None:
        return None
    if isinstance(error, exceptions.ValidationError):
        response.data = body("INVALID_REQUEST", "Some values are missing or not valid.", fields=response.data)
    else:
        response.data = body(CODES.get(response.status_code, "ERROR"), str(response.data["detail"]))
    return response
