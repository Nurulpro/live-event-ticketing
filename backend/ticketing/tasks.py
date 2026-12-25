from celery import shared_task

from .services.holds import expire_due_holds
from .services.tickets import bookings_without_tickets, issue_tickets


@shared_task(name="ticketing.issue_tickets")
def issue_tickets_task(booking_id: int) -> None:
    issue_tickets(booking_id)


@shared_task(name="ticketing.issue_missing_tickets")
def issue_missing_tickets() -> None:
    for booking_id in bookings_without_tickets():
        issue_tickets(booking_id)


@shared_task(name="ticketing.expire_holds")
def expire_holds() -> None:
    expire_due_holds()
