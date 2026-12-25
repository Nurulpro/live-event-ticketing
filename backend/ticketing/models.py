from django.conf import settings
from django.contrib.postgres.indexes import GinIndex
from django.db import models
from django.db.models import F, Q


class Event(models.Model):
    """One event with its own limits and charges, so that no rule is written in code."""

    organizer = models.ForeignKey(settings.AUTH_USER_MODEL, models.PROTECT, related_name="events")
    slug = models.SlugField(unique=True)
    name = models.CharField(max_length=200)
    venue_name = models.CharField(max_length=200)
    starts_at = models.DateTimeField()
    timezone = models.CharField(max_length=64, help_text="Zone of the business day and of displayed times")
    is_listed = models.BooleanField(
        default=True, help_text="Unlisted events are visible to their organizer only"
    )
    max_seats_per_booking = models.PositiveSmallIntegerField()
    hold_seconds = models.PositiveIntegerField()
    hold_limit = models.PositiveSmallIntegerField(help_text="Holds one account may create per window")
    hold_limit_window_seconds = models.PositiveIntegerField()
    service_fee_bps = models.PositiveIntegerField()
    service_fee_min = models.PositiveIntegerField()
    service_fee_max = models.PositiveIntegerField()
    vat_bps = models.PositiveIntegerField()
    seat_version = models.BigIntegerField(default=0, help_text="Grows by one with every seat change")

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(service_fee_min__lte=F("service_fee_max")), name="event_fee_range_valid"
            ),
        ]


class RefundTier(models.Model):
    event = models.ForeignKey(Event, models.CASCADE, related_name="refund_tiers")
    min_hours_before = models.PositiveIntegerField()
    bps = models.PositiveIntegerField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["event", "min_hours_before"], name="refund_tier_unique"),
            models.CheckConstraint(condition=Q(bps__lte=10_000), name="refund_tier_max_100_percent"),
        ]


class Section(models.Model):
    event = models.ForeignKey(Event, models.CASCADE, related_name="sections")
    name = models.CharField(max_length=60)
    price = models.PositiveBigIntegerField(help_text="Poisha")
    position = models.PositiveSmallIntegerField()

    class Meta:
        ordering = ["position"]
        constraints = [models.UniqueConstraint(fields=["event", "name"], name="section_name_unique")]


class Row(models.Model):
    """The lock target of every seat change: the lonely-seat rule needs the whole row to stand still."""

    event = models.ForeignKey(Event, models.CASCADE, related_name="rows")
    section = models.ForeignKey(Section, models.CASCADE, related_name="rows")
    label = models.CharField(max_length=10)
    position = models.PositiveIntegerField(help_text="Distance from the stage, over all sections")
    seat_count = models.PositiveIntegerField()

    class Meta:
        ordering = ["position"]
        constraints = [models.UniqueConstraint(fields=["event", "label"], name="row_label_unique")]


class Seat(models.Model):
    event = models.ForeignKey(Event, models.CASCADE, related_name="seats")
    row = models.ForeignKey(Row, models.CASCADE, related_name="seats")
    number = models.PositiveIntegerField()
    label = models.CharField(max_length=20)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["event", "label"], name="seat_label_unique"),
            models.UniqueConstraint(fields=["row", "number"], name="seat_number_unique"),
        ]


class Promotion(models.Model):
    class Kind(models.TextChoices):
        EARLY_BIRD = "early_bird"
        GROUP = "group"
        COUPON = "coupon"

    event = models.ForeignKey(Event, models.CASCADE, related_name="promotions")
    code = models.CharField(max_length=20)
    name = models.CharField(max_length=60)
    kind = models.CharField(max_length=10, choices=Kind)
    bps = models.PositiveIntegerField()
    priority = models.PositiveSmallIntegerField(help_text="On a tie the lower one wins")
    sections = models.ManyToManyField(Section, blank=True, help_text="Early bird only")
    coupon_code = models.CharField(max_length=40, null=True, blank=True)
    min_seats = models.PositiveSmallIntegerField(default=0)
    min_subtotal = models.PositiveBigIntegerField(default=0)
    cap = models.PositiveBigIntegerField(null=True, blank=True)
    valid_until = models.DateTimeField(null=True, blank=True, help_text="Exclusive")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["event", "code"], name="promotion_code_unique"),
            models.UniqueConstraint(fields=["event", "coupon_code"], name="promotion_coupon_unique"),
            models.CheckConstraint(condition=Q(bps__lte=10_000), name="promotion_max_100_percent"),
            models.CheckConstraint(
                condition=Q(kind="coupon", coupon_code__isnull=False)
                | (~Q(kind="coupon") & Q(coupon_code__isnull=True)),
                name="promotion_coupon_has_code",
            ),
        ]


class Booking(models.Model):
    """A hold and, once paid, the booking. Allowed status changes are enforced by a database trigger."""

    class Status(models.TextChoices):
        HELD = "held"
        EXPIRED = "expired"
        RELEASED = "released"
        PAID = "paid"
        CANCELLED = "cancelled"
        REFUND_DUE = "refund_due"

    reference = models.CharField(max_length=16, unique=True)
    event = models.ForeignKey(Event, models.PROTECT, related_name="bookings")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, models.PROTECT, related_name="bookings")
    customer_email = models.EmailField(
        help_text="Copied from the account, so the report search needs no join"
    )
    status = models.CharField(max_length=12, choices=Status, default=Status.HELD)
    idempotency_key = models.CharField(max_length=100)
    request_hash = models.CharField(max_length=64)
    held_at = models.DateTimeField()
    hold_expires_at = models.DateTimeField()
    paid_at = models.DateTimeField(null=True, blank=True)
    tickets_issued_at = models.DateTimeField(null=True, blank=True)
    coupon_entered = models.CharField(max_length=40, blank=True)
    coupon_result = models.CharField(max_length=30, default="none")
    discount_code = models.CharField(max_length=20, null=True, blank=True)
    gross = models.PositiveBigIntegerField()
    early_bird = models.PositiveBigIntegerField()
    subtotal = models.PositiveBigIntegerField()
    discount = models.PositiveBigIntegerField()
    service_fee = models.PositiveBigIntegerField()
    vat = models.PositiveBigIntegerField()
    payable = models.PositiveBigIntegerField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["user", "idempotency_key"], name="booking_idempotency_unique"),
            models.CheckConstraint(
                condition=Q(status__in=["paid", "cancelled"], paid_at__isnull=False)
                | Q(status__in=["held", "expired", "released", "refund_due"], paid_at__isnull=True),
                name="booking_paid_at_matches_status",
            ),
            models.CheckConstraint(
                condition=Q(subtotal=F("gross") - F("early_bird")) & Q(discount__lte=F("subtotal")),
                name="booking_amounts_add_up",
            ),
            models.CheckConstraint(
                condition=Q(hold_expires_at__gt=F("held_at")), name="booking_expiry_after_hold"
            ),
        ]
        indexes = [
            models.Index(fields=["user", "-held_at"], name="booking_user_held"),
            models.Index(fields=["hold_expires_at"], name="booking_open_holds", condition=Q(status="held")),
            models.Index(
                fields=["id"],
                name="booking_tickets_missing",
                condition=Q(status="paid", tickets_issued_at__isnull=True),
            ),
            # Reports. The first one answers revenue per day from the index alone.
            models.Index(
                fields=["event", "paid_at"],
                name="booking_event_paid",
                include=["payable"],
                condition=Q(paid_at__isnull=False),
            ),
            models.Index(fields=["event", "-held_at", "-id"], name="booking_event_list"),
            models.Index(fields=["event", "status", "-held_at", "-id"], name="booking_event_status_list"),
            GinIndex(fields=["customer_email"], name="booking_email_trgm", opclasses=["gin_trgm_ops"]),
        ]


class BookingSeat(models.Model):
    """The price of one seat in one booking. Kept for ever, also after a cancellation."""

    booking = models.ForeignKey(Booking, models.PROTECT, related_name="seats")
    seat = models.ForeignKey(Seat, models.PROTECT, related_name="booking_seats")
    event = models.ForeignKey(Event, models.PROTECT, related_name="+", db_index=False)
    section = models.ForeignKey(Section, models.PROTECT, related_name="+", db_index=False)
    position = models.PositiveSmallIntegerField(help_text="Order inside the booking: row, then number")
    price = models.PositiveBigIntegerField()
    early_bird = models.PositiveBigIntegerField()
    net_price = models.PositiveBigIntegerField()
    sold_at = models.DateTimeField(null=True, blank=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)
    refund = models.PositiveBigIntegerField(null=True, blank=True)

    class Meta:
        ordering = ["position"]
        constraints = [
            models.UniqueConstraint(fields=["booking", "seat"], name="booking_seat_unique"),
            models.UniqueConstraint(
                fields=["seat"],
                name="seat_sold_once",
                condition=Q(sold_at__isnull=False, cancelled_at__isnull=True),
            ),
            models.CheckConstraint(
                condition=Q(cancelled_at__isnull=True, refund__isnull=True)
                | Q(cancelled_at__isnull=False, refund__isnull=False, sold_at__isnull=False),
                name="booking_seat_cancel_valid",
            ),
        ]
        indexes = [
            models.Index(
                fields=["event", "sold_at"],
                name="booking_seat_event_sold",
                include=["section"],
                condition=Q(sold_at__isnull=False, cancelled_at__isnull=True),
            )
        ]


class SeatClaim(models.Model):
    """Who has the seat right now. The primary key is the seat, so a second claim cannot exist.

    `expires_at` is empty for a sold seat. An expired claim counts as free at once; the next hold
    replaces it, with or without the background worker.
    """

    seat = models.OneToOneField(Seat, models.PROTECT, primary_key=True, related_name="claim")
    booking = models.ForeignKey(Booking, models.PROTECT, related_name="claims")
    expires_at = models.DateTimeField(null=True, blank=True)


class Payment(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending"
        SUCCEEDED = "succeeded"
        FAILED = "failed"
        AMOUNT_MISMATCH = "amount_mismatch"
        REFUND_DUE = "refund_due"

    booking = models.ForeignKey(Booking, models.PROTECT, related_name="payments")
    ref = models.CharField(max_length=40, unique=True)
    amount_bdt = models.PositiveBigIntegerField()
    status = models.CharField(max_length=16, choices=Status, default=Status.PENDING)
    problem = models.CharField(max_length=300, blank=True, help_text="Shown to the organizer")
    created_at = models.DateTimeField()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["booking"], name="one_successful_payment", condition=Q(status="succeeded")
            ),
            models.UniqueConstraint(
                fields=["booking"], name="one_pending_payment", condition=Q(status="pending")
            ),
        ]


class Refund(models.Model):
    class Kind(models.TextChoices):
        CANCELLATION = "cancellation"
        LATE_PAYMENT = "late_payment"
        DUPLICATE_PAYMENT = "duplicate_payment"
        WRONG_AMOUNT = "wrong_amount"

    class Status(models.TextChoices):
        PAID = "paid"
        DUE = "due"

    event = models.ForeignKey(Event, models.PROTECT, related_name="+", db_index=False)
    booking = models.ForeignKey(Booking, models.PROTECT, related_name="refunds")
    payment = models.ForeignKey(Payment, models.PROTECT, null=True, related_name="refunds")
    kind = models.CharField(max_length=20, choices=Kind)
    status = models.CharField(max_length=4, choices=Status)
    amount = models.PositiveBigIntegerField(help_text="Poisha")
    created_at = models.DateTimeField()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["payment", "kind"], name="refund_once_per_payment", condition=Q(payment__isnull=False)
            )
        ]
        indexes = [models.Index(fields=["event", "created_at"], name="refund_event_created")]


class Ticket(models.Model):
    booking_seat = models.OneToOneField(BookingSeat, models.PROTECT, related_name="ticket")
    code = models.CharField(max_length=32, unique=True)
    created_at = models.DateTimeField()


class WebhookEvent(models.Model):
    """One gateway event. The unique event_id makes processing happen once."""

    event_id = models.CharField(max_length=100, unique=True)
    type = models.CharField(max_length=60)
    payment_ref = models.CharField(max_length=100, db_index=True)
    amount_bdt = models.BigIntegerField()
    received_at = models.DateTimeField()
    processed_at = models.DateTimeField(null=True, blank=True)
    outcome = models.CharField(max_length=40, blank=True)
    detail = models.CharField(max_length=300, blank=True)


class WebhookDelivery(models.Model):
    """Every correctly signed request, repeats included, with the exact bytes received."""

    event = models.ForeignKey(WebhookEvent, models.PROTECT, related_name="deliveries")
    raw_body = models.TextField()
    signed_timestamp = models.BigIntegerField()
    received_at = models.DateTimeField()
