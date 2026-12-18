"""A linked project is weighed from its repository, never from a committed count."""
# Sizes below are bytes, picked as multiples of _BYTES_PER_LINE so every expectation reads as the line count it becomes.
from unittest.mock import MagicMock

from apps.graph.weights import apply_project_weights, repository_weights
from django.core.cache import cache
from django.test import TestCase

SHA = "a" * 40
WS = {"model": {"softwareSystems": [{"id": "s", "name": "S", "containers": [{
    "id": "s-api", "name": "API", "source_file": "api/main.py", "components": [
        {"id": "s-api-order", "name": "Order", "source_file": "api/order.py"},
    ],
}]}]}}


def _resp(status_code=200, payload=None, text=""):
    mock = MagicMock()
    mock.ok = 200 <= status_code < 300
    mock.status_code = status_code
    mock.json.return_value = payload
    mock.text = text
    return mock


def _getter(*responses):
    calls = []

    def get(url, token, accept=None):
        calls.append(url)
        return responses[len(calls) - 1]
    return get, calls


def _no_ignore():
    """A repository with no .c4ignore: 404 to the credentialled read, then to the anonymous retry."""
    return _resp(404), _resp(404)


def _tree(*paths):
    return {"truncated": False, "tree": [{"path": p, "type": "blob", "size": n} for p, n in paths]}


class RepositoryWeightsTest(TestCase):
    def setUp(self):
        cache.clear()

    def test_weights_come_from_the_blob_sizes_of_the_files_a_scan_would_read(self):
        get, calls = _getter(_resp(200, _tree(("api/main.py", 4400), ("api/order.py", 17600))), *_no_ignore())
        weights = repository_weights(get, "tok", "acme/shop", SHA, WS)
        assert weights == {"s": 500, "s-api": 500, "s-api-order": 400}
        assert "git/trees" in calls[0]

    def test_a_file_the_scan_would_skip_is_not_weighed(self):
        get, _ = _getter(
            _resp(200, _tree(("api/order.py", 17600), ("node_modules/x.js", 9000), ("README.md", 500))),
            *_no_ignore(),
        )
        assert repository_weights(get, "tok", "acme/shop", SHA, WS)["s"] == 400

    def test_the_repositorys_own_c4ignore_is_honoured(self):
        get, _ = _getter(
            _resp(200, _tree(("api/order.py", 17600), ("api/generated/big.py", 9000))),
            _resp(200, text="api/generated/\n"),
        )
        assert repository_weights(get, "tok", "acme/shop", SHA, WS)["s"] == 400

    def test_a_truncated_tree_weighs_nothing_rather_than_part_of_the_repository(self):
        get, _ = _getter(_resp(200, {"truncated": True, "tree": [{"path": "api/order.py", "type": "blob", "size": 1}]}))
        assert repository_weights(get, "tok", "acme/shop", SHA, WS) is None

    def test_a_commit_is_weighed_once_and_then_served_from_the_cache(self):
        get, calls = _getter(_resp(200, _tree(("api/order.py", 17600))), *_no_ignore())
        first = repository_weights(get, "tok", "acme/shop", SHA, WS)
        again = repository_weights(get, "tok", "acme/shop", SHA, WS)
        assert first == again
        assert len(calls) == 3

    def test_a_moving_ref_is_never_cached_because_it_moves(self):
        get, _ = _getter(
            _resp(200, _tree(("api/order.py", 17600))), *_no_ignore(),
            _resp(200, _tree(("api/order.py", 35200))), *_no_ignore(),
        )
        assert repository_weights(get, "tok", "acme/shop", "main", WS)["s"] == 400
        assert repository_weights(get, "tok", "acme/shop", "main", WS)["s"] == 800


class ApplyProjectWeightsTest(TestCase):
    def test_a_project_with_no_weights_leaves_the_workspace_alone(self):
        workspace = {"model": {"softwareSystems": [dict(WS["model"]["softwareSystems"][0])]}}
        apply_project_weights(MagicMock(loc_json=None), workspace)
        assert "loc" not in workspace["model"]["softwareSystems"][0]
