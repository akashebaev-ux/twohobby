"""URL patterns for the legal app."""

from django.urls import path

from . import views

urlpatterns = [
    path("", views.legal_page, name="legal"),
    path("accept/", views.accept_terms, name="legal_accept"),
]
