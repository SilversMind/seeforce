"""
@c3:component
name: GitHub Import
container: Backend
description: |
  - Imports, re-syncs and links a project to a GitHub repository
  - Picks the user's installation matching the repo owner, falling back to public access
  - Fetches .seeforce/workspace.json and the optional features.json from the same commit
  - Stores both as a ProjectMap
  - Caches reads pinned to a commit for a day, keyed by token
short_desc: Imports, re-syncs, and links project architecture from GitHub
uses:
  - GitHub: "fetches .seeforce/workspace.json through the Contents API"
    technology: HTTPS
  - GitHub App Token Manager: "Requests the installation token before each Contents API call"
  - Database/Database: "creates or updates the ProjectMap row for the imported, synced, or linked repo"
"""

import hashlib
import json
import re

import requests as http_requests
from django.core.cache import cache
from django.utils import timezone
from rest_framework import status
from rest_framework.decorators import api_view
from rest_framework.response import Response

from ..models import ProjectMap, sync_lexicon_entries
from ._permissions import _require_auth, _require_owner

_COMMIT_SHA = re.compile(r"^[0-9a-f]{40}$")
_WORKSPACE_TTL = 24 * 60 * 60


def _workspace_cache_key(token: str | None, repo: str, ref: str) -> str | None:
    """A cache key for an immutable ref read with this credential, or None when the ref can move."""
    # NOTE: keyed by the token, not just the repo, so a private repo one installation may read is never served to another.
    if not _COMMIT_SHA.match(ref):
        return None
    scope = hashlib.sha256((token or "public").encode()).hexdigest()[:16]
    return f"gh:ws:{scope}:{repo}@{ref}"


def _github_token(user, repo: str = ""):
    from ..github_app import GitHubAppTokenManager
    installations = user.github_app_installations
    # A user can have several installations (personal + org); pick the one owning
    # this repo, falling back to the newest for the single-installation case.
    installation = None
    if repo:
        installation = installations.filter(account_login__iexact=repo.split("/")[0]).first()
    installation = installation or installations.order_by("-created_at").first()
    if installation is None:
        return None
    try:
        return GitHubAppTokenManager().installation_token(installation.installation_id)
    except http_requests.RequestException:
        raise ValueError(
            "GitHub App installation token could not be minted — the installation "
            "may have been revoked. Reinstall the GitHub App."
        )


def _get_contents(url: str, token: str | None, accept: str = "application/vnd.github.v3.raw") -> "http_requests.Response":
    headers = {"Accept": accept}
    if token:
        headers["Authorization"] = f"token {token}"
    try:
        return http_requests.get(url, headers=headers, timeout=10)
    except http_requests.RequestException as exc:
        raise ValueError(f"Could not reach GitHub: {exc}")


def _fetch_workspace_json(token: str | None, repo: str, branch: str) -> dict:
    """Fetch .seeforce/workspace.json from a GitHub repo, raising ValueError with a user-facing message on any failure."""
    key = _workspace_cache_key(token, repo, branch)
    if key and (cached := cache.get(key)) is not None:
        return cached

    url = f"https://api.github.com/repos/{repo}/contents/.seeforce/workspace.json?ref={branch}"
    resp = _get_contents(url, token)

    # No installation covers this repo, or the installation doesn't include it —
    # it might still be a public repo, which GitHub serves without auth.
    # ponytail: unauthenticated fallback shares this server's IP rate limit
    # (60 req/h) across every user; swap in a low-privilege PAT if that bites.
    if token and resp.status_code in (401, 403, 404):
        resp = _get_contents(url, None)

    if resp.status_code == 404:
        raise ValueError(
            f"No .seeforce/workspace.json found in {repo}@{branch}, or {repo} is private "
            "and not accessible. Either run 'just scan' in that repo, or check that this "
            "repo is included in your GitHub App installation."
        )
    if resp.status_code == 401:
        raise ValueError("GitHub App installation token expired or invalid. Reinstall the GitHub App.")
    if resp.status_code == 403:
        # NOTE: an exhausted anonymous quota is also a 403, and blaming permissions sends people hunting in GitHub.
        if resp.headers.get("x-ratelimit-remaining") == "0":
            raise ValueError(
                "GitHub's rate limit for this server is exhausted. Log out and back in to "
                "reconnect your GitHub App installation, which raises the limit, then retry."
            )
        raise ValueError(
            f"Access denied to {repo}. Make sure this repo is included in your GitHub App installation."
        )
    if not resp.ok:
        raise ValueError(f"GitHub API error {resp.status_code}.")

    try:
        workspace = resp.json()
    except json.JSONDecodeError:
        raise ValueError(".seeforce/workspace.json is not valid JSON.")
    if key:
        cache.set(key, workspace, _WORKSPACE_TTL)
    return workspace


def _fetch_features_json(token: str | None, repo: str, branch: str) -> dict | None:
    """Fetch the optional feature catalogue from the same commit as the model; absent is None, broken raises."""
    url = f"https://api.github.com/repos/{repo}/contents/.seeforce/features.json?ref={branch}"
    resp = _get_contents(url, token)
    if token and resp.status_code in (401, 403, 404):
        resp = _get_contents(url, None)

    if resp.status_code == 404:
        return None
    if not resp.ok:
        raise ValueError(f"GitHub API error {resp.status_code} reading .seeforce/features.json.")
    try:
        return resp.json()
    except json.JSONDecodeError:
        raise ValueError(".seeforce/features.json is not valid JSON.")


@api_view(["POST"])
def import_from_github(request):
    if err := _require_auth(request):
        return err

    repo = (request.data.get("repo") or "").strip().strip("/")
    branch = (request.data.get("branch") or "main").strip()
    name = (request.data.get("name") or "").strip() or repo.split("/")[-1]

    if not repo or repo.count("/") != 1:
        return Response({"error": "repo must be 'owner/repo'"}, status=status.HTTP_400_BAD_REQUEST)

    try:
        token = _github_token(request.user, repo)
    except ValueError as exc:
        return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)

    try:
        workspace = _fetch_workspace_json(token, repo, branch)
        features = _fetch_features_json(token, repo, branch)
    except ValueError as exc:
        return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)

    project_id = f"github:{repo}"
    # GitHub owner/repo are case-insensitive, so reuse a row that only differs in case.
    existing = ProjectMap.objects.filter(project_id__iexact=project_id).first()
    if existing:
        project_id = existing.project_id
    pm, created = ProjectMap.objects.update_or_create(
        project_id=project_id,
        defaults={
            "name": name,
            "source_json": workspace,
            "features_json": features,
            "owner": request.user,
            "github_repo": repo,
            "github_branch": branch,
            "last_synced_at": timezone.now(),
        },
    )
    sync_lexicon_entries(pm, workspace)

    return Response(
        {"id": pm.id, "name": pm.name, "created": created},
        status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
    )


@api_view(["POST"])
def link_to_github(request, project_map_id):
    """Attach an existing (e.g. upload-created) ProjectMap to a GitHub repo
    in place, so it becomes sync-able going forward instead of requiring a
    second, separate project to be created via import_from_github."""
    if err := _require_auth(request):
        return err
    try:
        pm = ProjectMap.objects.get(id=project_map_id)
    except ProjectMap.DoesNotExist:
        return Response(status=status.HTTP_404_NOT_FOUND)
    if err := _require_owner(request, pm):
        return err

    if pm.github_repo:
        return Response(
            {"error": "This project is already linked to a GitHub repo."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    repo = (request.data.get("repo") or "").strip().strip("/")
    branch = (request.data.get("branch") or "main").strip()
    if not repo or repo.count("/") != 1:
        return Response({"error": "repo must be 'owner/repo'"}, status=status.HTTP_400_BAD_REQUEST)

    project_id = f"github:{repo}"
    if ProjectMap.objects.filter(project_id__iexact=project_id).exclude(id=pm.id).exists():
        return Response(
            {"error": f"{repo} is already imported as a separate project."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    try:
        token = _github_token(request.user, repo)
    except ValueError as exc:
        return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)

    try:
        workspace = _fetch_workspace_json(token, repo, branch)
        features = _fetch_features_json(token, repo, branch)
    except ValueError as exc:
        return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)

    pm.project_id = project_id
    pm.github_repo = repo
    pm.github_branch = branch
    pm.source_json = workspace
    pm.features_json = features
    pm.last_synced_at = timezone.now()
    pm.save(update_fields=["project_id", "github_repo", "github_branch", "source_json", "features_json", "last_synced_at", "updated_at"])
    sync_lexicon_entries(pm, workspace)

    return Response({"id": pm.id, "name": pm.name, "linked": True})


@api_view(["POST"])
def sync_from_github(request, project_map_id):
    if err := _require_auth(request):
        return err
    try:
        pm = ProjectMap.objects.get(id=project_map_id)
    except ProjectMap.DoesNotExist:
        return Response(status=status.HTTP_404_NOT_FOUND)
    if err := _require_owner(request, pm):
        return err

    if not pm.github_repo:
        return Response(
            {"error": "This project was not imported from GitHub."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    try:
        token = _github_token(request.user, pm.github_repo)
    except ValueError as exc:
        return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)

    try:
        workspace = _fetch_workspace_json(token, pm.github_repo, pm.github_branch)
        features = _fetch_features_json(token, pm.github_repo, pm.github_branch)
    except ValueError as exc:
        return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)

    pm.source_json = workspace
    pm.features_json = features
    pm.last_synced_at = timezone.now()
    pm.save(update_fields=["source_json", "features_json", "last_synced_at", "updated_at"])
    sync_lexicon_entries(pm, workspace)

    return Response({"id": pm.id, "name": pm.name, "synced": True, "last_synced_at": pm.last_synced_at})
