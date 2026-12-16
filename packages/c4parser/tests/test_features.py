import json

import pytest
from c4parser.exceptions import C4ValidationError
from c4parser.features import (
    dump_catalogue,
    load_catalogue,
    review_flags,
)


def _slug(*parts):
    return "-".join(p.lower().replace(" ", "-") for p in parts)


def ws(*components, system="SeeForce", container="SeeForce CLI"):
    return {
        "model": {
            "people": [],
            "softwareSystems": [
                {
                    "name": system,
                    "id": _slug(system),
                    "containers": [
                        {
                            "name": container,
                            "id": _slug(system, container),
                            "components": [
                                {"name": c, "id": _slug(system, container, c)} for c in components
                            ],
                        }
                    ],
                }
            ],
        }
    }


def catalogue(**feature):
    f = {
        "id": "import-a-project",
        "name": "Import a project",
        "intent": "Turn a GitHub repo into a map.",
        "kind": "capability",
        "components": ["Importer (SeeForce CLI)"],
        "reviewed_at": None,
        "entry_points": ["cli:import"],
        "paths": [],
    }
    f.update(feature)
    return {
        "version": 1,
        "generated_at": "2026-11-06T00:00:00Z",
        "categories": [{"name": "Projects", "features": [f]}],
    }


MODEL = ws("Importer")


def test_valid_catalogue_round_trips():
    cat = load_catalogue(catalogue(), MODEL)
    assert cat.version == 1
    assert [c.name for c in cat.categories] == ["Projects"]
    feature = cat.categories[0].features[0]
    assert feature.kind == "capability"
    assert feature.reviewed_at is None
    assert json.loads(dump_catalogue(cat)) == catalogue()


def test_unknown_version_raises():
    for bad in ({**catalogue(), "version": 2}, {k: v for k, v in catalogue().items() if k != "version"}):
        with pytest.raises(C4ValidationError, match="version"):
            load_catalogue(bad, MODEL)


def test_unresolvable_component_raises_naming_it():
    bad = catalogue(components=["Ghost (SeeForce CLI)"])
    with pytest.raises(C4ValidationError, match=r"Ghost \(SeeForce CLI\)"):
        load_catalogue(bad, MODEL)


def test_duplicate_feature_id_raises():
    cat = catalogue()
    cat["categories"][0]["features"].append(dict(cat["categories"][0]["features"][0]))
    with pytest.raises(C4ValidationError, match="import-a-project"):
        load_catalogue(cat, MODEL)


def test_duplicate_category_name_raises():
    cat = catalogue()
    cat["categories"].append({"name": "Projects", "features": []})
    with pytest.raises(C4ValidationError, match="Projects"):
        load_catalogue(cat, MODEL)


def test_empty_components_raises():
    with pytest.raises(C4ValidationError, match="components"):
        load_catalogue(catalogue(components=[]), MODEL)


def test_missing_required_field_raises():
    cat = catalogue()
    del cat["categories"][0]["features"][0]["intent"]
    with pytest.raises(C4ValidationError, match="intent"):
        load_catalogue(cat, MODEL)


def test_single_component_feature_is_valid():
    cat = load_catalogue(catalogue(components=["Importer (SeeForce CLI)"]), MODEL)
    assert cat.categories[0].features[0].components == ["Importer (SeeForce CLI)"]


def test_path_collision_fails_naming_both_elements():
    """Two systems holding same-named containers collide on one key — FR-033a, the SC-008 false negative."""
    model = ws("Importer")
    model["model"]["softwareSystems"].append(
        ws("Importer", system="Other")["model"]["softwareSystems"][0]
    )
    with pytest.raises(C4ValidationError) as exc:
        load_catalogue(catalogue(), model)
    message = str(exc.value)
    assert "Importer (SeeForce CLI)" in message
    assert "seeforce-seeforce-cli-importer" in message
    assert "other-seeforce-cli-importer" in message


def test_review_flags_fire_without_raising():
    cat = load_catalogue(
        catalogue(name="Import and share", entry_points=[]),
        MODEL,
    )
    flags = review_flags(cat, entry_points=[])
    assert any("conjunction" in f for f in flags)
    assert any("entry point" in f for f in flags)


def test_feature_name_equal_to_category_name_is_flagged():
    cat = load_catalogue(catalogue(name="Projects"), MODEL)
    assert any("category" in f for f in review_flags(cat, entry_points=["cli:import"]))


def test_claimed_entry_point_discovery_no_longer_finds_is_flagged():
    cat = load_catalogue(catalogue(), MODEL)
    assert any("cli:import" in f for f in review_flags(cat, entry_points=["cli:other"]))


def test_reviewed_feature_keeps_its_commit():
    cat = load_catalogue(catalogue(reviewed_at="a" * 40), MODEL)
    assert cat.categories[0].features[0].reviewed_at == "a" * 40


def _ws_with_externals(*names, component="Importer"):
    model = ws(component)
    comp = model["model"]["softwareSystems"][0]["containers"][0]["components"][0]
    comp["relationships"] = [{"destinationId": _slug(n), "description": "calls"} for n in names]
    model["model"]["softwareSystems"] += [
        {"name": n, "id": _slug(n), "tags": "Element,Software System,External", "containers": []} for n in names
    ]
    return model


def test_a_feature_reaching_too_many_externals_is_flagged():
    model = _ws_with_externals("GitHub", "Stripe", "S3", "Slack")
    flags = review_flags(load_catalogue(catalogue(), model), entry_points=["cli:import"], workspace=model)
    assert any("reaches 4 external systems" in f for f in flags)


def test_an_external_most_features_reach_is_flagged_as_a_hub():
    model = _ws_with_externals("GitHub")
    flags = review_flags(load_catalogue(catalogue(), model), entry_points=["cli:import"], workspace=model)
    assert any("'GitHub' is reached by 1 of 1 features" in f for f in flags)


def test_a_feature_touching_no_external_is_not_flagged():
    flags = review_flags(load_catalogue(catalogue(), MODEL), entry_points=["cli:import"], workspace=MODEL)
    assert not any("external" in f for f in flags)


def traced_ws():
    """A workspace with two components and one declared relationship, for the path tests."""
    workspace = ws("Importer", "Token Manager")
    components = workspace["model"]["softwareSystems"][0]["containers"][0]["components"]
    components[0]["relationships"] = [
        {"destinationId": components[1]["id"], "description": "asks for an installation token"}
    ]
    return workspace


TRACED = traced_ws()
IMPORTER = "Importer (SeeForce CLI)"
TOKENS = "Token Manager (SeeForce CLI)"


def hop(**over):
    step = {
        "kind": "hop",
        "from": IMPORTER,
        "to": TOKENS,
        "carries": "the installation id",
        "description": "Exchanges the installation for a token.",
        "source_locations": ["cli/seeforce_cli/commands/import.py:12"],
    }
    step.update(over)
    return step


def action(**over):
    step = {
        "kind": "action",
        "at": IMPORTER,
        "description": "Rejects a URL that is not a repository.",
        "source_locations": ["cli/seeforce_cli/commands/import.py:4"],
    }
    step.update(over)
    return step


def traced(*steps, trigger="A developer submits the import form."):
    """A catalogue whose one feature names both components and carries one path."""
    return catalogue(
        components=[IMPORTER, TOKENS],
        paths=[{"trigger": trigger, "steps": list(steps or (action(), hop()))}],
    )


def _load(raw):
    return load_catalogue(raw, TRACED)


def _path_of(raw):
    return _load(raw).categories[0].features[0].paths[0]


def test_a_valid_path_loads_in_order():
    path = _path_of(traced())
    assert path.trigger == "A developer submits the import form."
    assert [s.kind for s in path.steps] == ["action", "hop"]
    assert path.steps[1].from_ == IMPORTER
    assert path.steps[1].carries == "the installation id"


def test_an_untraced_feature_still_loads():
    assert _load(catalogue()).categories[0].features[0].paths == []


def test_a_traced_catalogue_round_trips():
    raw = traced(action(), hop(comes_back="a short-lived token"))
    assert json.loads(dump_catalogue(_load(raw))) == raw


def test_a_path_without_a_trigger_raises_naming_the_feature():
    raw = traced()
    del raw["categories"][0]["features"][0]["paths"][0]["trigger"]
    with pytest.raises(C4ValidationError, match="'import-a-project' path 1 has no trigger"):
        _load(raw)


def test_a_path_without_steps_raises():
    raw = traced()
    raw["categories"][0]["features"][0]["paths"][0]["steps"] = []
    with pytest.raises(C4ValidationError, match="path 1 has no steps"):
        _load(raw)


def test_an_unknown_step_kind_raises_naming_the_ordinal():
    with pytest.raises(C4ValidationError, match="path 1 step 1 has kind 'leap'"):
        _load(traced(hop(kind="leap")))


def test_a_field_the_kind_forbids_raises_naming_the_ordinal():
    with pytest.raises(C4ValidationError, match="path 1 step 1 is an action but carries 'carries'"):
        _load(traced(action(carries="a token")))
    with pytest.raises(C4ValidationError, match="path 1 step 1 is an hop but carries 'at'"):
        _load(traced(hop(at=IMPORTER)))


def test_a_field_the_kind_requires_missing_raises_naming_the_ordinal():
    raw = hop()
    del raw["carries"]
    with pytest.raises(C4ValidationError, match="path 1 step 1 is missing required field"):
        _load(traced(raw))


def test_an_unknown_key_inside_a_step_raises():
    with pytest.raises(C4ValidationError, match="path 1 step 1 carries unknown key\\(s\\) 'order'"):
        _load(traced(hop(order=1)))


def test_a_step_naming_no_model_element_raises():
    with pytest.raises(C4ValidationError, match="path 1 step 2 names 'Ghost \\(SeeForce CLI\\)'"):
        _load(traced(action(), hop(to="Ghost (SeeForce CLI)")))


def test_a_hop_the_model_does_not_declare_raises_naming_both_endpoints():
    with pytest.raises(C4ValidationError, match="annotate the relationship .*Token Manager.*Importer"):
        _load(traced({**hop(), "from": TOKENS, "to": IMPORTER}))


def test_a_reversed_hop_loads_only_against_the_declared_direction():
    reverse = {"kind": "hop", "from": TOKENS, "to": IMPORTER, "reversed": True,
               "carries": "the token", "description": "Hands the token back.",
               "source_locations": ["cli/seeforce_cli/commands/import.py:20"]}
    assert _path_of(traced(reverse)).steps[0].reversed_ is True
    with pytest.raises(C4ValidationError, match="does not declare"):
        _load(traced({**reverse, "from": IMPORTER, "to": TOKENS}))


def test_two_consecutive_actions_at_one_component_raise():
    with pytest.raises(C4ValidationError, match="path 1 step 2 is a second action at 'Importer"):
        _load(traced(action(), action()))


def test_an_empty_description_or_no_source_locations_raises():
    with pytest.raises(C4ValidationError, match="path 1 step 1 has an empty description"):
        _load(traced(hop(description="  ")))
    with pytest.raises(C4ValidationError, match="path 1 step 1 has no source_locations"):
        _load(traced(hop(source_locations=[])))


def test_an_order_key_is_never_consulted():
    assert "order" not in dump_catalogue(_load(traced()))


def _components(raw, names):
    raw["categories"][0]["features"][0]["components"] = names
    return raw


def test_a_component_no_step_touches_is_reported():
    with pytest.raises(C4ValidationError, match="which no step touches"):
        _load(_components(traced(action()), [IMPORTER, TOKENS]))


def test_a_component_the_steps_touch_but_components_omits_is_reported():
    with pytest.raises(C4ValidationError, match="which components does not list"):
        _load(_components(traced(), [IMPORTER]))


def test_a_hop_the_snapshot_does_not_declare_is_reported_as_an_annotation():
    from c4parser.features import (
        Catalogue,
        Category,
        Feature,
        Path,
        Step,
        render_undeclared_hops,
        undeclared_hops,
    )

    feature = Feature(
        id="import-a-project",
        name="Import a project",
        intent="Turn a repo into a map.",
        kind="capability",
        components=["Importer (CLI)", "Tokens (CLI)"],
        paths=[Path(trigger="A developer imports.", steps=[
            Step(kind="hop", description="Asks for a token.",
                 source_locations=["cli/import.py:1"], from_="Importer (CLI)",
                 to="Tokens (CLI)", carries="the installation id"),
        ])],
    )
    catalogue = Catalogue(version=1, generated_at="2026-12-15T00:00:00Z",
                          categories=[Category(name="Projects", features=[feature])])
    empty = {"model": {"softwareSystems": []}}

    found = undeclared_hops(catalogue, empty)
    assert found == {"import-a-project": [
        "path 1 step 1 hops Importer (CLI) → Tokens (CLI): annotate `uses: Tokens (CLI)` on Importer (CLI)"
    ]}
    assert "annotate `uses:" in render_undeclared_hops(found)
    assert render_undeclared_hops({}) == ""
