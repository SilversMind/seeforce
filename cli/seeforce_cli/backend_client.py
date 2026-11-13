"""
@c3:component
name: Workspace API Client
container: MCP Server
technology: Python / httpx
description: |
  - Fetches the project's workspace.json from the Backend
  - Picks the project from the configured UUID, else the most recently updated one
short_desc: Fetches the current project's workspace.json from the Backend
uses:
- Backend/Project Lifecycle API: "fetches the project's stored workspace snapshot"
  technology: REST
"""

from pathlib import Path

import httpx

from seeforce_cli.mcp_config import API_URL, http_headers, resolve_project_id


async def fetch_workspace(root: Path | None = None) -> dict:
    """Return source_json for the project owning `root` (default: the launch dir)."""
    project_id = resolve_project_id(root)
    async with httpx.AsyncClient(base_url=API_URL, headers=http_headers(), timeout=15) as client:
        if project_id:
            r = await client.get("/api/graph/")
            r.raise_for_status()
            projects = r.json()
            if not isinstance(projects, list):
                projects = [projects]
            # GitHub owner/repo are case-insensitive, so project ids can drift in case.
            wanted = project_id.casefold()
            match_meta = next((p for p in projects if (p.get("project_id") or "").casefold() == wanted), None)
            if not match_meta:
                raise ValueError(f"No project found with id {project_id!r}")
            r2 = await client.get(f"/api/graph/{match_meta['id']}/")
            r2.raise_for_status()
            data = r2.json()
        else:
            raise ValueError(
                "No SeeForce project resolved for this directory. "
                "Run `seeforce mcp install` here, or set SEEFORCE_PROJECT_ID."
            )

    return data.get("source_json", {})
