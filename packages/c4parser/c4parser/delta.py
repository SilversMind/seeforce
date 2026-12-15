"""
@c3:component
name: Delta Reporter
container: Annotation Parser
technology: Python
description: |
  - Compares the two workspace.json snapshots its caller hands it
  - Reads each element's description and each edge's actions from them
  - Pairs elements by kind and source file, so a rename reads as a rename
  - Pairs the leftovers by kind and name, so a moved file reads as a move
  - Pairs an edge whose target moved inside the old target, so a requalification reads as one change
  - Renders the delta as markdown, one row per changed capability or action
  - Reports catalogue features that lost an element
  - Reports a catalogue hop the model no longer declares, as the annotation it wants
short_desc: Compares two workspace snapshots into an architecture delta
uses:
- Capabilities: "hands it each changed description's before and after text to diff"
"""
from dataclasses import dataclass, field

from .capabilities import changed_capabilities, diff_capabilities
from .exceptions import C4ValidationError

COMPARED_FIELDS = ("name", "description", "short_desc", "technology", "tags", "source_file")


@dataclass
class Element:
    """One system, person, container, or component, flattened out of a workspace."""
    kind: str
    name: str
    path: str
    id: str
    source_file: str
    parent: str = ""
    fields: dict[str, str] = field(default_factory=dict)
    relations: list[dict[str, str]] = field(default_factory=list)


def _element(kind: str, raw: dict, path: str, parent: str = "") -> Element:
    return Element(
        kind=kind,
        name=raw.get("name", ""),
        path=path,
        id=raw.get("id", ""),
        source_file=raw.get("source_file", "") or "",
        parent=parent,
        fields={f: raw.get(f, "") or "" for f in COMPARED_FIELDS},
        relations=list(raw.get("relationships") or []),
    )


def flatten(ws: dict) -> list[Element]:
    """Walk people and systems/containers/components into flat records."""
    if not isinstance(ws, dict):
        raise C4ValidationError(f"workspace must be a JSON object, got {type(ws).__name__}")
    model = ws.get("model")
    if not isinstance(model, dict):
        raise C4ValidationError("workspace has no 'model' object")

    out: list[Element] = []
    for person in model.get("people") or []:
        out.append(_element("person", person, person.get("name", "")))
    for system in model.get("softwareSystems") or []:
        system_path = system.get("name", "")
        out.append(_element("system", system, system_path))
        for container in system.get("containers") or []:
            container_path = f"{container.get('name', '')} ({system_path})"
            out.append(_element("container", container, container_path, system_path))
            for component in container.get("components") or []:
                component_path = f"{component.get('name', '')} ({container.get('name', '')})"
                out.append(_element("component", component, component_path, container_path))
    return out


def _bucket(elements: list[Element]) -> dict[tuple[str, str], list[Element]]:
    """Group by (kind, source_file), falling back to the derived id when there is no file."""
    out: dict[tuple[str, str], list[Element]] = {}
    for e in elements:
        key = (e.kind, e.source_file) if e.source_file else (e.kind, f"id:{e.id}")
        out.setdefault(key, []).append(e)
    return out


def pair(
    base: list[Element], head: list[Element]
) -> tuple[list[tuple[Element, Element]], list[Element], list[Element]]:
    """Match base elements to head elements, returning (pairs, added, removed)."""
    pairs: list[tuple[Element, Element]] = []
    added: list[Element] = []
    removed: list[Element] = []

    head_buckets = _bucket(head)
    for key, b_items in _bucket(base).items():
        h_items = head_buckets.pop(key, [])
        # A bucket holding exactly one element on each side pairs directly, which
        # NOTE: lets a rename read as a rename instead of a remove plus an add.
        if len(b_items) == 1 and len(h_items) == 1:
            pairs.append((b_items[0], h_items[0]))
            continue
        by_name = {e.name: e for e in h_items}
        for b in b_items:
            match = by_name.pop(b.name, None)
            if match is not None:
                pairs.append((b, match))
            else:
                removed.append(b)
        added.extend(by_name.values())

    for h_items in head_buckets.values():
        added.extend(h_items)
    return _pair_moves(pairs, added, removed)


def _pair_moves(
    pairs: list[tuple[Element, Element]], added: list[Element], removed: list[Element]
) -> tuple[list[tuple[Element, Element]], list[Element], list[Element]]:
    """Pair a removed and an added element sharing kind and path, so a moved file is a source_file change."""
    def unique(items: list[Element]) -> dict[tuple[str, str], Element]:
        counts: dict[tuple[str, str], int] = {}
        for e in items:
            counts[(e.kind, e.path)] = counts.get((e.kind, e.path), 0) + 1
        return {(e.kind, e.path): e for e in items if counts[(e.kind, e.path)] == 1}

    gone, new = unique(removed), unique(added)
    moved = gone.keys() & new.keys()
    pairs = pairs + [(gone[k], new[k]) for k in sorted(moved)]
    added = [e for e in added if (e.kind, e.path) not in moved]
    removed = [e for e in removed if (e.kind, e.path) not in moved]
    return pairs, added, removed


@dataclass
class FieldChange:
    field: str
    before: str
    after: str
    # A description change also carries its bullet-by-bullet diff tree.
    capabilities: list[dict] | None = None

    def __post_init__(self) -> None:
        if self.field == "description" and self.capabilities is None:
            self.capabilities = diff_capabilities(self.before, self.after)


@dataclass
class ElementChange:
    path: str
    kind: str
    source_file: str
    fields: list[FieldChange] = field(default_factory=list)


@dataclass
class Edge:
    source_path: str
    dest_path: str
    description: str = ""
    short_desc: str = ""
    technology: str = ""


@dataclass
class EdgeChange:
    source_path: str
    dest_path: str
    fields: list[FieldChange] = field(default_factory=list)


@dataclass
class Delta:
    added: list[Element] = field(default_factory=list)
    removed: list[Element] = field(default_factory=list)
    changed: list[ElementChange] = field(default_factory=list)
    edges_added: list[Edge] = field(default_factory=list)
    edges_removed: list[Edge] = field(default_factory=list)
    edges_changed: list[EdgeChange] = field(default_factory=list)


def _changed_fields(before: Element, after: Element) -> list[FieldChange]:
    return [
        FieldChange(f, before.fields.get(f, ""), after.fields.get(f, ""))
        for f in COMPARED_FIELDS
        if before.fields.get(f, "") != after.fields.get(f, "")
    ]


def _canonical_ids(
    pairs: list[tuple[Element, Element]], added: list[Element], removed: list[Element]
) -> dict[str, str]:
    """Map every element id to one token, shared by a paired base and head element."""
    canon: dict[str, str] = {}
    for b, h in pairs:
        if b.id:
            canon[b.id] = h.path
        if h.id:
            canon[h.id] = h.path
    for e in (*added, *removed):
        if e.id:
            canon[e.id] = e.path
    return canon


def _edges(elements: list[Element], canon: dict[str, str]) -> dict[tuple[str, str], Edge]:
    """Key each relation by its endpoints' canonical tokens, not by its derived id."""
    # Keyed by (source, dest), so two relations between one pair collapse; build rejects that input.
    out: dict[tuple[str, str], Edge] = {}
    for e in elements:
        src = canon.get(e.id) or e.path
        for rel in e.relations:
            raw_dest = rel.get("destinationId", "") or ""
            dest = canon.get(raw_dest) or raw_dest or "?"
            out[(src, dest)] = Edge(
                source_path=src,
                dest_path=dest,
                description=rel.get("description", "") or "",
                short_desc=rel.get("short_desc", "") or "",
                technology=rel.get("technology", "") or "",
            )
    return out


def relationship_index(ws: dict) -> dict[tuple[str, str], Edge]:
    """Every relationship one snapshot declares, keyed by its endpoints' paths (FR-033)."""
    # ponytail: _edges collapses two relations between one pair into one key, so a hop proves *a*
    # NOTE: relationship between its endpoints, not which of two — revisit when a pair needs both told apart.
    elements = flatten(ws)
    return _edges(elements, {e.id: e.path for e in elements})


def _edge_fields(before: Edge, after: Edge) -> list[FieldChange]:
    return [
        FieldChange(name, getattr(before, name), getattr(after, name))
        for name in ("description", "short_desc", "technology")
        if getattr(before, name) != getattr(after, name)
    ]


def _nested(inner: str, outer: str, parent_of: dict[str, str]) -> bool:
    """True when outer encloses inner at any depth, so sharpening a system-level target to a component still pairs."""
    seen: set[str] = set()
    while inner and inner not in seen:
        seen.add(inner)
        # NOTE: the seen guard matters — parent_of merges two snapshots, so a path collision could otherwise cycle.
        if (inner := parent_of.get(inner, "")) == outer:
            return True
    return False


def _pair_retargets(
    added: list[Edge], removed: list[Edge], parent_of: dict[str, str]
) -> tuple[list[EdgeChange], list[Edge], list[Edge]]:
    """Pair a removed and an added edge sharing a source when one target is nested in the other, so a requalified target reads as one change."""
    def candidates(edge: Edge, others: list[Edge]) -> list[Edge]:
        return [
            o for o in others
            if o.source_path == edge.source_path
            and (_nested(o.dest_path, edge.dest_path, parent_of) or _nested(edge.dest_path, o.dest_path, parent_of))
        ]

    changes: list[EdgeChange] = []
    paired_added: set[int] = set()
    paired_removed: set[int] = set()
    for i, gone in enumerate(removed):
        matches = candidates(gone, added)
        # NOTE: both sides must be unambiguous, or one removed edge would claim an arbitrary one of several new targets.
        if len(matches) != 1 or len(candidates(matches[0], removed)) != 1:
            continue
        new = matches[0]
        paired_added.add(added.index(new))
        paired_removed.add(i)
        # NOTE: a target that only grew more precise says nothing about the relation, so it reports nothing at all.
        # ponytail: an identical description is assumed to be a requalification, revisit if a real reroute hides behind one
        if fields := _edge_fields(gone, new):
            changes.append(EdgeChange(
                new.source_path, new.dest_path,
                [FieldChange("dest", gone.dest_path, new.dest_path), *fields],
            ))
    return (
        changes,
        [e for i, e in enumerate(added) if i not in paired_added],
        [e for i, e in enumerate(removed) if i not in paired_removed],
    )


def diff(base_ws: dict, head_ws: dict) -> Delta:
    """Compare two workspaces into a Delta of elements and relations."""
    base = flatten(base_ws)
    head = flatten(head_ws)
    pairs, added, removed = pair(base, head)

    changed: list[ElementChange] = []
    for b, h in pairs:
        fields = _changed_fields(b, h)
        if fields:
            changed.append(ElementChange(path=h.path, kind=h.kind, source_file=h.source_file, fields=fields))

    canon = _canonical_ids(pairs, added, removed)
    base_edges = _edges(base, canon)
    head_edges = _edges(head, canon)

    edges_added = [e for key, e in head_edges.items() if key not in base_edges]
    edges_removed = [e for key, e in base_edges.items() if key not in head_edges]
    edges_changed: list[EdgeChange] = []
    for key, head_edge in head_edges.items():
        base_edge = base_edges.get(key)
        if base_edge is None:
            continue
        if fields := _edge_fields(base_edge, head_edge):
            edges_changed.append(EdgeChange(key[0], key[1], fields))

    parent_of = {e.path: e.parent for e in (*base, *head)}
    retargets, edges_added, edges_removed = _pair_retargets(edges_added, edges_removed, parent_of)
    edges_changed += retargets

    return Delta(
        added=added,
        removed=removed,
        changed=changed,
        edges_added=edges_added,
        edges_removed=edges_removed,
        edges_changed=edges_changed,
    )


_MAX_INLINE_VALUE = 60
_KIND_HEADINGS = (
    ("system", "Systems"),
    ("person", "People"),
    ("container", "Containers"),
    ("component", "Components"),
)


_CAPABILITY_MARKS = {"added": "+", "removed": "−", "reworded": "~"}


def _render_capabilities(change: FieldChange, noun: str) -> list[str]:
    """One indented row per bullet that was added, removed or reworded."""
    rows = []
    for status, text, before in changed_capabilities(change.capabilities or []):
        was = f' (was "{before}")' if before else ""
        rows.append(f"  {_CAPABILITY_MARKS[status]} {noun}: {text}{was}")
    return rows


_PLURALS = {"capability": "capabilities", "action": "actions"}


def _change_rows(head: str, fields: list[FieldChange], noun: str) -> list[str]:
    """Render a change as its head row, then the bullet rows of its description."""
    others = [f for f in fields if f.field != "description"]
    desc = [f for f in fields if f.field == "description"]
    summary = "; ".join([_render_field(f) for f in others] + [_PLURALS[noun] for _ in desc])
    return [f"~ {head} — {summary}", *(row for f in desc for row in _render_capabilities(f, noun))]


def capability_summary(tree: list[dict]) -> str:
    """Count changed bullets per status, e.g. "capabilities: +1 −1 ~1"."""
    rows = changed_capabilities(tree)
    counts = [f"{mark}{n}" for status, mark in _CAPABILITY_MARKS.items() if (n := sum(r[0] == status for r in rows))]
    return f"capabilities: {' '.join(counts)}" if counts else "capabilities"


def _render_field(change: FieldChange) -> str:
    if change.field == "name":
        return f'renamed from "{change.before}"'
    values = (change.before, change.after)
    if any(len(v) > _MAX_INLINE_VALUE or "\n" in v for v in values):
        return change.field
    return f"{change.field}: {change.before} → {change.after}"


def render_markdown(delta: Delta) -> str:
    """Render a Delta as the markdown change list. One renderer over the structure."""
    added = len(delta.added) + len(delta.edges_added)
    removed = len(delta.removed) + len(delta.edges_removed)
    changed = len(delta.changed) + len(delta.edges_changed)
    if not (added or removed or changed):
        return "## Architecture delta\n\nNo architecture changes."

    lines = [
        "## Architecture delta",
        "",
        f"{added} added, {removed} removed, {changed} changed",
    ]

    for kind, heading in _KIND_HEADINGS:
        rows: list[str] = []
        for e in delta.added:
            if e.kind == kind:
                rows.append(f"+ {e.path}{f' — {e.source_file}' if e.source_file else ''}")
        for e in delta.removed:
            if e.kind == kind:
                rows.append(f"− {e.path}{f' — {e.source_file}' if e.source_file else ''}")
        for c in delta.changed:
            if c.kind == kind:
                rows += _change_rows(c.path, c.fields, "capability")
        if rows:
            lines += ["", f"### {heading}", *rows]

    edge_rows: list[str] = []
    for e in delta.edges_added:
        edge_rows.append(f'+ {e.source_path} → {e.dest_path}: "{e.description}"')
    for e in delta.edges_removed:
        edge_rows.append(f'− {e.source_path} → {e.dest_path}: "{e.description}"')
    for c in delta.edges_changed:
        edge_rows += _change_rows(f"{c.source_path} → {c.dest_path}", c.fields, "action")
    if edge_rows:
        lines += ["", "### Relationships", *edge_rows]

    return "\n".join(lines)


def broken_features(catalogue, delta: Delta) -> dict[str, list[str]]:
    """Catalogue features naming an element this delta removed, mapped to what each lost — FR-030."""
    removed = {e.path for e in delta.removed}
    return {
        f.id: lost
        for f in catalogue.features()
        if (lost := sorted(set(f.components) & removed))
    }


def undeclared_hops(catalogue, head_ws: dict) -> dict[str, list[str]]:
    """Catalogue hops this snapshot does not declare, mapped to the annotation each wants — FR-039."""
    declared = relationship_index(head_ws)
    out: dict[str, list[str]] = {}
    for feature in catalogue.features():
        for path_number, path in enumerate(feature.paths, start=1):
            for ordinal, step in enumerate(path.steps, start=1):
                if step.kind != "hop":
                    continue
                source, dest = (step.to, step.from_) if step.reversed_ else (step.from_, step.to)
                if (source, dest) not in declared:
                    out.setdefault(feature.id, []).append(
                        f"path {path_number} step {ordinal} hops {source} → {dest}: "
                        f"annotate `uses: {dest}` on {source}"
                    )
    return out


def render_undeclared_hops(undeclared: dict[str, list[str]]) -> str:
    """Render the proposed annotations. Reports only — nothing here writes or repairs (FR-031b)."""
    if not undeclared:
        return ""
    lines = [
        "## Hops the model does not declare",
        "",
        f"{len(undeclared)} feature(s) read a relationship the annotations do not carry.",
        "",
    ]
    for feature_id, hops in sorted(undeclared.items()):
        lines += [f"- {feature_id}", *(f"  - {hop}" for hop in hops)]
    return "\n".join(lines)


def render_broken_features(broken: dict[str, list[str]]) -> str:
    """Render the broken verdict. Reports only — nothing here writes or repairs (FR-031b)."""
    if not broken:
        return "## Features\n\nNo feature lost a component."
    lines = ["## Broken features", "", f"{len(broken)} feature(s) name a component the model no longer declares.", ""]
    for feature_id, lost in sorted(broken.items()):
        lines.append(f"- {feature_id} lost {', '.join(lost)}")
    return "\n".join(lines)
