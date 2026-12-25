from django.db import models


class Charge(models.Model):
    """The gateway's own record. It knows nothing about bookings, as a real provider would not."""

    ref = models.CharField(max_length=40, unique=True)
    amount_bdt = models.PositiveBigIntegerField()
    return_url = models.CharField(max_length=300)
    choice = models.CharField(max_length=20, blank=True)


class Delivery(models.Model):
    """A webhook to send. It lives in the database, so a restart loses neither a delay nor a retry."""

    charge = models.ForeignKey(Charge, models.PROTECT, related_name="deliveries")
    event_id = models.CharField(max_length=60)
    type = models.CharField(max_length=40)
    due_at = models.DateTimeField(null=True, help_text="Empty when delivered or given up")
    attempts = models.PositiveSmallIntegerField(default=0)
    delivered_at = models.DateTimeField(null=True)
    last_result = models.CharField(max_length=200, blank=True)

    class Meta:
        indexes = [
            models.Index(fields=["due_at"], name="delivery_due", condition=models.Q(due_at__isnull=False))
        ]
