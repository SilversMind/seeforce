from unittest.mock import MagicMock, patch

from apps.graph.models import ProjectMap
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase

User = get_user_model()

PULL = {
    "number": 42, "title": "Split the lexicon out",
    "head": {"ref": "feat/lexicon", "sha": "head1"},
    "base": {"ref": "main", "sha": "base1"},
}
# The single-pull-request read carries the state the listing implies.
OPEN_PULL = {**PULL, "state": "open"}


def _ws(components):
    return {
        "name": "Shop",
        "model": {"people": [], "softwareSystems": [{
            "id": "shop", "name": "Shop", "description": "", "tags": "Element,Software System",
            "relationships": [], "containers": [{
                "id": "shop-api", "name": "API", "technology": "Django", "description": "",
                "tags": "Element,Container", "relationships": [], "components": components,
            }],
        }]},
    }


def _component(name, cid):
    return {"id": cid, "name": name, "technology": "Python", "description": "",
            "tags": "Element,Component", "source_file": f"{cid}.py", "relationships": []}


BASE_WS = _ws([_component("Order", "shop-api-order")])
HEAD_WS = _ws([_component("Order", "shop-api-order"), _component("Audit", "shop-api-audit")])


def _resp(status_code=200, payload=None):
    mock = MagicMock()
    mock.ok = 200 <= status_code < 300
    mock.status_code = status_code
    mock.json.return_value = payload
    return mock


class DeltaViewTest(TestCase):
    def setUp(self):
        cache.clear()
        self.user = User.objects.create_user(username="reviewer", password="pass")
        self.pm = ProjectMap.objects.create(
            name="Shop", source_json=HEAD_WS, owner=self.user, github_repo="acme/shop",
            github_branch="main",
        )
        self.client.force_login(self.user)

    def _patch(self, pulls, *baselines):
        """Patch the token mint and both bound copies of the GitHub transport.

        NOTE: the pulls call goes through the name delta.py bound at import; the baseline reads go through github_import's own module global.
        """
        token = patch("apps.graph.views.delta._github_token", return_value="tok")
        listing = patch("apps.graph.views.delta._get_contents", return_value=pulls)
        reads = patch("apps.graph.views.github_import._get_contents", side_effect=list(baselines) or None)
        return token, listing, reads

    def test_open_pull_requests_are_listed_with_both_commits(self):
        token, listing, reads = self._patch(_resp(200, [PULL]))
        with token, listing, reads:
            res = self.client.get(f"/api/graph/{self.pm.id}/pulls/")
        assert res.status_code == 200
        assert res.json() == [{
            "number": 42, "title": "Split the lexicon out", "head_ref": "feat/lexicon",
            "base_ref": "main", "head_sha": "head1", "base_sha": "base1",
        }]

    def test_no_open_pull_request_is_an_empty_list_not_an_error(self):
        token, listing, reads = self._patch(_resp(200, []))
        with token, listing, reads:
            res = self.client.get(f"/api/graph/{self.pm.id}/pulls/")
        assert res.status_code == 200
        assert res.json() == []

    def test_a_requester_without_repository_access_is_refused(self):
        token, listing, reads = self._patch(_resp(403), _resp(403))
        with token, listing, reads:
            res = self.client.get(f"/api/graph/{self.pm.id}/pulls/")
        assert res.status_code == 403
        assert "access" in res.json()["error"]

    def test_an_anonymous_visitor_gets_no_comparison(self):
        self.client.logout()
        for url in (f"/api/graph/{self.pm.id}/pulls/",
                    f"/api/graph/{self.pm.id}/delta/view/C2/?pr=42"):
            assert self.client.get(url).status_code == 401

    def test_a_project_with_no_repository_link_says_so(self):
        self.pm.github_repo = ""
        self.pm.save(update_fields=["github_repo"])
        res = self.client.get(f"/api/graph/{self.pm.id}/pulls/")
        assert res.status_code == 400
        assert "not linked" in res.json()["error"]

    def test_the_delta_view_returns_the_decorated_head_map(self):
        token, listing, reads = self._patch(_resp(200, OPEN_PULL), _resp(200, BASE_WS), _resp(200, HEAD_WS))
        with token, listing, reads:
            res = self.client.get(f"/api/graph/{self.pm.id}/delta/view/C3/?pr=42&container=shop-api")
        assert res.status_code == 200
        body = res.json()
        assert body["comparison"]["base_sha"] == "base1"
        assert body["summary"]["added"] == 1
        states = {n["id"]: n["data"]["delta"]["state"] for n in body["nodes"]}
        assert states == {"shop-api-order": "unchanged", "shop-api-audit": "added"}

    def test_a_missing_pr_number_is_refused(self):
        res = self.client.get(f"/api/graph/{self.pm.id}/delta/view/C2/")
        assert res.status_code == 400
        assert "pr=" in res.json()["error"]

    def test_a_pull_request_that_is_no_longer_open_cannot_be_compared(self):
        token, listing, reads = self._patch(_resp(200, {**PULL, "state": "closed"}))
        with token, listing, reads:
            res = self.client.get(f"/api/graph/{self.pm.id}/delta/view/C2/?pr=42")
        assert res.status_code == 409
        assert res.json()["missing"] is None

    def test_a_pull_request_github_cannot_find_is_treated_as_gone(self):
        token, listing, reads = self._patch(_resp(404), _resp(404))
        with token, listing, reads:
            res = self.client.get(f"/api/graph/{self.pm.id}/delta/view/C2/?pr=42")
        assert res.status_code == 409
        assert res.json()["missing"] is None

    def test_the_delta_view_reads_only_the_pull_request_it_was_asked_for(self):
        token, listing, reads = self._patch(_resp(200, OPEN_PULL), _resp(200, BASE_WS), _resp(200, HEAD_WS))
        with token, listing as listed, reads:
            self.client.get(f"/api/graph/{self.pm.id}/delta/view/C2/?pr=42")
        assert [c.args[0] for c in listed.call_args_list] == [
            "https://api.github.com/repos/acme/shop/pulls/42",
            "https://api.github.com/repos/acme/shop/compare/base1...head1",
            # Each side is weighed from its own commit's tree, since no weight is committed (docs/adr/0004).
            "https://api.github.com/repos/acme/shop/git/trees/base1?recursive=1",
            "https://api.github.com/repos/acme/shop/git/trees/head1?recursive=1",
        ]

    def test_the_comparison_starts_at_the_merge_base_not_the_moved_base_tip(self):
        compared = _resp(200, {"merge_base_commit": {"sha": "forked1"}})
        token = patch("apps.graph.views.delta._github_token", return_value="tok")
        # NOTE: 500, not 404, answers each side's tree read — a 404 would trigger the anonymous retry and eat a second response.
        listing = patch("apps.graph.views.delta._get_contents",
                        side_effect=[_resp(200, OPEN_PULL), compared, _resp(500), _resp(500)])
        reads = patch("apps.graph.views.github_import._get_contents",
                      side_effect=[_resp(200, BASE_WS), _resp(200, HEAD_WS)])
        with token, listing, reads as read:
            res = self.client.get(f"/api/graph/{self.pm.id}/delta/view/C2/?pr=42")
        assert res.status_code == 200, res.json()
        assert res.json()["comparison"]["base_sha"] == "forked1"
        assert read.call_args_list[0].args[0].endswith("?ref=forked1")

    def test_a_pull_request_with_no_readable_merge_base_keeps_the_recorded_tip(self):
        token, listing, reads = self._patch(_resp(200, OPEN_PULL), _resp(200, BASE_WS), _resp(200, HEAD_WS))
        with token, listing, reads:
            res = self.client.get(f"/api/graph/{self.pm.id}/delta/view/C2/?pr=42")
        assert res.status_code == 200, res.json()
        assert res.json()["comparison"]["base_sha"] == "base1"

    def test_each_side_is_sized_from_its_own_commit(self):
        tree = {"tree": [
            {"path": "shop-api-order.py", "type": "blob", "size": 4000},
            {"path": "shop-api-audit.py", "type": "blob", "size": 1000},
        ]}
        ignore = _resp(200)
        ignore.text = ""
        merge_base = _resp(200, {"merge_base_commit": {"sha": "base1"}})
        token = patch("apps.graph.views.delta._github_token", return_value="tok")
        listing = patch("apps.graph.views.delta._get_contents", side_effect=[
            _resp(200, OPEN_PULL), merge_base, _resp(200, tree), ignore, _resp(200, tree), ignore,
        ])
        reads = patch("apps.graph.views.github_import._get_contents",
                      side_effect=[_resp(200, BASE_WS), _resp(200, HEAD_WS)])
        with token, listing, reads:
            res = self.client.get(f"/api/graph/{self.pm.id}/delta/view/C3/?pr=42&container=shop-api")
        assert res.status_code == 200, res.json()
        sizes = {n["id"]: n["data"].get("size") for n in res.json()["nodes"]}
        # The order component's file weighs four times the audit one's, so the smaller node sits at the bottom of the range.
        assert sizes["shop-api-order"] == 1.0
        assert sizes["shop-api-audit"] == 0.0

    def test_a_baseline_missing_on_one_side_names_that_side(self):
        token, listing, reads = self._patch(_resp(200, OPEN_PULL), _resp(404), _resp(404))
        with token, listing, reads:
            res = self.client.get(f"/api/graph/{self.pm.id}/delta/view/C2/?pr=42")
        assert res.status_code == 409
        assert res.json()["missing"] == "base"
        assert "workspace.json" in res.json()["error"]


SHA_PULL = {
    "number": 42, "title": "Split the lexicon out", "state": "open",
    "head": {"ref": "feat/lexicon", "sha": "b" * 40},
    "base": {"ref": "main", "sha": "a" * 40},
}


class WorkspaceCacheTest(TestCase):
    """Drilling C1 to C3 on one pull request must read each commit's workspace.json once."""

    def setUp(self):
        cache.clear()
        self.user = User.objects.create_user(username="reviewer", password="pass")
        self.pm = ProjectMap.objects.create(
            name="Shop", source_json=HEAD_WS, owner=self.user, github_repo="acme/shop",
            github_branch="main",
        )
        self.client.force_login(self.user)

    def _drill(self, baselines):
        """Request C1 then C3 for the same pull request, returning the baseline reads that reached GitHub."""
        with patch("apps.graph.views.delta._github_token", return_value="tok"), \
             patch("apps.graph.views.delta._get_contents", return_value=_resp(200, SHA_PULL)), \
             patch("apps.graph.views.github_import._get_contents", side_effect=baselines) as reads:
            for level in ("C1", "C3"):
                res = self.client.get(f"/api/graph/{self.pm.id}/delta/view/{level}/?pr=42")
                assert res.status_code == 200, res.json()
            return reads

    def test_a_commit_pinned_baseline_is_read_once_across_two_views(self):
        reads = self._drill([_resp(200, BASE_WS), _resp(200, HEAD_WS)])
        assert reads.call_count == 2

    def test_the_cache_is_scoped_to_the_token_that_read_it(self):
        from apps.graph.views.github_import import _member_cache_key
        mine = _member_cache_key("tok-a", "acme/shop", "a" * 40, "workspace.json")
        theirs = _member_cache_key("tok-b", "acme/shop", "a" * 40, "workspace.json")
        assert mine != theirs

    def test_a_branch_ref_is_never_cached_because_it_moves(self):
        from apps.graph.views.github_import import _member_cache_key
        assert _member_cache_key("tok", "acme/shop", "main", "workspace.json") is None
