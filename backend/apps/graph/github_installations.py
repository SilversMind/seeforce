"""
@c3:component
name: GitHub App Installation Discovery
container: Backend
description: |
  - Records every App installation the just-logged-in user can reach, so access survives a lost database
  - Runs on each GitHub login with the user-to-server token allauth holds in memory, persisting no token
  - Needs no ownership check: GitHub lists only installations the caller may access, which is the proof
  - Covers organisation installs, which the setup redirect's ownership check rejects
short_desc: Records the user's reachable GitHub App installations at login
uses:
  - GitHub: "Lists the installations the user can access via GET /user/installations"
    technology: HTTPS
  - Database/Database: "upserts one GitHubAppInstallation row per installation the user can access"
"""

import logging

import requests as http_requests

logger = logging.getLogger(__name__)

GITHUB_USER_INSTALLATIONS_URL = "https://api.github.com/user/installations"


def sync_installations_for_user(user, user_token: str) -> int:
    """Records every installation this user can reach; returns how many were recorded."""
    from .models import GitHubAppInstallation

    if not user_token:
        return 0

    try:
        resp = http_requests.get(
            GITHUB_USER_INSTALLATIONS_URL,
            headers={
                "Authorization": f"Bearer {user_token}",
                "Accept": "application/vnd.github+json",
            },
            timeout=10,
        )
    except http_requests.RequestException as exc:
        logger.warning("Could not list GitHub App installations for %s: %s", user, exc)
        return 0

    if not resp.ok:
        logger.warning(
            "GitHub refused the installation listing for %s: %s", user, resp.status_code
        )
        return 0

    recorded = 0
    for installation in resp.json().get("installations") or []:
        installation_id = installation.get("id")
        if installation_id is None:
            continue
        GitHubAppInstallation.objects.update_or_create(
            user=user,
            installation_id=str(installation_id),
            defaults={
                "account_login": (installation.get("account") or {}).get("login") or "",
            },
        )
        recorded += 1
    return recorded
