"""
@c2:container
name: MCP Server
system: SeeForce
technology: Python / MCP stdio
description: |
  - Answers an assistant's questions about the architecture over MCP (stdio):
    - What the system is, and which component a keyword or a file belongs to
    - What the edited files declare, and what their imports suggest
  - Hands an assistant the guide for each thing it can write: annotations, a feature catalogue, a feature's steps
  - Ships as the seeforce-mcp entry point of the seeforce-cli package
short_desc: Exposes SeeForce architecture context to AI coding assistants via MCP
uses:
    - Backend: "fetches workspace architecture data"
      technology: REST
"""

"""
@c3:component
name: Tool Handlers
container: MCP Server
description: |
  - Answers the questions an assistant asks about the model:
    - get_context names the system, its containers and what it answers
    - find_component returns the elements whose text matches a keyword
    - get_file_owner returns the component a file belongs to
    - get_architecture_for_files returns what the edited files declare, for a drift check
  - Returns a writing guide, unchanged, for each thing an assistant can author:
    - annotate_codebase returns the C4 annotation guide, with the repo's source appended
    - catalogue_features returns the guide for writing the feature catalogue
    - trace_feature returns the tracing guide, the feature, and the relationships its components declare
short_desc: Implements the MCP tools assistants call to query architecture
uses:
    - Workspace API Client: "loads the project's workspace"
    - Ownership Inference: "finds the component that owns each file asked about"
    - Delta Reporter: "flattens a workspace into the relationships its annotations declare"
      short_desc: "reads the declared relations"
"""

"""
SeeForce MCP Server — exposes architecture context to Claude Code and other AI assistants.

Configuration (env vars):
  SEEFORCE_API_URL      Base URL of SeeForce backend  (default: https://seeforce.onrender.com)
  SEEFORCE_PROJECT_ID   Project UUID. Falls back to nearest .c4project file.
  SEEFORCE_API_TOKEN    Optional token for authenticated instances.

Add to ~/.claude.json mcpServers (or use `claude mcp add`):
  {
    "seeforce": {
      "type": "stdio",
      "command": "seeforce-mcp",
      "env": { "SEEFORCE_API_URL": "https://your-seeforce.example.com" }
    }
  }

Each project repo should contain a .c4project file with its project UUID.
"""

import asyncio
import functools
import json
import os
from pathlib import Path

import httpx
from c4parser.delta import relationship_index
from c4parser.static_facts import extract_facts
from mcp.server.mcpserver import MCPServer

from seeforce_cli.backend_client import fetch_workspace
from seeforce_cli.mcp_config import API_URL, resolve_project_root
from seeforce_cli.mcp_ownership import infer_owner, render_owner
from seeforce_cli.mcp_static_facts import collapse_to_components
from seeforce_cli.mcp_workspace import (
    all_components,
    all_containers,
    all_systems,
    external_systems,
    format_rel,
)

_PROMPT_PATH = Path(__file__).parent / "prompts" / "c4_annotator.md"
_CATALOGUER_PATH = Path(__file__).parent / "prompts" / "feature_cataloguer.md"
_TRACER_PATH = Path(__file__).parent / "prompts" / "feature_tracer.md"
_SOURCE_EXTENSIONS = {".py", ".ts", ".tsx", ".js", ".java", ".go", ".cs", ".rb", ".rs"}
_EXCLUDE_DIRS = {"node_modules", "__pycache__", ".git", "dist", "build", "vendor", ".venv", "venv", ".env", "tests"}

server = MCPServer("SeeForce")


def _diagnosable(fn):
    """Turn any tool failure into an error the calling agent can act on, instead
    of an opaque transport-level "Error executing tool" that swallows the
    reason. The httpx branches add advice the generic one cannot; the bare
    Exception is the net that matters — an unlisted exception type used to
    surface as the same empty message as a dead backend, which is what made a
    plain project-id mismatch read like an auth failure for weeks.

    Runs at every tool call, so it also catches drift between which
    mcp_server.py is actually running and which repo the agent thinks it's
    talking to — the __file__ line below is what exposes that."""

    @functools.wraps(fn)
    async def wrapper(*args, **kwargs):
        try:
            return await fn(*args, **kwargs)
        except httpx.HTTPStatusError as exc:
            return (
                f"SeeForce backend returned {exc.response.status_code} from {exc.request.url}. "
                f"Check SEEFORCE_API_URL ({API_URL}) and SEEFORCE_API_TOKEN — this MCP server may be "
                f"pointed at the wrong environment or using an expired token.\n"
                f"Running from: {__file__}"
            )
        except httpx.HTTPError as exc:
            return (
                f"SeeForce backend unreachable at {API_URL}: {exc}. Is it running, and is "
                f"SEEFORCE_API_URL pointed at the right place?\nRunning from: {__file__}"
            )
        except Exception as exc:
            return (
                f"SeeForce {fn.__name__} failed: {type(exc).__name__}: {exc}\n"
                f"API_URL: {API_URL}\nRunning from: {__file__}"
            )

    return wrapper


@server.tool()
@_diagnosable
async def get_context() -> str:
    """
    Returns a high-level overview of the project architecture: systems, containers,
    technologies, descriptions, and C2-level relationships. Call this at the start of
    a session to understand the architecture before implementing anything.
    """
    ws = await fetch_workspace()
    lines: list[str] = [f"# Architecture: {ws.get('name', 'Unknown')}\n"]

    for sys in [s for s in all_systems(ws) if "External" not in s.get("tags", "")]:
        lines.append(f"## System: {sys['name']}")
        if sys.get("description"):
            lines.append(sys["description"])
        for cont in sys.get("containers", []):
            tech = f" ({cont['technology']})" if cont.get("technology") else ""
            lines.append(f"\n### Container: {cont['name']}{tech}")
            if cont.get("description"):
                lines.append(cont["description"])
            rels = cont.get("relationships", [])
            if rels:
                lines.append("Uses:")
                for rel in rels:
                    lines.append(f"  {format_rel(rel, ws)}")
        lines.append("")

    externals = external_systems(ws)
    if externals:
        lines.append("## External Systems")
        for ext in externals:
            lines.append(f"- **{ext['name']}**: {ext.get('description', '')}")

    return "\n".join(lines)


@server.tool()
@_diagnosable
async def find_component(query: str) -> str:
    """
    Search for a C4 component or container by name or keyword.
    Returns matching elements with description, technology, source file, and edges.
    Use when you need to know where a specific concern lives in the architecture.
    Example: 'auth', 'email', 'game session', 'cache'
    """
    ws = await fetch_workspace()
    q = query.lower()
    results: list[tuple[int, str, dict]] = []

    for comp in all_components(ws):
        score = 0
        if q in comp.get("name", "").lower():
            score += 10
        for word in q.split():
            if word in comp.get("description", "").lower():
                score += 1
        if score:
            results.append((score, "component", comp))

    for cont in all_containers(ws):
        score = 0
        if q in cont.get("name", "").lower():
            score += 10
        for word in q.split():
            if word in cont.get("description", "").lower():
                score += 1
        if score:
            results.append((score, "container", cont))

    results.sort(key=lambda x: x[0], reverse=True)

    if not results:
        return f"No components or containers found matching '{query}'."

    lines = [f"Found {len(results)} match(es) for '{query}':\n"]
    for i, (_, kind, el) in enumerate(results[:8], 1):
        container_hint = f" in {el['_container']}" if kind == "component" else f" (system: {el.get('_system', '?')})"
        lines.append(f"### {i}. {el['name']} [{kind}{container_hint}]")
        if el.get("technology"):
            lines.append(f"Technology: {el['technology']}")
        if el.get("description"):
            lines.append(f"Description:\n{el['description']}")
        if el.get("source_file"):
            lines.append(f"Source: {el['source_file']}")
        rels = el.get("relationships", [])
        if rels:
            lines.append("Uses:")
            for rel in rels:
                lines.append(f"  {format_rel(rel, ws)}")
        lines.append("")

    return "\n".join(lines)


@server.tool()
@_diagnosable
async def get_file_owner(file_path: str) -> str:
    """
    Given a file path, returns which C4 component or container owns it.
    Works for unannotated files via directory proximity inference.
    Returns the component's responsibility, existing edges, and confidence level.
    Use when starting to edit a file to understand its architectural context.
    """
    ws = await fetch_workspace(resolve_project_root([file_path]))
    return render_owner(file_path, infer_owner(file_path, ws), ws)


@server.tool()
@_diagnosable
async def get_architecture_for_files(file_paths: list[str]) -> str:
    """
    Given a list of modified or created files, returns architectural context for each:
    which component owns it, existing edges, and a flag if the file has no annotation.
    Call after implementing a feature to check whether the C4 architecture needs updating.
    """
    ws = await fetch_workspace(resolve_project_root(file_paths))
    known_externals = [e["name"] for e in external_systems(ws)]
    sections: list[str] = []

    for fp in file_paths:
        result = infer_owner(fp, ws)
        has_annotation = result["confidence"] == "exact"
        section = [
            f"=== {fp} ===",
            f"Annotation present: {'yes' if has_annotation else 'no'}",
            render_owner(fp, result, ws),
        ]
        if not has_annotation and result["confidence"] != "unknown":
            section.append(
                "\n⚠ No annotation on this file. Consider whether it introduces:\n"
                "  • A new named responsibility → new @c3:component\n"
                "  • A new external service dependency → new @c1:external + uses: edge\n"
                "  • A new cross-container relationship → new uses: entry on existing component"
            )
        sections.append("\n".join(section))

    if known_externals:
        sections.append(f"Known external systems in this project: {', '.join(known_externals)}")

    return "\n\n".join(sections) if sections else "No files provided."


_MAX_DOC_CHARS = 150


def _summarize_docstring(docstring: str) -> str:
    """One definition must stay one output line. A multi-line docstring dumped raw
    turns a cheap recall signal into a context flood, so keep only the first line,
    truncated."""
    if not docstring:
        return ""
    first = next((line.strip() for line in docstring.splitlines() if line.strip()), "")
    if len(first) > _MAX_DOC_CHARS:
        return first[:_MAX_DOC_CHARS].rstrip() + "…"
    return first


"""
@c3:component
name: Static Facts Query Handler
container: MCP Server
technology: Python
description: |
  - Implements the get_static_facts_for_files MCP tool, the drift challenge
  - Collapses the requested files' imports into component-level candidate edges
  - Drops edges between files of the same component
  - Hands the candidate edges to the assistant as a signal to confirm, never as truth
short_desc: Answers get_static_facts_for_files with candidate edges
uses:
- Workspace API Client: "fetches the workspace to resolve candidate edges to known components"
- Static Facts Extractor: "sends the file paths the assistant asked about, reads back their imports"
  short_desc: "reads a file's imports"
- Ownership Inference: "resolves each candidate edge endpoint's owning component"
"""
@server.tool()
@_diagnosable
async def get_static_facts_for_files(file_paths: list[str]) -> str:
    """
    Given a list of files, returns a statically-extracted CANDIDATE signal:
    imports observed in the code, resolved to components where possible, plus
    docstrings for any functions/classes defined in those files.

    This is NOT verified truth — it is a recall aid to catch relations you
    might otherwise miss. It cannot see dynamic wiring (DI, reflection,
    config-driven routes, message-bus subscriptions), and an edge here may be
    import-only with no real call site. Confirm each candidate against actual
    usage in the code before treating it as an architectural relation.
    """
    root = resolve_project_root(file_paths)
    ws = await fetch_workspace(root)
    facts = extract_facts(str(root), file_paths)
    if not facts:
        return "Static analysis unavailable (tree-sitter not installed, or no facts extracted for these files)."

    edges = collapse_to_components(facts, ws, infer_owner)

    lines: list[str] = ["⚠ CANDIDATE signal, not verified truth — confirm before annotating.\n"]
    for file_facts in facts:
        lines.append(f"=== {file_facts.file} ===")
        if file_facts.defines:
            lines.append("Definitions:")
            for d in file_facts.defines:
                summary = _summarize_docstring(d.docstring)
                doc = f" — {summary}" if summary else ""
                lines.append(f"  {d.kind} {d.name}{doc}")
        file_edges = [e for e in edges if e["from_file"] == file_facts.file]
        if file_edges:
            lines.append("Candidate edges:")
            for e in file_edges:
                dest = e["to_component"] or e["to_file"] or e["raw_import"]
                lines.append(f"  → {dest} (import: {e['raw_import']})")
        lines.append("")

    return "\n".join(lines)


@server.tool()
@_diagnosable
async def annotate_codebase() -> str:
    """
    Returns the SeeForce C4 annotation guide and all source files from the current project.
    Call this when the user asks to annotate their codebase with C4 architecture markers.
    After receiving the output: follow the guide to add @c1, @c2, @c3 annotations to the
    relevant files. Skip tests, migrations, and config boilerplate. When done, remind the
    user to run: seeforce scan . && git add -A && git commit -m "chore: add C4 annotations"
    """
    prompt = _PROMPT_PATH.read_text(encoding="utf-8")
    cwd = str(resolve_project_root())

    sections: list[str] = []
    total_chars = 0
    MAX_CHARS = 400_000

    for dirpath, dirnames, filenames in os.walk(cwd):
        dirnames[:] = [d for d in dirnames if d not in _EXCLUDE_DIRS]
        for filename in filenames:
            if Path(filename).suffix not in _SOURCE_EXTENSIONS:
                continue
            file_path = os.path.join(dirpath, filename)
            rel_path = os.path.relpath(file_path, cwd)
            try:
                content = Path(file_path).read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            section = f"### {rel_path}\n```\n{content}\n```\n"
            if total_chars + len(section) > MAX_CHARS:
                sections.append("### ⚠ Remaining files omitted — context limit reached.")
                break
            sections.append(section)
            total_chars += len(section)

    files_block = "\n".join(sections) if sections else "No source files found."
    return f"{prompt}\n\n---\n\n## Source Files\n\n{files_block}"


@server.tool()
@_diagnosable
async def catalogue_features() -> str:
    """
    Returns the SeeForce guide for building a feature catalogue — the list of intentions a repo
    serves, written to .seeforce/features.json and verified against the C4 model.
    Call this when the user asks to catalogue, list or document what their repo lets people do.
    After receiving the output: follow the guide, write the file, then run `seeforce features`
    to validate it. Never set reviewed_at, and never edit a feature that already has one.
    """
    return _CATALOGUER_PATH.read_text(encoding="utf-8")


def _read_local(root: Path, name: str, advice: str) -> dict:
    path = root / ".seeforce" / name
    if not path.exists():
        raise FileNotFoundError(f"no {path} — {advice}")
    return json.loads(path.read_text(encoding="utf-8"))


def _declared_between(workspace: dict, components: list[str]) -> list[str]:
    """The relationships the model declares between a feature's own components — the facts a hop must match."""
    inside = set(components)
    return [
        f"{src} → {dst}: {edge.description or '(no description annotated)'}"
        for (src, dst), edge in sorted(relationship_index(workspace).items())
        if src in inside and dst in inside
    ]


@server.tool()
@_diagnosable
async def trace_feature(feature_id: str) -> str:
    """
    Returns the SeeForce guide for writing one feature's ordered path — the steps a reader follows
    to see how that intention travels — plus the feature as stored and the relationships the model
    declares between its components. Call this when the user asks to trace, order or number the
    steps of a feature. After receiving the output: write the path into .seeforce/features.json,
    then run `seeforce features` to validate it. Never invent a relationship the model does not
    declare, and never touch a feature that already has a path.
    """
    root = resolve_project_root()
    catalogue = _read_local(root, "features.json", "run the catalogue_features tool first")
    workspace = _read_local(root, "workspace.json", "run `seeforce scan .` first")

    features = [f for c in catalogue.get("categories") or [] for f in c.get("features") or []]
    feature = next((f for f in features if f.get("id") == feature_id), None)
    if feature is None:
        known = ", ".join(sorted(str(f.get("id")) for f in features)) or "none"
        raise ValueError(f"no feature {feature_id!r} in the catalogue — it holds: {known}")

    declared = _declared_between(workspace, feature.get("components") or [])
    return "\n\n---\n\n".join([
        _TRACER_PATH.read_text(encoding="utf-8"),
        f"## The feature as stored\n\n```json\n{json.dumps(feature, indent=2, ensure_ascii=False)}\n```",
        "## Relationships the model declares between its components\n\n"
        + ("\n".join(f"- {line}" for line in declared) if declared
           else "None. Every hop this path needs must be annotated in the code first."),
    ])


def main():
    asyncio.run(server.run_stdio_async())


if __name__ == "__main__":
    main()
