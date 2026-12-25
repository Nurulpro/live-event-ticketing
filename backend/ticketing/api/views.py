from django.http import JsonResponse
from django.shortcuts import get_object_or_404
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from ticketing import clock, reports
from ticketing.models import Row, SeatClaim
from ticketing.services import cancellations, holds, payments
from ticketing.services.claims import active
from ticketing.services.errors import DomainError
from ticketing.services.realtime import HELD, SOLD, to_ms

from . import errors
from .access import IsCustomer, IsOrganizer, visible_events
from .report_params import BookingListParams, RangeParams
from .serializers import (
    CancelRequest,
    HoldRequest,
    QuoteRequest,
    booking_data,
    booking_queryset,
    discount_names,
    event_data,
    price_data,
)


def validated(serializer_class, data) -> dict:
    serializer = serializer_class(data=data)
    serializer.is_valid(raise_exception=True)
    return serializer.validated_data


class HealthView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request):
        return Response({"ok": True})


class EventListView(APIView):
    def get(self, request):
        return Response([event_data(e) for e in visible_events(request.user).order_by("starts_at", "id")])


class EventView(APIView):
    """The fixed part of the seat map: sections, rows, prices and limits."""

    def get(self, request, event_id):
        event = get_object_or_404(visible_events(request.user), id=event_id)
        rows: dict[int, list[dict]] = {}
        for row in Row.objects.filter(event=event):
            rows.setdefault(row.section_id, []).append({"label": row.label, "seats": row.seat_count})
        return Response(
            event_data(event)
            | {
                "max_seats": event.max_seats_per_booking,
                "hold_seconds": event.hold_seconds,
                "sections": [
                    {"id": s.id, "name": s.name, "price": s.price, "rows": rows.get(s.id, [])}
                    for s in event.sections.all()
                ],
            }
        )


class SeatSnapshotView(APIView):
    """The changing part: every seat that is not free, with the version it belongs to.

    The version is read before the claims. A change in between is then sent again by the socket,
    which is harmless; the other order could lose it.
    """

    def get(self, request, event_id):
        event = get_object_or_404(visible_events(request.user), id=event_id)
        claims = SeatClaim.objects.filter(active(clock.now()), seat__event=event)
        return Response(
            {
                "version": event.seat_version,
                "seats": [
                    {"id": label, "status": HELD if until else SOLD, "until": to_ms(until)}
                    for label, until in claims.values_list("seat__label", "expires_at")
                ],
            }
        )


class QuoteView(APIView):
    def post(self, request, event_id):
        event = get_object_or_404(visible_events(request.user), id=event_id)
        data = validated(QuoteRequest, request.data)
        price, violations, taken = holds.quote(event, data["seats"], data["coupon"])
        return Response(
            {
                "price": price_data(price)
                | {"discount_name": discount_names(event).get(price.discount_code)},
                "violations": [{"rule": v.rule, "seats": v.seats, "message": v.message} for v in violations],
                "taken": taken,
            }
        )


class SuggestView(APIView):
    def get(self, request, event_id):
        event = get_object_or_404(visible_events(request.user), id=event_id)
        try:
            size = int(request.GET.get("seats", ""))
            section = int(request.GET["section"]) if request.GET.get("section") else None
        except ValueError:
            raise DomainError(400, "INVALID_REQUEST", "seats and section are numbers.") from None
        return Response({"seats": holds.suggest(event, size, section)})


class HoldView(APIView):
    permission_classes = [IsCustomer]

    def post(self, request):
        key = request.headers.get("Idempotency-Key", "").strip()
        if not key or len(key) > 100:
            raise DomainError(400, "IDEMPOTENCY_KEY_MISSING", "Send an Idempotency-Key header (max 100).")
        data = validated(HoldRequest, request.data)
        event = get_object_or_404(visible_events(request.user), id=data["event_id"])
        booking, repeated = holds.create_hold(request.user, event, data["seats"], data["coupon"], key)
        response = Response(booking_data(booking_queryset().get(id=booking.id)), status=201)
        if repeated:
            response["Idempotent-Replay"] = "true"
        return response


class BookingBase(APIView):
    """Every query starts from the signed-in user, so a foreign booking cannot be found: 404."""

    permission_classes = [IsCustomer]

    def load(self, reference):
        return get_object_or_404(booking_queryset(), user=self.request.user, reference=reference)


class BookingListView(BookingBase):
    def get(self, request):
        bookings = booking_queryset().filter(user=request.user).order_by("-held_at", "-id")[:50]
        return Response([booking_data(b) for b in bookings])


class BookingView(BookingBase):
    def get(self, request, reference):
        return Response(booking_data(self.load(reference)))


class BookingPayView(BookingBase):
    def post(self, request, reference):
        return Response({"pay_url": payments.start_payment(request.user, reference)})


class BookingReleaseView(BookingBase):
    def post(self, request, reference):
        holds.release_hold(request.user, reference)
        return Response(booking_data(self.load(reference)))


class BookingCancelView(BookingBase):
    def post(self, request, reference):
        seats = validated(CancelRequest, request.data)["seats"]
        _, refund = cancellations.cancel_seats(request.user, reference, seats)
        return Response({"refund": refund, "booking": booking_data(self.load(reference))})


class ReportBase(APIView):
    permission_classes = [IsOrganizer]

    def event(self, event_id):
        return get_object_or_404(visible_events(self.request.user), id=event_id)


class ReportOverviewView(ReportBase):
    def get(self, request, event_id):
        return Response(reports.overview(self.event(event_id)))


class DailySalesView(ReportBase):
    def get(self, request, event_id):
        event = self.event(event_id)
        return Response(reports.daily_sales(event, *RangeParams.read(request.GET, event)))


class SectionSalesView(ReportBase):
    def get(self, request, event_id):
        event = self.event(event_id)
        return Response(reports.section_sales(event, *RangeParams.read(request.GET, event)))


class ReportBookingsView(ReportBase):
    def get(self, request, event_id):
        event = self.event(event_id)
        return Response(reports.booking_list(event, BookingListParams.read(request.GET, event)))


class PaymentIssuesView(ReportBase):
    def get(self, request, event_id):
        return Response(reports.payment_issues(self.event(event_id)))


@csrf_exempt
@require_POST
def payment_webhook(request):
    """Outside DRF on purpose: the signature covers the raw bytes, so nothing may parse them first."""
    try:
        outcome = payments.receive_webhook(
            request.body, request.headers.get("X-Timestamp", ""), request.headers.get("X-Signature", "")
        )
    except DomainError as error:
        return JsonResponse(errors.body(error.code, error.message), status=error.status)
    return JsonResponse({"outcome": outcome})
