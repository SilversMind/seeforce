# Delta edge retarget Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** An edge whose target moves to an element nested inside its old target reads as one changed edge, not a removal plus an addition.

**Architecture:** `flatten` starts recording each element's parent path. After `diff` computes `edges_added` / `edges_removed`, a pairing pass mirrors the existing `_pair_moves`: a removed and an added edge sharing `source_path`, where one `dest_path` is the parent of the other, become one `EdgeChange` carrying a `dest` `FieldChange`. An unchanged description then yields no field change at all, so the pair leaves the delta and the node loses its badge.

**Tech Stack:** Python 3.12, pytest, no new dependency.

**Spec:** `docs/superpowers/specs/2026-12-05-delta-edge-retarget-design.md`

## Global Constraints

- Branch `fix/delta-edge-retarget`, cut from `origin/main`.
- Comments and docstrings are one line; a second line must start with `NOTE:` (`CLAUDE.md`).
- `packages/c4parser/c4parser/delta.py` is annotated `@c3:component` as `Delta Reporter`; its `description` bullets must keep matching what it does.
- No frontend change. The badge follows from `delta_presenter.py:130` reading fewer edges.
- Run `uv sync --locked --all-packages --all-extras` before the first test run in a fresh worktree, or `seeforce scan` and pytest resolve a stale `c4parser`.

## Review Focus

- A destination outside the workspace (an external system, or the `"?"` fallback in `_edges`) has no parent; the lookup must return nothing rather than raise. Covered in Task 2.
- The move can go the other way — target de-qualified from a component up to its container. Same relation, must pair too. Covered in Task 2.
- Two edges from one source retargeted into the same old target are ambiguous; pairing must refuse and leave both sides reported. Covered in Task 2.
- A pair whose description also changed must report both the `dest` change and the description change, not swallow the description. Covered in Task 3.
- A removed edge with no added twin, and an added edge with no removed twin, must survive the pass untouched. Covered in Task 2.

---

## File Structure

- `packages/c4parser/c4parser/delta.py` — `Element` gains `parent`; `flatten` fills it; a new `_pair_retargets` runs inside `diff`; `_render_field` already handles a `dest` field generically.
- `packages/c4parser/tests/test_delta.py` — all new tests; the module already holds `_ws`, `_el`, `_ws_component`, `_ws_shell`.
- `backend/apps/graph/delta_presenter.py` — reads `EdgeChange.fields` through `_fields`; verify a `dest` row renders and does not break the change list.

---

### Task 1: `flatten` records each element's parent path

**Files:**
- Modify: `packages/c4parser/c4parser/delta.py:25-65`
- Test: `packages/c4parser/tests/test_delta.py`

**Interfaces:**
- Produces: `Element.parent: str` — the container path for a component (`"Backend (Sys)"`), the system name for a container (`"Sys"`), `""` for a system or a person.

- [ ] **Step 1: Write the failing test**

```python
def test_flatten_records_the_parent_path():
    ws = _ws(softwareSystems=[{
        "id": "sys", "name": "Sys",
        "containers": [{
            "id": "cont", "name": "Backend",
            "components": [{"id": "comp", "name": "API"}],
        }],
    }])
    got = {(e.path, e.parent) for e in flatten(ws)}
    assert got == {("Sys", ""), ("Backend (Sys)", "Sys"), ("API (Backend)", "Backend (Sys)")}
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd packages/c4parser && uv run pytest tests/test_delta.py::test_flatten_records_the_parent_path -v`
Expected: FAIL — `Element` has no attribute `parent`.

- [ ] **Step 3: Add `parent: str = ""` to `Element` and pass it from `flatten`**

`_element` takes the parent path as an argument alongside `path`. `COMPARED_FIELDS` is untouched — `parent` is structure, not a compared field, and adding it there would report a container rename twice.

- [ ] **Step 4: Run the module's tests**

Run: `cd packages/c4parser && uv run pytest tests/test_delta.py -v`
Expected: PASS, including the pre-existing `test_flatten_*` tests.

- [ ] **Step 5: Commit**

```bash
git add packages/c4parser/c4parser/delta.py packages/c4parser/tests/test_delta.py
git commit -m "refactor(delta): record each element's parent when flattening"
```

---

### Task 2: Pair a removed and an added edge when the target moved inside

**Files:**
- Modify: `packages/c4parser/c4parser/delta.py:212-255`
- Test: `packages/c4parser/tests/test_delta.py`

**Interfaces:**
- Consumes: `Element.parent` from Task 1.
- Produces: `_pair_retargets(added: list[Edge], removed: list[Edge], parent_of: dict[str, str]) -> tuple[list[EdgeChange], list[Edge], list[Edge]]` — the pairs as `EdgeChange`es keyed on the head's `source_path` / `dest_path`, then the unpaired added and removed edges. `EdgeChange.fields` gains a `FieldChange("dest", before_dest, after_dest)` ahead of the description/short_desc/technology ones.

- [ ] **Step 1: Write the failing tests**

```python
def _ws_edge(dest_id, *, nested=False, description="writes rows", source="API"):
    """One Backend component pointing at either the Database container or its inner component."""
    db_components = [{"id": "db-comp", "name": "Database"}] if nested else []
    return _ws(softwareSystems=[{
        "id": "sys", "name": "Sys",
        "containers": [
            {"id": "cont", "name": "Backend", "components": [
                {"id": "comp", "name": source, "source_file": "api.py",
                 "relationships": [{"destinationId": dest_id, "description": description}]},
            ]},
            {"id": "db", "name": "Database", "components": db_components},
        ],
    }])


def test_an_edge_retargeted_into_the_old_target_is_one_changed_edge():
    delta = diff(_ws_edge("db"), _ws_edge("db-comp", nested=True))
    assert delta.edges_added == [] and delta.edges_removed == []
    assert [(c.source_path, c.dest_path) for c in delta.edges_changed] == [
        ("API (Backend)", "Database (Database)")
    ]
    assert [(f.field, f.before, f.after) for f in delta.edges_changed[0].fields] == [
        ("dest", "Database (Sys)", "Database (Database)")
    ]


def test_a_target_de_qualified_up_to_its_container_pairs_too():
    delta = diff(_ws_edge("db-comp", nested=True), _ws_edge("db"))
    assert delta.edges_added == [] and delta.edges_removed == []
    assert [f.after for f in delta.edges_changed[0].fields] == ["Database (Sys)"]


def test_a_target_outside_the_old_one_stays_a_removal_plus_an_addition():
    base = _ws_edge("db")
    head = _ws_edge("cont")
    assert len(diff(base, head).edges_added) == 1
    assert len(diff(base, head).edges_removed) == 1
    assert diff(base, head).edges_changed == []


def test_an_ambiguous_retarget_is_not_paired():
    """Two edges from one source into the same old target: pairing must refuse."""
    base = _ws(softwareSystems=[{
        "id": "sys", "name": "Sys",
        "containers": [
            {"id": "cont", "name": "Backend", "components": [
                {"id": "a", "name": "A", "source_file": "a.py",
                 "relationships": [{"destinationId": "db", "description": "writes"}]},
                {"id": "b", "name": "B", "source_file": "b.py",
                 "relationships": [{"destinationId": "db", "description": "writes"}]},
            ]},
            {"id": "db", "name": "Database"},
        ],
    }])
    head = json.loads(json.dumps(base))
    head["model"]["softwareSystems"][0]["containers"][1]["components"] = [
        {"id": "x", "name": "Reads"}, {"id": "y", "name": "Writes"},
    ]
    comps = head["model"]["softwareSystems"][0]["containers"][0]["components"]
    comps[0]["relationships"][0]["destinationId"] = "x"
    comps[1]["relationships"][0]["destinationId"] = "y"
    delta = diff(base, head)
    assert len(delta.edges_added) == 2 and len(delta.edges_removed) == 2


def test_an_unknown_destination_has_no_parent_and_does_not_pair():
    base = _ws_edge("db")
    head = _ws_edge("nowhere")
    delta = diff(base, head)
    assert [e.dest_path for e in delta.edges_added] == ["nowhere"]
    assert len(delta.edges_removed) == 1
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `cd packages/c4parser && uv run pytest tests/test_delta.py -k "retarget or ambiguous or de_qualified or unknown_destination" -v`
Expected: FAIL — the retarget cases report an addition and a removal.

- [ ] **Step 3: Implement `_pair_retargets` and call it from `diff`**

Build `parent_of: dict[str, str]` from base and head elements (`path -> parent`, head winning), and pass it in. A removed and an added edge pair when `source_path` is equal and `parent_of.get(added.dest_path) == removed.dest_path` or `parent_of.get(removed.dest_path) == added.dest_path`. Refuse ambiguity exactly as `_pair_moves` does: key the candidates by `(source_path, dest_path)` and keep only the keys holding one edge on each side. Each pair becomes an `EdgeChange` on the head's endpoints, its `fields` starting with the `dest` change and continuing with the description/short_desc/technology comparison already written in `diff`.

- [ ] **Step 4: Run the whole module**

Run: `cd packages/c4parser && uv run pytest tests/test_delta.py -v`
Expected: PASS.

- [ ] **Step 5: Update the `Delta Reporter` annotation**

Add one bullet to the `description` in `packages/c4parser/c4parser/delta.py`: pairs an edge whose target moved into the old target, so a requalification reads as one change. Then run `uv run seeforce scan .` from the repo root and commit the regenerated `.seeforce/workspace.json` — CI's `arch` job diffs it.

- [ ] **Step 6: Commit**

```bash
git add packages/c4parser/c4parser/delta.py packages/c4parser/tests/test_delta.py .seeforce/workspace.json
git commit -m "fix(delta): read an edge retargeted inside its old target as one change"
```

---

### Task 3: The `dest` change renders in the markdown and in the map payload

**Files:**
- Modify: `backend/apps/graph/delta_presenter.py` (only if a `dest` field breaks `_fields` or `_edge_change`)
- Test: `packages/c4parser/tests/test_delta.py`, `backend/tests/graph/test_delta_views.py`

**Interfaces:**
- Consumes: `EdgeChange.fields` carrying a `dest` `FieldChange` from Task 2.

- [ ] **Step 1: Write the failing tests**

```python
def test_markdown_reports_a_retarget_as_one_relationship_row():
    md = render_markdown(diff(_ws_edge("db"), _ws_edge("db-comp", nested=True)))
    assert "0 added, 0 removed, 1 changed" in md
    assert "dest: Database (Sys) → Database (Database)" in md
    assert "− API (Backend)" not in md


def test_a_retarget_that_also_rewrites_the_description_reports_both():
    delta = diff(_ws_edge("db"), _ws_edge("db-comp", nested=True, description="upserts rows"))
    fields = [f.field for f in delta.edges_changed[0].fields]
    assert fields == ["dest", "description"]
```

- [ ] **Step 2: Run them to verify they fail**

Run: `cd packages/c4parser && uv run pytest tests/test_delta.py -k "markdown_reports_a_retarget or rewrites_the_description" -v`
Expected: FAIL on the markdown row before `_render_field` sees a `dest` field.

- [ ] **Step 3: Make them pass**

`_render_field` already formats any short field as `field: before → after`, so this may pass with no production change; if it does, keep the tests as the pin and move on. Change nothing speculatively.

- [ ] **Step 4: Check the map payload end to end**

Run: `cd backend && GITHUB_APP_ID=12345 GITHUB_APP_PRIVATE_KEY_PATH=/tmp/nonexistent.pem uv run pytest tests/graph/test_delta_views.py -v`
Expected: PASS. A `dest` row reaching `_fields` must not raise and must not mark a node the edge no longer touches.

- [ ] **Step 5: Verify against the real case**

Run `uv run seeforce delta origin/main` from a checkout of `feat/component-level-edges` rebased on this branch, or diff its two `workspace.json` snapshots directly.
Expected: the seven components whose only change was `Database` → `Database/Database` no longer appear under `### Relationships`, and the header count drops from `34 added, 18 removed` by the number of pairs found.

- [ ] **Step 6: Commit**

```bash
git add packages/c4parser/tests/test_delta.py backend/apps/graph/delta_presenter.py
git commit -m "test(delta): pin how a retargeted edge renders"
```
