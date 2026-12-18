"""
@c3:component
name: Delta View API
container: Backend
technology: Django REST Framework
description: |
  - Lists the linked repository's open pull requests
  - Fetches workspace.json from GitHub at the pull request's merge base and head commits
  - Compares the two snapshots
  - Returns the decorated C1/C2/C3 view of that comparison
  - Reads the repository with the requesting user's own installation token
  - Caches each commit's workspace.json in memory for a day, keyed by token
short_desc: Serves open pull requests and the decorated delta view
uses:
- GitHub Import:
  - "resolves the installation token"
  - "fetches workspace.json at the base and head commits"
  short_desc: "fetches base and head workspace.json"
- GitHub:
  - "lists the repository's open pull requests"
  - "reads one pull request by number"
  - "resolves the commit a pull request's branch forked from"
  short_desc: "lists and reads pull requests"
  technology: HTTPS
- Repository Weigher: "asks for each side's element weights, so the compared map sizes its nodes"
- Delta Reporter: "hands it the base and head workspace.json to compare"
- Delta Presenter: "hands it both workspaces and their comparison, gets back the level's graph with change states"
- Graph transformer: "reads node and edge overlays so the compared view keeps authored labels"
- Database/Database: "reads the ProjectMap row the comparison is requested for"
"""
import requests as http_requests
from c4parser import apply_weights
from c4parser.delta import diff
from c4parser.exceptions import C4ValidationError
from rest_framework import status
from rest_framework.decorators import api_view
from rest_framework.response import Response

from ..delta_presenter import decorate
from ..models import ProjectMap
from ..transformers import overlay_maps
from ..weights import repository_weights
from ._permissions import _require_access, _require_auth
from .github_import import _fetch_workspace_json, _get_contents, _github_token

_PULLS_URL = "https://api.github.com/repos/{repo}/pulls?state=open&per_page=50"
_PULL_URL = "https://api.github.com/repos/{repo}/pulls/{number}"
_COMPARE_URL = "https://api.github.com/repos/{repo}/compare/{base}...{head}"
_JSON_ACCEPT = "application/vnd.github+json"


class _Refused(ValueError):
    """GitHub refused the requester's own access to the repository."""


class _SideMissing(ValueError):
    """One side of the comparison could not be read."""

    def __init__(self, side: str, message: str):
        self.side = side
        super().__init__(message)


def _get_json(url: str, token: str | None, repo: str, absent_ok: bool = False):
    resp = _get_contents(url, token, _JSON_ACCEPT)
    # A public repo is served without auth, exactly as the contents read falls back.
    if token and resp.status_code in (401, 403, 404):
        resp = _get_contents(url, None, _JSON_ACCEPT)
    if resp.status_code in (401, 403):
        raise _Refused(f"Your GitHub App installation does not give you access to {repo}.")
    if resp.status_code == 404:
        if absent_ok:
            return None
        raise _Refused(f"{repo} was not found, or it is private and not in your GitHub App installation.")
    if not resp.ok:
        raise ValueError(f"GitHub API error {resp.status_code}.")
    try:
        return resp.json()
    except ValueError:
        raise ValueError("GitHub returned a response that is not valid JSON.")


def _option(pr: dict) -> dict:
    """The fields of a pull request the comparison needs, from GitHub's own representation."""
    return {
        "number": pr["number"],
        "title": pr.get("title", ""),
        "head_ref": pr.get("head", {}).get("ref", ""),
        "base_ref": pr.get("base", {}).get("ref", ""),
        "head_sha": pr.get("head", {}).get("sha", ""),
        # NOTE: the branch tip GitHub records, which moves on without the branch; the single-pull-request read replaces it with the merge base.
        "base_sha": pr.get("base", {}).get("sha", ""),
    }


def _merge_base_sha(token: str | None, repo: str, option: dict) -> str:
    """The commit the branch forked from, so commits the base gained since do not read as removals."""
    url = _COMPARE_URL.format(repo=repo, base=option["base_sha"], head=option["head_sha"])
    compared = _get_json(url, token, repo, absent_ok=True) or {}
    return (compared.get("merge_base_commit") or {}).get("sha", "")


def _open_pull_requests(user, repo: str) -> list[dict]:
    """The repository's open pull requests, each carrying both commits the comparison needs."""
    token = _github_token(user, repo)
    return [_option(pr) for pr in _get_json(_PULLS_URL.format(repo=repo), token, repo)]


def _open_pull_request(user, repo: str, number: int) -> dict | None:
    """One pull request by number, or None once it is no longer open."""
    token = _github_token(user, repo)
    # NOTE: GitHub answers 404 both for a pull request that never existed and for a repo the requester cannot see, so absent_ok folds the two into "gone".
    pr = _get_json(_PULL_URL.format(repo=repo, number=number), token, repo, absent_ok=True)
    if not pr or pr.get("state") != "open":
        return None
    option = _option(pr)
    # A force-pushed or deleted commit leaves no merge base to read, so the recorded tip stays the best baseline left.
    option["base_sha"] = _merge_base_sha(token, repo, option) or option["base_sha"]
    return option


def _load_both(user, repo: str, option: dict) -> tuple[dict, dict]:
    """Read the committed baseline on each side, saying which side failed when one does."""
    token = _github_token(user, repo)
    loaded = {}
    for side in ("base", "head"):
        try:
            loaded[side] = _fetch_workspace_json(token, repo, option[f"{side}_sha"])
        except ValueError as exc:
            raise _SideMissing(side, str(exc))
    return loaded["base"], loaded["head"]


def _weigh_both(user, repo: str, option: dict, base_ws: dict, head_ws: dict) -> None:
    """Sizes both sides from the repository, since the committed workspace carries no weights (docs/adr/0004)."""
    token = _github_token(user, repo)
    for side, workspace in (("base", base_ws), ("head", head_ws)):
        if weights := repository_weights(_get_contents, token, repo, option[f"{side}_sha"], workspace):
            apply_weights(workspace, weights)


def _linked_project(request, project_map_id):
    """Resolve the project and refuse early: signed out, no access, or no repository to compare."""
    if err := _require_auth(request):
        return None, err
    try:
        pm = ProjectMap.objects.get(id=project_map_id)
    except ProjectMap.DoesNotExist:
        return None, Response(status=status.HTTP_404_NOT_FOUND)
    if err := _require_access(request, pm):
        return None, err
    if not pm.github_repo:
        return None, Response(
            {"error": "This project is not linked to a GitHub repository, so there is nothing to "
                      "compare. Link it from the project menu, or use `seeforce delta` locally."},
            status=status.HTTP_400_BAD_REQUEST,
        )
    return pm, None


@api_view(["GET"])
def project_pull_requests(request, project_map_id):
    pm, err = _linked_project(request, project_map_id)
    if err:
        return err
    try:
        return Response(_open_pull_requests(request.user, pm.github_repo))
    except _Refused as exc:
        return Response({"error": str(exc)}, status=status.HTTP_403_FORBIDDEN)
    except (ValueError, http_requests.RequestException) as exc:
        return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)


@api_view(["GET"])
def project_delta_view(request, project_map_id, level):
    pm, err = _linked_project(request, project_map_id)
    if err:
        return err

    requested = request.query_params.get("pr", "")
    if not requested.isdigit():
        return Response(
            {"error": "A pull request number is required, as ?pr=<number>."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    try:
        option = _open_pull_request(request.user, pm.github_repo, int(requested))
    except _Refused as exc:
        return Response({"error": str(exc)}, status=status.HTTP_403_FORBIDDEN)
    except (ValueError, http_requests.RequestException) as exc:
        return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)

    if option is None:
        return Response(
            {"error": f"Pull request #{requested} is not open on {pm.github_repo} any more, so the "
                      "comparison cannot be built.", "missing": None},
            status=status.HTTP_409_CONFLICT,
        )

    try:
        base_ws, head_ws = _load_both(request.user, pm.github_repo, option)
        _weigh_both(request.user, pm.github_repo, option, base_ws, head_ws)
    except _SideMissing as exc:
        return Response({"error": str(exc), "missing": exc.side}, status=status.HTTP_409_CONFLICT)
    except (ValueError, http_requests.RequestException) as exc:
        return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)

    try:
        delta = diff(base_ws, head_ws)
    except C4ValidationError as exc:
        return Response({"error": str(exc)}, status=status.HTTP_409_CONFLICT)

    node_overlay, edge_overlay = overlay_maps(pm)
    result = decorate(
        base_ws, head_ws, delta, level,
        request.query_params.get("system"), request.query_params.get("container"),
        node_overlay, edge_overlay,
    )
    result["comparison"] = option
    return Response(result)
