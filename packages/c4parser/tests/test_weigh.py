"""Weights come from a path-to-size map, whatever produced the sizes."""
from c4parser.weigh import apply_weights, weigh_workspace


def _ws() -> dict:
    return {"model": {"softwareSystems": [{
        "id": "s", "name": "S", "containers": [{
            "id": "s-c", "name": "C", "source_file": "cont.py", "components": [
                {"id": "s-c-alpha", "name": "Alpha", "source_file": "a/alpha.py"},
                {"id": "s-c-beta", "name": "Beta", "source_file": "b/shared.py"},
                {"id": "s-c-gamma", "name": "Gamma", "source_file": "b/shared.py"},
            ],
        }],
    }]}}


SIZES = {
    "cont.py": 10,        # the container's own file
    "a/alpha.py": 20,     # a component's own file
    "a/helper.py": 30,    # same folder as Alpha
    "a/deep/more.py": 40,  # below Alpha's folder
    "b/shared.py": 50,    # two components declared in it
    "lib/util.py": 60,    # no element nearer than the container's folder
}


def test_a_file_goes_to_the_component_annotated_nearest_to_it():
    w = weigh_workspace(_ws(), SIZES)
    assert w["s-c-alpha"] == 20 + 30 + 40


def test_components_sharing_a_file_split_it_evenly():
    w = weigh_workspace(_ws(), SIZES)
    assert w["s-c-beta"] == 25
    assert w["s-c-gamma"] == 25


def test_a_container_carries_its_own_files_plus_its_components():
    w = weigh_workspace(_ws(), SIZES)
    # 10 of its own, 60 from lib/util.py which only the root folder claims, 90 + 50 from the components.
    assert w["s-c"] == 10 + 60 + 90 + 50


def test_a_system_is_the_sum_of_its_containers():
    w = weigh_workspace(_ws(), SIZES)
    assert w["s"] == w["s-c"]


def test_bytes_and_lines_are_the_same_computation():
    lines = weigh_workspace(_ws(), SIZES)
    scaled = weigh_workspace(_ws(), {p: n * 40 for p, n in SIZES.items()})
    assert {k: v * 40 for k, v in lines.items()} == scaled


def test_apply_weights_writes_the_loc_the_views_read():
    ws = _ws()
    apply_weights(ws, weigh_workspace(ws, SIZES))
    system = ws["model"]["softwareSystems"][0]
    container = system["containers"][0]
    assert system["loc"] == 210
    assert container["loc"] == 210
    assert {c["name"]: c["loc"] for c in container["components"]} == {"Alpha": 90, "Beta": 25, "Gamma": 25}


def test_an_element_with_no_weight_keeps_no_loc():
    ws = _ws()
    apply_weights(ws, {})
    assert "loc" not in ws["model"]["softwareSystems"][0]
