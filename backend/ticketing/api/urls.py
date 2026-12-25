from django.urls import path

from . import views

urlpatterns = [
    path("health", views.HealthView.as_view()),
    path("events", views.EventListView.as_view()),
    path("events/<int:event_id>", views.EventView.as_view()),
    path("events/<int:event_id>/seats", views.SeatSnapshotView.as_view()),
    path("events/<int:event_id>/quote", views.QuoteView.as_view()),
    path("events/<int:event_id>/suggest", views.SuggestView.as_view()),
    path("holds", views.HoldView.as_view()),
    path("bookings", views.BookingListView.as_view()),
    path("bookings/<str:reference>", views.BookingView.as_view()),
    path("bookings/<str:reference>/pay", views.BookingPayView.as_view()),
    path("bookings/<str:reference>/release", views.BookingReleaseView.as_view()),
    path("bookings/<str:reference>/cancel", views.BookingCancelView.as_view()),
    path("reports/events/<int:event_id>/overview", views.ReportOverviewView.as_view()),
    path("reports/events/<int:event_id>/daily", views.DailySalesView.as_view()),
    path("reports/events/<int:event_id>/sections", views.SectionSalesView.as_view()),
    path("reports/events/<int:event_id>/bookings", views.ReportBookingsView.as_view()),
    path("reports/events/<int:event_id>/issues", views.PaymentIssuesView.as_view()),
]
