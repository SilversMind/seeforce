"""
@c3:component
name: Feature Catalogue
container: Annotation Parser
technology: Python
description: |
  - Loads, validates and saves the feature catalogue
  - Reads each feature's ordered path, numbering every step by its position
  - Names every hop a committed catalogue takes that the current annotations no longer declare
  - Resolves each element a feature names against a workspace snapshot
  - Refuses a catalogue with an unknown version or an unresolved element
  - Flags a feature reaching externals it has no business reaching
  - Merges regenerations without touching human-reviewed features
short_desc: Loads and validates the feature catalogue against a workspace snapshot
uses:
- Delta Reporter:
  - "flattens a workspace snapshot into the element paths the catalogue resolves against"
  - "indexes the relationships the snapshot declares, so a hop must match one"
  short_desc: "flattens the snapshot into paths and declared relations"
"""

"""
@lexicon
term: hop
definition: One step of a feature's path that moves from one component to another, which the workspace must already declare as a relationship in that direction.
"""
import json
from dataclasses import asdict, dataclass, field
from itertools import pairwise

from .delta import flatten, relationship_index
from .exceptions import C4ValidationError

VERSION = 1
KINDS = ("capability", "prerequisite")
REQUIRED_FEATURE_FIELDS = ("id", "name", "intent", "kind", "components")
# A name joining two intentions is a bag, not a feature — FR-006.
CONJUNCTIONS = (" and ", " or ", " & ", " + ", ",", "/")

STEP_KINDS = ("hop", "action")
# Per kind: the keys it requires, then the ones it may carry. Anything else is a load failure.
STEP_REQUIRED = {"hop": ("from", "to", "carries"), "action": ("at",)}
STEP_OPTIONAL = {"hop": ("reversed", "comes_back"), "action": ()}
STEP_COMMON = ("kind", "description", "source_locations")


@dataclass
class Step:
    """One hop along a declared relationship, or one action inside a component. Numbered by its index."""
    kind: str
    description: str
    source_locations: list[str]
    from_: str | None = None
    to: str | None = None
    at: str | None = None
    reversed_: bool = False
    carries: str | None = None
    comes_back: str | None = None


@dataclass
class Path:
    """One ordered, linear reading of a feature, from the component that receives the trigger."""
    trigger: str
    steps: list[Step] = field(default_factory=list)


@dataclass
class Feature:
    """One intention the repo serves, naming the model elements it touches."""
    id: str
    name: str
    intent: str
    kind: str
    components: list[str]
    reviewed_at: str | None = None
    entry_points: list[str] = field(default_factory=list)
    paths: list[Path] = field(default_factory=list)

    @property
    def reviewed(self) -> bool:
        return bool(self.reviewed_at)


@dataclass
class Category:
    """A free-text grouping carrying a name only."""
    name: str
    features: list[Feature] = field(default_factory=list)


@dataclass
class Catalogue:
    version: int
    generated_at: str
    categories: list[Category] = field(default_factory=list)

    def features(self) -> list[Feature]:
        return [f for c in self.categories for f in c.features]


def element_index(workspace: dict) -> dict[str, str]:
    """Map every element path to its id, reusing the comparison's own vocabulary (FR-033)."""
    index: dict[str, str] = {}
    for element in flatten(workspace):
        if element.path in index:
            # Not widened: a wider key would change an already-merged comparison's output,
            # NOTE: and silently intersecting on an ambiguous one is the false negative SC-008 forbids.
            raise C4ValidationError(
                f"two model elements share the path {element.path!r} "
                f"(ids {index[element.path]!r} and {element.id!r}) — "
                "the catalogue cannot tell them apart, so it refuses to load"
            )
        index[element.path] = element.id
    return index


def _require(raw: dict, keys: tuple[str, ...], what: str) -> None:
    missing = [k for k in keys if raw.get(k) is None]
    if missing:
        raise C4ValidationError(f"{what} is missing required field(s): {', '.join(missing)}")


def _step(
    raw: dict, where: str, index: dict[str, str], relationships: dict[tuple[str, str], object]
) -> Step:
    """Validate one step against its kind, the model's elements and the relationships it declares."""
    if not isinstance(raw, dict):
        raise C4ValidationError(f"{where} must be a JSON object, got {type(raw).__name__}")
    kind = raw.get("kind")
    if kind not in STEP_KINDS:
        raise C4ValidationError(
            f"{where} has kind {kind!r} — expected one of {', '.join(STEP_KINDS)}"
        )

    known = {*STEP_COMMON, *STEP_REQUIRED[kind], *STEP_OPTIONAL[kind]}
    every = {*STEP_COMMON, *(k for d in (STEP_REQUIRED, STEP_OPTIONAL) for ks in d.values() for k in ks)}
    if forbidden := sorted((set(raw) & every) - known):
        raise C4ValidationError(
            f"{where} is an {kind} but carries {', '.join(repr(k) for k in forbidden)}, "
            f"which only a {'hop' if kind == 'action' else 'action'} may carry"
        )
    if unknown := sorted(set(raw) - every):
        raise C4ValidationError(
            f"{where} carries unknown key(s) {', '.join(repr(k) for k in unknown)} — "
            "a key the reader ignores is a step nobody is told about"
        )
    _require(raw, (*STEP_COMMON, *STEP_REQUIRED[kind]), where)

    if not str(raw["description"]).strip():
        raise C4ValidationError(f"{where} has an empty description — every step reads on its own")
    locations = raw["source_locations"]
    if not isinstance(locations, list) or not locations:
        raise C4ValidationError(f"{where} has no source_locations — a step names the code it reads")

    named = [raw[k] for k in STEP_REQUIRED[kind] if k in ("from", "to", "at")]
    if unresolved := [n for n in named if n not in index]:
        raise C4ValidationError(
            f"{where} names {', '.join(repr(n) for n in unresolved)}, "
            "which resolve(s) to no model element — regenerate the catalogue against the current model"
        )
    if kind == "hop":
        source, dest = raw["from"], raw["to"]
        declared = (dest, source) if raw.get("reversed") else (source, dest)
        if declared not in relationships:
            raise C4ValidationError(
                f"{where} hops {source!r} → {dest!r}, which the model does not declare — "
                f"annotate the relationship {declared[0]!r} → {declared[1]!r} first"
            )
    return Step(
        kind=kind,
        description=raw["description"],
        source_locations=list(locations),
        from_=raw.get("from"),
        to=raw.get("to"),
        at=raw.get("at"),
        reversed_=bool(raw.get("reversed")),
        carries=raw.get("carries"),
        comes_back=raw.get("comes_back"),
    )


def _path(
    raw: dict, where: str, index: dict[str, str], relationships: dict[tuple[str, str], object]
) -> Path:
    if not isinstance(raw, dict):
        raise C4ValidationError(f"{where} must be a JSON object, got {type(raw).__name__}")
    if not str(raw.get("trigger") or "").strip():
        raise C4ValidationError(f"{where} has no trigger — a path names the action that starts it")
    steps = raw.get("steps")
    if not isinstance(steps, list) or not steps:
        raise C4ValidationError(f"{where} has no steps — an empty path is a load failure, not a path")

    # The ordinal a reader sees is this index plus one; nothing stores or reads an order key.
    parsed = [_step(s, f"{where} step {i + 1}", index, relationships) for i, s in enumerate(steps)]
    for i, (before, after) in enumerate(pairwise(parsed)):
        if before.kind == after.kind == "action" and before.at == after.at:
            raise C4ValidationError(
                f"{where} step {i + 2} is a second action at {after.at!r} — "
                "two actions in one component belong on the view below it"
            )
    return Path(trigger=raw["trigger"], steps=parsed)


def _agree(feature_id: str, components: list[str], paths: list[Path]) -> None:
    """A traced feature's components are exactly the elements its steps touch, so a disagreement names a hole."""
    # NOTE: the two lists are written independently, so one holding a name the other lacks is the cheapest tell that a step is missing.
    touched = {e for path in paths for s in path.steps for e in (s.from_, s.to, s.at) if e}
    if untouched := sorted(set(components) - touched):
        raise C4ValidationError(
            f"feature {feature_id!r} lists {', '.join(repr(c) for c in untouched)} in components, "
            "which no step touches — drop it, or trace the step that uses it"
        )
    if unlisted := sorted(touched - set(components)):
        raise C4ValidationError(
            f"feature {feature_id!r} steps touch {', '.join(repr(c) for c in unlisted)}, "
            "which components does not list — add it, components is the set of the path's endpoints"
        )


def _feature(
    raw: dict, index: dict[str, str], relationships: dict[tuple[str, str], object]
) -> Feature:
    if not isinstance(raw, dict):
        raise C4ValidationError(f"a feature must be a JSON object, got {type(raw).__name__}")
    _require(raw, REQUIRED_FEATURE_FIELDS, f"feature {raw.get('id') or '<no id>'!r}")

    if raw["kind"] not in KINDS:
        raise C4ValidationError(
            f"feature {raw['id']!r} has kind {raw['kind']!r} — expected one of {', '.join(KINDS)}"
        )
    components = raw["components"]
    if not isinstance(components, list) or not components:
        raise C4ValidationError(
            f"feature {raw['id']!r} has an empty components list — a feature names at least one element"
        )
    unresolved = [c for c in components if c not in index]
    if unresolved:
        raise C4ValidationError(
            f"feature {raw['id']!r} names {', '.join(repr(c) for c in unresolved)}, "
            "which resolve(s) to no model element — regenerate the catalogue against the current model"
        )
    paths = [
        _path(p, f"feature {raw['id']!r} path {i + 1}", index, relationships)
        for i, p in enumerate(raw.get("paths") or [])
    ]
    if paths:
        _agree(raw["id"], components, paths)
    return Feature(
        id=raw["id"],
        name=raw["name"],
        intent=raw["intent"],
        kind=raw["kind"],
        components=list(components),
        reviewed_at=raw.get("reviewed_at"),
        entry_points=list(raw.get("entry_points") or []),
        paths=paths,
    )


def load_catalogue(raw: dict, workspace: dict) -> Catalogue:
    """Parse and fully validate a catalogue against a workspace, or raise. Never loads partially."""
    if not isinstance(raw, dict):
        raise C4ValidationError(f"catalogue must be a JSON object, got {type(raw).__name__}")
    if raw.get("version") != VERSION:
        raise C4ValidationError(
            f"catalogue version {raw.get('version')!r} is not supported (this reader knows {VERSION}) "
            "— refusing to guess at an unknown schema"
        )
    _require(raw, ("generated_at", "categories"), "catalogue")

    index = element_index(workspace)
    relationships = relationship_index(workspace)
    categories: list[Category] = []
    seen_categories: set[str] = set()
    seen_features: set[str] = set()

    for raw_category in raw["categories"]:
        name = (raw_category or {}).get("name")
        if not name:
            raise C4ValidationError("a category is missing required field(s): name")
        if name in seen_categories:
            raise C4ValidationError(f"category name {name!r} is duplicated")
        seen_categories.add(name)

        features = []
        for raw_feature in raw_category.get("features") or []:
            feature = _feature(raw_feature, index, relationships)
            if feature.id in seen_features:
                raise C4ValidationError(f"feature id {feature.id!r} is duplicated")
            seen_features.add(feature.id)
            features.append(feature)
        categories.append(Category(name=name, features=features))

    return Catalogue(version=raw["version"], generated_at=raw["generated_at"], categories=categories)


def _step_json(step: Step) -> dict:
    """The step as it is written: JSON names, and only the keys its kind carries."""
    # ponytail: `reversed: false` written out explicitly comes back omitted, revisit if a reviewer wants it kept.
    out: dict = {"kind": step.kind}
    if step.kind == "hop":
        out["from"], out["to"] = step.from_, step.to
        if step.reversed_:
            out["reversed"] = True
        out["carries"] = step.carries
        if step.comes_back is not None:
            out["comes_back"] = step.comes_back
    else:
        out["at"] = step.at
    out["description"] = step.description
    out["source_locations"] = list(step.source_locations)
    return out


def dump_catalogue(catalogue: Catalogue) -> str:
    """Serialise a catalogue back to the on-disk JSON."""
    raw = asdict(catalogue)
    for category, raw_category in zip(catalogue.categories, raw["categories"]):
        for feature, raw_feature in zip(category.features, raw_category["features"]):
            raw_feature["paths"] = [
                {"trigger": p.trigger, "steps": [_step_json(s) for s in p.steps]}
                for p in feature.paths
            ]
    return json.dumps(raw, indent=2, ensure_ascii=False) + "\n"


EXTERNAL_REACH_LIMIT = 3
HUB_EXTERNAL_SHARE = 0.5


def _externals_reached(workspace: dict) -> dict[str, list[str]]:
    """Map each component path to the external systems it reaches, so a feature can be read for what it touches."""
    systems = workspace.get("model", {}).get("softwareSystems", [])
    external = {s["id"]: s["name"] for s in systems if "External" in s.get("tags", "")}
    reached: dict[str, list[str]] = {}
    for system in systems:
        for container in system.get("containers", []):
            for component in container.get("components", []):
                names = [
                    external[rel["destinationId"]]
                    for rel in component.get("relationships", [])
                    if rel.get("destinationId") in external
                ]
                if names:
                    reached[f"{component['name']} ({container['name']})"] = names
    return reached


def _external_reach_flags(catalogue: Catalogue, workspace: dict) -> list[str]:
    """Flag a feature that reaches externals it has no business reaching — the sign of a component doing two jobs."""
    # NOTE: a component lends its edges to every feature naming it, so an over-coarse one shows up here, not in the scan.
    reached = _externals_reached(workspace)
    if not reached:
        return []
    flags: list[str] = []
    per_external: dict[str, int] = {}
    features = catalogue.features()
    for feature in features:
        touched = sorted({e for path in feature.components for e in reached.get(path, [])})
        for name in touched:
            per_external[name] = per_external.get(name, 0) + 1
        if len(touched) > EXTERNAL_REACH_LIMIT:
            flags.append(
                f"{feature.id}: reaches {len(touched)} external systems "
                f"({', '.join(touched)}) — is one of its components doing two jobs?"
            )
    for name, count in sorted(per_external.items()):
        if features and count / len(features) > HUB_EXTERNAL_SHARE:
            flags.append(
                f"external {name!r} is reached by {count} of {len(features)} features — "
                "the component in between is probably a hub that wants splitting"
            )
    return flags


def review_flags(
    catalogue: Catalogue, entry_points: list[str], workspace: dict | None = None
) -> list[str]:
    """Advisory findings a human should look at. None of these blocks a load."""
    known = set(entry_points)
    flags: list[str] = _external_reach_flags(catalogue, workspace) if workspace else []
    for category in catalogue.categories:
        for feature in category.features:
            lowered = f" {feature.name.lower()} "
            if any(c in lowered for c in CONJUNCTIONS):
                flags.append(
                    f"{feature.id}: name {feature.name!r} contains a conjunction — "
                    "two intentions in one feature?"
                )
            if feature.name == category.name:
                flags.append(
                    f"{feature.id}: name {feature.name!r} equals its category name — "
                    "the grouping probably found a bag, not a feature"
                )
            if not feature.entry_points:
                flags.append(f"{feature.id}: claims no entry point")
            else:
                gone = [e for e in feature.entry_points if e not in known]
                if gone:
                    flags.append(
                        f"{feature.id}: claims entry point(s) {', '.join(repr(e) for e in gone)} "
                        "that discovery no longer finds"
                    )
    return flags


def undeclared_hops(catalogue, workspace: dict) -> dict[str, list[str]]:
    """Every hop the catalogue takes that this workspace does not declare, each with the `uses:` line that would fix it."""
    declared = relationship_index(workspace)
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
