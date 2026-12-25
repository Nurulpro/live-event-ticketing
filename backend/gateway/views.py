import logging
import secrets
from datetime import timedelta

from django.db import transaction
from django.http import HttpResponseBadRequest, HttpResponseRedirect
from django.shortcuts import get_object_or_404, render
from django.views.decorators.http import require_http_methods, require_POST

from ticketing import clock

from .models import Charge, Delivery
from .tasks import deliver_task

logger = logging.getLogger(__name__)

DELAY = timedelta(minutes=9)
# choice -> event type, copies, delay
CHOICES = {
    "succeed": ("payment.succeeded", 1, timedelta()),
    "fail": ("payment.failed", 1, timedelta()),
    "succeed_twice": ("payment.succeeded", 2, timedelta()),
    "succeed_late": ("payment.succeeded", 1, DELAY),
}


def _send_now(delivery_ids: list[int]) -> None:
    for delivery_id in delivery_ids:
        try:
            deliver_task.delay(delivery_id)
        except Exception:
            logger.exception("Queue is down; the pump will send webhook %s", delivery_id)


@require_http_methods(["GET", "POST"])
def pay_page(request, ref):
    if request.method == "POST":
        choice = request.POST.get("choice", "")
        if choice not in CHOICES:
            return HttpResponseBadRequest("Unknown choice")
        kind, copies, delay = CHOICES[choice]
        with transaction.atomic():
            charge = get_object_or_404(Charge.objects.select_for_update(), ref=ref)
            if not charge.choice:  # a charge is decided once
                charge.choice = choice
                charge.save(update_fields=["choice"])
                event_id = f"evt_{secrets.token_hex(8)}"
                due_at = clock.now() + delay
                ids = [
                    Delivery.objects.create(charge=charge, event_id=event_id, type=kind, due_at=due_at).id
                    for _ in range(copies)
                ]
                if not delay:
                    transaction.on_commit(lambda: _send_now(ids))
        if charge.choice == "succeed_late":
            return HttpResponseRedirect(request.path)
        return HttpResponseRedirect(charge.return_url)

    charge = get_object_or_404(Charge, ref=ref)
    waiting = charge.deliveries.filter(delivered_at__isnull=True, attempts=0).exists()
    return render(request, "gateway/pay.html", {"charge": charge, "waiting": waiting})


@require_POST
def skip_wait(request, ref):
    """Test hook: sends a delayed webhook now."""
    charge = get_object_or_404(Charge, ref=ref)
    pending = charge.deliveries.filter(delivered_at__isnull=True, attempts=0)
    ids = list(pending.values_list("id", flat=True))
    pending.update(due_at=clock.now())
    _send_now(ids)
    return HttpResponseRedirect(charge.return_url)
