"""
@c3:component
name: GitHub Import
container: Backend
description: |
  - Imports, re-syncs and links a project to a GitHub repository
  - Picks the user's installation matching the repo owner, falling back to public access
  - Reads every .seeforce bundle member from the same commit through the Contents API
  - Caches reads pinned to a commit for a day, keyed by token
  - Hands the decoded bundle to Bundle Ingest, which owns the ProjectMap write
  - Asks for the size of every element at that commit, and adds it to the bundle
short_desc: Imports, re-syncs, and links project architecture from GitHub
uses:
  - GitHub: "fetches each .seeforce bundle member through the Contents API"
    technology: HTTPS
  - GitHub App Token Manager: "requests the installation token before each Contents API call"
  - Bundle Ingest: "hands it the decoded bundle to create or update the ProjectMap row"
  - Repository Weigher: "asks it how big each element is at that commit"
"""

import hashlib
import json
import re

import requests as http_requests
from django.core.cache import cache
from rest_framework import status
from rest_framework.decorators import api_view
from rest_framework.response import Response

from ..bundle import (
    LOC,
    WORKSPACE,
    BundleFile,
    decode_member,
    fetch_bundle,
    ingest_bundle,
)
from ..models import ProjectMap
from ..weights import repository_weights
from ._permissions import _require_auth, _require_owner

_COMMIT_SHA = re.compile(r"^[0-9a-f]{40}$")
_BUNDLE_TTL = 24 * 60 * 60


def _member_cache_key(token: str | None, repo: str, ref: str, name: str) -> str | None:
    """A cache key for one bundle member at an immutable ref read with this credential, or None when the ref can move."""
    # NOTE: keyed by the token, not just the repo, so a private repo one installation may read is never served to another.
    if not _COMMIT_SHA.match(ref):
        return None
    scope = hashlib.sha256((token or "public").encode()).hexdigest()[:16]
    return f"gh:bundle:{scope}:{repo}@{ref}:{name}"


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


def _read_member(token: str | None, repo: str, ref: str, member: BundleFile) -> dict | None:
    """Read one bundle member from a repo at one ref; None when an optional member is absent."""
    key = _member_cache_key(token, repo, ref, member.name)
    if key and (cached := cache.get(key)) is not None:
        return cached

    url = f"https://api.github.com/repos/{repo}/contents/.seeforce/{member.name}?ref={ref}"
    resp = _get_contents(url, token)

    # No installation covers this repo, or the installation doesn't include it —
    # it might still be a public repo, which GitHub serves without auth.
    # ponytail: unauthenticated fallback shares this server's IP rate limit
    # (60 req/h) across every user; swap in a low-privilege PAT if that bites.
    if token and resp.status_code in (401, 403, 404):
        resp = _get_contents(url, None)

    if resp.status_code == 404:
        if not member.required:
            return None
        raise ValueError(
            f"No .seeforce/{member.name} found in {repo}@{ref}, or {repo} is private "
            "and not accessible. Either run 'just scan' in that repo, or check that this "
            "repo is included in your GitHub App installation."
        )
    if resp.status_code == 401:
        raise ValueError("GitHub App installation token expired or invalid. Reinstall the GitHub App.")
    if resp.status_code == 403:
        # NOTE: an exhausted anonymous quota is also a 403, and blaming permissions sends people hunting in GitHub.
        if token is None:
            raise ValueError(
                "No GitHub App installation is linked to your SeeForce account, so this request "
                "went out unauthenticated. Connect the GitHub App and try again."
            )
        if resp.headers.get("x-ratelimit-remaining") == "0":
            raise ValueError(
                "GitHub's rate limit for this server is exhausted. Log out and back in to "
                "reconnect your GitHub App installation, which raises the limit, then retry."
            )
        raise ValueError(
            f"Access denied to {repo}. Make sure this repo is included in your GitHub App installation."
        )
    if not resp.ok:
        raise ValueError(f"GitHub API error {resp.status_code} reading .seeforce/{member.name}.")

    try:
        value = resp.json()
    except json.JSONDecodeError:
        raise ValueError(f".seeforce/{member.name} is not valid JSON.")
    if key:
        cache.set(key, value, _BUNDLE_TTL)
    return value


def _fetch_bundle(token: str | None, repo: str, ref: str) -> dict[str, dict]:
    """Read the whole .seeforce bundle from a repo at one ref, weighing the tree in place of the member git never carries."""
    # NOTE: loc.json is gitignored by design (docs/adr/0004), so a linked project is weighed from the repository instead.
    files = fetch_bundle(lambda member: None if member.name == LOC.name else _read_member(token, repo, ref, member))
    if weights := repository_weights(_get_contents, token, repo, ref, files[WORKSPACE.name]):
        files[LOC.name] = weights
    return files


def _fetch_workspace_json(token: str | None, repo: str, ref: str) -> dict:
    """Just the model, for the delta view, which diffs two workspaces and needs no other member."""
    return decode_member(WORKSPACE.name, _read_member(token, repo, ref, WORKSPACE))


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
        files = _fetch_bundle(token, repo, branch)
    except ValueError as exc:
        return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)

    pm, created = ingest_bundle(
        files,
        name=name,
        owner=request.user,
        project_id=f"github:{repo}",
        github=(repo, branch),
    )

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
        files = _fetch_bundle(token, repo, branch)
    except ValueError as exc:
        return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)

    pm.project_id = project_id
    ingest_bundle(files, github=(repo, branch), project_map=pm)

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
        files = _fetch_bundle(token, pm.github_repo, pm.github_branch)
    except ValueError as exc:
        return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)

    ingest_bundle(files, github=(pm.github_repo, pm.github_branch), project_map=pm)

    return Response({"id": pm.id, "name": pm.name, "synced": True, "last_synced_at": pm.last_synced_at})
