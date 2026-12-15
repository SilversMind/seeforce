import os
from pathlib import Path


def collapse_to_components(facts: list, ws: dict, infer_owner) -> list[dict]:
    """
    facts: list of FileFacts-shaped objects (from c4parser.static_facts.extract_facts)
    ws: workspace dict (from fetch_workspace())
    infer_owner: infer_owner(file_path, ws) -> dict, matching ownership.py's signature

    Returns one dict per surviving candidate edge: from_file, from_component,
    raw_import, to_file, to_component. Intra-component edges (both endpoints
    resolve to the same known component) are dropped. When either endpoint's
    owner is unknown (no annotations yet — cold start), the edge is kept with
    component=None: there's nothing to collapse against yet, so it passes
    through as a raw recall signal.
    """
    edges: list[dict] = []
    for file_facts in facts:
        from_owner = infer_owner(file_facts.file, ws)
        from_component = from_owner["element"]["name"] if from_owner["element"] else None

        for imp in file_facts.imports:
            to_component = None
            if imp.resolved_path is not None:
                to_owner = infer_owner(imp.resolved_path, ws)
                to_component = to_owner["element"]["name"] if to_owner["element"] else None
                if from_component is not None and from_component == to_component:
                    continue

            edges.append({
                "from_file": file_facts.file,
                "from_component": from_component,
                "raw_import": imp.raw,
                "to_file": imp.resolved_path,
                "to_component": to_component,
            })

    return edges


_FACT_EXTENSIONS = {".py", ".ts", ".tsx"}
_SKIP_DIRS = {"node_modules", "__pycache__", ".git", "dist", "dist-widget", "build", "vendor", ".venv", "venv", "tests", ".claude"}


def _source_files(root: str) -> list[str]:
    """Every file under root the static extractor can read."""
    found: list[str] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in _SKIP_DIRS]
        found += [
            os.path.join(dirpath, f) for f in filenames if Path(f).suffix in _FACT_EXTENSIONS
        ]
    return found


def undeclared_edges(root: str, ws: dict, infer_owner) -> list[str]:
    """Component pairs the code imports across and the model never declares, one warning each."""
    # NOTE: only files a component claims by exact source_file count, because a proximity guess at either end makes the pair a guess too.
    from c4parser.delta import relationship_index
    from c4parser.static_facts import extract_facts

    def owned(path: str) -> str | None:
        owner = infer_owner(path, ws)
        if owner["kind"] != "component" or owner["confidence"] != "exact":
            return None
        return owner["element"]["name"]

    declared = {(a.split(" (")[0], b.split(" (")[0]) for a, b in relationship_index(ws)}
    pairs: set[tuple[str, str]] = set()
    for facts in extract_facts(root, _source_files(root)):
        source = owned(facts.file)
        if source is None:
            continue
        for imported in facts.imports:
            if imported.resolved_path is None:
                continue
            dest = owned(imported.resolved_path)
            if dest is None or dest == source or (source, dest) in declared:
                continue
            pairs.add((source, dest))
    return [
        f"'{source}' imports '{dest}', which no relationship declares — "
        f"add `uses: {dest}` to '{source}', or the import is not architectural"
        for source, dest in sorted(pairs)
    ]
