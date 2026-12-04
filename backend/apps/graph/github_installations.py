"""
@c3:component
name: GitHub App Installation Discovery
container: Backend
description: Asks GitHub which App installations the just-logged-in user can reach and records them, so access survives a lost database and covers organisation installs. Runs on every GitHub login with the user-to-server token allauth holds in memory during the flow, and never persists that token. GitHub only lists installations the caller may access, so the listing is itself the authorisation proof and no ownership check is needed.
short_desc: Records the user's reachable GitHub App installations at login
uses:
  - GitHub: "Lists the App installations the logged-in user can access via GET /user/installations, authenticated with their user-to-server OAuth token"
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
