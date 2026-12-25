from django.urls import include, path

from ticketing.api import views

urlpatterns = [
    path("api/", include("accounts.urls")),
    path("api/", include("ticketing.api.urls")),
    # The brief names this path without a prefix, so it answers on both.
    path("holds", views.HoldView.as_view()),
    path("webhooks/payment", views.payment_webhook),
    path("gateway/", include("gateway.urls")),
]
