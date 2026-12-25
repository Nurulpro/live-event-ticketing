"""Who may see what. REST and the WebSocket use the same function."""

from django.db.models import QuerySet
from rest_framework.permissions import IsAuthenticated

from ticketing.models import Event


def visible_events(user) -> QuerySet[Event]:
    """Customers see listed events, organizers only their own. A hidden event answers 404."""
    if not user.is_authenticated or not user.is_active:
        return Event.objects.none()
    if user.is_organizer:
        return Event.objects.filter(organizer=user)
    return Event.objects.filter(is_listed=True)


class IsCustomer(IsAuthenticated):
    message = "Only a customer account can do this."

    def has_permission(self, request, view):
        return super().has_permission(request, view) and not request.user.is_organizer


class IsOrganizer(IsAuthenticated):
    message = "Only an organizer account can see reports."

    def has_permission(self, request, view):
        return super().has_permission(request, view) and request.user.is_organizer
