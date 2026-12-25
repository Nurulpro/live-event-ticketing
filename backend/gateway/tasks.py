from celery import shared_task

from ticketing import clock

from .delivery import deliver
from .models import Delivery


@shared_task(name="gateway.deliver")
def deliver_task(delivery_id: int) -> None:
    deliver(delivery_id)


@shared_task(name="gateway.pump")
def pump() -> None:
    """Sends what is due: delayed webhooks, retries, and anything whose first task was lost."""
    for delivery_id in list(
        Delivery.objects.filter(due_at__lte=clock.now()).values_list("id", flat=True)[:50]
    ):
        deliver_task.delay(delivery_id)
