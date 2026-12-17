"""
@c3:component
name: Bundle Ingest
container: Backend
description: |
  - Declares the .seeforce bundle contract: which files a project is made of, which are required, and where each lands on the ProjectMap
  - Decodes a bundle from any source: an uploaded zip, or a per-file getter the GitHub import supplies
  - Creates or updates the ProjectMap a decoded bundle describes, so both ingestion paths produce the same row
short_desc: Declares the .seeforce bundle contract and ingests a bundle into a ProjectMap
uses:
- Database/Database: "creates or updates the ProjectMap row a bundle describes, and its lexicon entries"
"""

"""
@lexicon
term: bundle
definition: The set of files under .seeforce/ that describes one project — workspace.json always, plus features.json and project.json when they exist. It is what a scan writes into a checkout, what gets committed alongside the code, and the only thing the app reads to draw that project's map.
"""

import json
import zipfile
from dataclasses import dataclass
from pathlib import PurePosixPath

from django.utils import timezone

from .models import ProjectMap, sync_lexicon_entries

MAX_ENTRIES = 200
MAX_MEMBER_BYTES = 5 * 1024 * 1024
MAX_TOTAL_BYTES = 20 * 1024 * 1024
MAX_ZIP_BYTES = 10 * 1024 * 1024


class BundleError(ValueError):
    """A bad bundle; every message is user-facing and safe to return verbatim."""


@dataclass(frozen=True)
class BundleFile:
    name: str
    required: bool
    field: str | None


BUNDLE = (
    BundleFile("workspace.json", required=True, field="source_json"),
    BundleFile("features.json", required=False, field="features_json"),
    BundleFile("project.json", required=False, field=None),
)
BUNDLE_NAMES = {member.name for member in BUNDLE}
WORKSPACE = BUNDLE[0]


def fetch_bundle(getter) -> dict[str, dict]:
    """Decode the contract's members from a `BundleFile -> bytes | dict | None` getter, None meaning absent."""
    files = {}
    for member in BUNDLE:
        raw = getter(member)
        if raw is not None:
            files[member.name] = decode_member(member.name, raw)
    _require_members(files)
    return files


def decode_member(name: str, raw: bytes | str | dict) -> dict:
    """Validate one member, parsing it first when the source handed over raw bytes rather than parsed JSON."""
    value = raw
    if isinstance(raw, (bytes, str)):
        try:
            value = json.loads(raw)
        except (json.JSONDecodeError, UnicodeDecodeError):
            raise BundleError(f".seeforce/{name} is not valid JSON.")
    if not isinstance(value, dict):
        raise BundleError(f".seeforce/{name} is not a JSON object.")
    return value


def read_bundle_from_zip(fileobj) -> dict[str, dict]:
    """Decode the contract's members from an untrusted zip, never writing to or reading from the filesystem."""
    try:
        zf = zipfile.ZipFile(fileobj)
    except zipfile.BadZipFile:
        raise BundleError("That file is not a zip archive.")
    files, total = {}, 0
    with zf:
        infos = zf.infolist()
        if len(infos) > MAX_ENTRIES:
            raise BundleError(f"The zip holds more than {MAX_ENTRIES} entries.")
        for info in infos:
            name = _contract_name(info)
            if name is None or name in files:
                continue
            if info.file_size > MAX_MEMBER_BYTES:
                raise BundleError(f".seeforce/{name} is larger than {MAX_MEMBER_BYTES // 1024 // 1024} MB.")
            with zf.open(info) as member:
                # NOTE: read one byte past the cap rather than trusting file_size, which a zip bomb lies about.
                raw = member.read(MAX_MEMBER_BYTES + 1)
            if len(raw) > MAX_MEMBER_BYTES:
                raise BundleError(f".seeforce/{name} is larger than {MAX_MEMBER_BYTES // 1024 // 1024} MB.")
            total += len(raw)
            if total > MAX_TOTAL_BYTES:
                raise BundleError(f"The zip's contents exceed {MAX_TOTAL_BYTES // 1024 // 1024} MB uncompressed.")
            files[name] = decode_member(name, raw)
    _require_members(files)
    return files


def bundle_project_id(files: dict[str, dict]) -> str | None:
    """The project_id .seeforce/project.json carries, or None; a repo-derived id always wins over this one."""
    project_id = (files.get("project.json") or {}).get("project_id")
    return project_id.strip() if isinstance(project_id, str) and project_id.strip() else None


def ingest_bundle(
    files: dict[str, dict],
    *,
    name: str | None = None,
    owner=None,
    project_id: str | None = None,
    github: tuple[str, str] | None = None,
    project_map: ProjectMap | None = None,
) -> tuple[ProjectMap, bool]:
    """Create or update the ProjectMap a decoded bundle describes; the single writer behind both ingestion paths."""
    fields = {member.field: files.get(member.name) for member in BUNDLE if member.field}
    if name:
        fields["name"] = name
    if github:
        repo, branch = github
        fields |= {"github_repo": repo, "github_branch": branch, "last_synced_at": timezone.now()}

    pm = project_map
    if pm is None and project_id:
        # GitHub owner/repo are case-insensitive, so reuse a row that only differs in case.
        pm = ProjectMap.objects.filter(project_id__iexact=project_id).first()
    created = pm is None
    if created:
        pm = ProjectMap(project_id=project_id, name="")
    if owner:
        pm.owner = owner
    for field, value in fields.items():
        setattr(pm, field, value)
    pm.save()
    sync_lexicon_entries(pm, pm.source_json)
    return pm, created


def _contract_name(info: zipfile.ZipInfo) -> str | None:
    """The contract member a zip entry is, or None for a directory, a traversal attempt or an unknown file."""
    if info.is_dir():
        return None
    path = PurePosixPath(info.filename.replace("\\", "/"))
    if path.is_absolute() or ".." in path.parts or path.name not in BUNDLE_NAMES:
        return None
    return path.name if str(path.parent) in (".", ".seeforce") else None


def _require_members(files: dict[str, dict]) -> None:
    for member in BUNDLE:
        if member.required and member.name not in files:
            raise BundleError(f"The bundle has no .seeforce/{member.name}.")
