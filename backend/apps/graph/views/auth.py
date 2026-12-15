"""
@c3:component
name: Auth API
container: Backend
description: |
  - Serves the auth endpoints:
    - /api/auth/me/ session check
    - /api/auth/logout/
  - Reports whether the user has a GitHub App installation
  - Tells the login page whether GitHub sign-in is configured at all
  - Returns the GitHub App install/configure URL
short_desc: Checks the session, logs out and reports GitHub App status
uses:
  - GitHub:
    - "logs users in with OAuth 2.0"
    - "resolves their GitHub identity"
    short_desc: "logs users in with OAuth"
    technology: HTTPS
  - Database/Database: "reads the user's GitHub SocialAccount and GitHubAppInstallation rows"
"""

import os

from django.conf import settings
from django.contrib.auth import logout as django_logout
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response


def _github_configured():
    """False on an on-prem instance started without GitHub credentials, which hides the button."""
    return bool(settings.SOCIALACCOUNT_PROVIDERS["github"]["APP"]["client_id"])


@api_view(["GET"])
# Open so a signed-out login page can read github_configured; the body still gates the rest.
@permission_classes([AllowAny])
def auth_me(request):
    if not request.user.is_authenticated:
        # The login page reads this while signed out, so the flag ships with the 401 too.
        return Response({"github_configured": _github_configured()}, status=status.HTTP_401_UNAUTHORIZED)
    social = request.user.socialaccount_set.filter(provider="github").first()
    avatar_url = social.extra_data.get("avatar_url", "") if social else ""
    # GitHub redirects installations/new straight to the "configure" screen when
    # the app is already installed for the current account — one URL for both.
    app_slug = os.environ.get("GITHUB_APP_SLUG", "")
    install_url = f"https://github.com/apps/{app_slug}/installations/new" if app_slug else None
    return Response({
        "id": request.user.id,
        "username": request.user.username,
        "avatar_url": avatar_url,
        # Repo access comes from a GitHub App installation, not the login token.
        "github_app_installed": request.user.github_app_installations.exists(),
        "github_app_install_url": install_url,
        "github_configured": _github_configured(),
    })


@api_view(["POST"])
def auth_logout(request):
    if not request.user.is_authenticated:
        return Response(status=status.HTTP_401_UNAUTHORIZED)
    django_logout(request)
    return Response({"ok": True})
