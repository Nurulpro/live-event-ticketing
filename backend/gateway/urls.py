from django.urls import path

from . import views

urlpatterns = [
    path("pay/<str:ref>", views.pay_page),
    path("pay/<str:ref>/skip-wait", views.skip_wait),
]
