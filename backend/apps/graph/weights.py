"""
@c3:component
name: Repository Weigher
container: Backend
description: |
  - Reads the byte size of every file at one commit from GitHub, in a single call
  - Keeps only the files a scan of the same tree would have read, honouring the repository's own .c4ignore
  - Turns those bytes into an approximate line count, at the 44 bytes a line measured on this repository
  - Caches a commit's sizes for a day, keyed by the credential that read them
short_desc: Sizes a linked project's nodes from the size of its files on GitHub
uses:
- Workspace Weigher: "hands it the file sizes, gets back a size per element"
- Annotation Scanner: "reads the repository's .c4ignore patterns and the paths a scan would keep"
- GitHub: "lists every file at one commit with its byte size, and reads the repository's .c4ignore"
  short_desc: "lists a commit's file sizes"
  technology: HTTPS
"""
import hashlib
import re

from c4parser import apply_weights, keep_source_paths, parse_c4ignore, weigh_workspace
from django.core.cache import cache

_COMMIT_SHA = re.compile(r"^[0-9a-f]{40}$")
_WEIGHTS_TTL = 24 * 60 * 60
# Bytes per non-blank line, measured over this repository's 111 source files: global 43.5, median 43.7, p10-p90 27-53.
# NOTE: the divisor only makes the unit honest — the view normalises weight per view, so it never moves a node's size.
_BYTES_PER_LINE = 44
_TREE_URL = "https://api.github.com/repos/{repo}/git/trees/{ref}?recursive=1"
_IGNORE_URL = "https://api.github.com/repos/{repo}/contents/.seeforce/.c4ignore?ref={ref}"
_JSON_ACCEPT = "application/vnd.github+json"


def _cache_key(token: str | None, repo: str, ref: str) -> str | None:
    if not _COMMIT_SHA.match(ref):
        return None
    scope = hashlib.sha256((token or "public").encode()).hexdigest()[:16]
    return f"gh:weights:{scope}:{repo}@{ref}"


def _blob_sizes(get, token: str | None, repo: str, ref: str) -> dict[str, int] | None:
    """Every blob's size in bytes at one commit, or None when GitHub will not serve the whole tree."""
    resp = get(_TREE_URL.format(repo=repo, ref=ref), token, _JSON_ACCEPT)
    if token and resp.status_code in (401, 403, 404):
        resp = get(_TREE_URL.format(repo=repo, ref=ref), None, _JSON_ACCEPT)
    if not resp.ok:
        return None
    try:
        tree = resp.json()
    except ValueError:
        return None
    # NOTE: a truncated tree would weigh part of the repository as if it were all of it, which reads as real shrinkage.
    if tree.get("truncated") or not isinstance(tree.get("tree"), list):
        return None
    return {e["path"]: e["size"] for e in tree["tree"] if e.get("type") == "blob" and "size" in e}


def _ignore_patterns(get, token: str | None, repo: str, ref: str) -> list[str]:
    resp = get(_IGNORE_URL.format(repo=repo, ref=ref), token)
    if token and resp.status_code in (401, 403, 404):
        resp = get(_IGNORE_URL.format(repo=repo, ref=ref), None)
    return parse_c4ignore(resp.text) if resp.ok else []


def repository_weights(get, token: str | None, repo: str, ref: str, workspace: dict) -> dict | None:
    """Weight per element id for a linked project, or None when the repository cannot be weighed at this commit."""
    key = _cache_key(token, repo, ref)
    if key and (cached := cache.get(key)) is not None:
        return cached or None

    sizes = _blob_sizes(get, token, repo, ref)
    if not sizes:
        return None
    kept = keep_source_paths(sizes, patterns=_ignore_patterns(get, token, repo, ref))
    byte_weights = weigh_workspace(workspace, {p: sizes[p] for p in kept})
    weights = {k: round(v / _BYTES_PER_LINE) for k, v in byte_weights.items()}

    if key:
        cache.set(key, weights, _WEIGHTS_TTL)
    return weights or None


def apply_project_weights(project_map, workspace: dict) -> None:
    """Decorates a served workspace with the weights the project was ingested with, when it has any."""
    if project_map is not None and project_map.loc_json:
        apply_weights(workspace, project_map.loc_json)
