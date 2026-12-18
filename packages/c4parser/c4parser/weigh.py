"""
@c3:component
name: Workspace Weigher
container: Annotation Parser
description: |
  - Charges each file's size to the component annotated inside it, or to the closest annotated folder above it
  - Sums a container's size from its own files plus its components', and a system's from its containers'
  - Writes each total onto the element as loc, the number the map reads to decide how big to draw it
short_desc: Turns a file-size list into the size of every element on the map
"""


def _parent(path: str) -> str:
    return path.rsplit("/", 1)[0] if "/" in path else ""


def _owner_index(workspace: dict) -> tuple[dict, dict, dict, dict]:
    comp_by, cont_by, comp_dir, cont_dir = {}, {}, {}, {}
    for system in workspace.get("model", {}).get("softwareSystems", []):
        for container in system.get("containers", []):
            for comp in container.get("components", []):
                if path := comp.get("source_file"):
                    comp_by.setdefault(path, []).append(comp["id"])
                    comp_dir.setdefault(_parent(path), []).append(comp["id"])
            if path := container.get("source_file"):
                cont_by.setdefault(path, []).append(container["id"])
                cont_dir.setdefault(_parent(path), []).append(container["id"])
    return comp_by, cont_by, comp_dir, cont_dir


def weigh_workspace(workspace: dict, sizes: dict[str, float]) -> dict[str, float]:
    """Weight per element id, from a path-to-size map: lines from a scan, or bytes from a repository listing."""
    comp_by, cont_by, comp_dir, cont_dir = _owner_index(workspace)
    own: dict[str, float] = {}

    def give(owners: list[str], size: float) -> None:
        # Several elements annotated in one file or folder share its weight evenly.
        for element_id in owners:
            own[element_id] = own.get(element_id, 0) + size / len(owners)

    for path, size in sizes.items():
        if owners := comp_by.get(path) or cont_by.get(path):
            give(owners, size)
            continue
        folder = _parent(path)
        while True:
            if owners := comp_dir.get(folder) or cont_dir.get(folder):
                give(owners, size)
                break
            if not folder:
                break
            folder = _parent(folder)

    weights = dict(own)
    for system in workspace.get("model", {}).get("softwareSystems", []):
        total = 0.0
        for container in system.get("containers", []):
            inner = sum(own.get(c["id"], 0) for c in container.get("components", []))
            weights[container["id"]] = own.get(container["id"], 0) + inner
            total += weights[container["id"]]
        if total:
            weights[system["id"]] = total
    return weights


def apply_weights(workspace: dict, weights: dict[str, float]) -> None:
    """Decorates a workspace in place with the loc each view reads, leaving untouched any element with no weight."""
    for system in workspace.get("model", {}).get("softwareSystems", []):
        for container in system.get("containers", []):
            for comp in container.get("components", []):
                if weight := weights.get(comp["id"]):
                    comp["loc"] = round(weight)
            if weight := weights.get(container["id"]):
                container["loc"] = round(weight)
        if weight := weights.get(system["id"]):
            system["loc"] = round(weight)
