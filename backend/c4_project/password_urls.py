"""Account URLs with allauth's password pages routed, for deployments GitHub OAuth cannot reach."""

from django.urls import include, path

from .urls import build_urlpatterns

urlpatterns = build_urlpatterns([path("accounts/", include("allauth.urls"))])
