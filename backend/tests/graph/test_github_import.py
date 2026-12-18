import json
from unittest.mock import MagicMock, patch

import requests
from apps.graph.models import ProjectMap
from django.contrib.auth import get_user_model
from django.test import TestCase

User = get_user_model()

SAMPLE_WORKSPACE = {
    "name": "test-repo",
    "model": {"people": [], "softwareSystems": []},
    "views": {
        "systemContextViews": [],
        "containerViews": [],
        "componentViews": [],
        "configuration": {"styles": {"elements": [], "relationships": []}},
    },
}


def _mock_github_ok(workspace=None):
    mock = MagicMock()
    mock.ok = True
    mock.status_code = 200
    mock.json.return_value = workspace or SAMPLE_WORKSPACE
    return mock


def _mock_github_empty_tree():
    """A commit whose tree holds nothing to weigh, so the import stores no weights."""
    mock = MagicMock()
    mock.ok = True
    mock.status_code = 200
    mock.json.return_value = {"tree": [], "truncated": False}
    return mock


def _mock_github_404():
    mock = MagicMock()
    mock.ok = False
    mock.status_code = 404
    return mock


def _mock_github_401():
    mock = MagicMock()
    mock.ok = False
    mock.status_code = 401
    return mock


def _mock_github_403():
    mock = MagicMock()
    mock.ok = False
    mock.status_code = 403
    mock.headers = {"x-ratelimit-remaining": "4999"}
    return mock


def _mock_github_403_rate_limited():
    mock = MagicMock()
    mock.ok = False
    mock.status_code = 403
    mock.headers = {"x-ratelimit-remaining": "0"}
    return mock


class ImportFromGitHubTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="importer", password="pass")
        self.client.force_login(self.user)

    def _make_token(self):
        from apps.graph.models import GitHubAppInstallation
        GitHubAppInstallation.objects.create(installation_id="999", user=self.user)
        # Patch at apps.graph.github_app, not apps.graph.views.github_import:
        # _github_token() does `from ..github_app import GitHubAppTokenManager`
        # *inside* the function (matches this file's existing local-import style),
        # so the class is never a module-level attribute of github_import — patch
        # it where it's actually defined instead.
        patcher = patch(
            "apps.graph.github_app.GitHubAppTokenManager.installation_token",
            return_value="ghs-installation-token-abc",
        )
        self.addCleanup(patcher.stop)
        patcher.start()

    def _post(self, data):
        return self.client.post(
            "/api/graph/import/github/",
            data=json.dumps(data),
            content_type="application/json",
        )

    def test_unauthenticated_returns_401(self):
        self.client.logout()
        resp = self._post({"repo": "owner/repo"})
        self.assertEqual(resp.status_code, 401)

    def test_missing_repo_returns_400(self):
        self._make_token()
        resp = self._post({"repo": ""})
        self.assertEqual(resp.status_code, 400)
        self.assertIn("error", resp.json())

    def test_invalid_repo_format_returns_400(self):
        self._make_token()
        resp = self._post({"repo": "noslash"})
        self.assertEqual(resp.status_code, 400)

    @patch("apps.graph.views.github_import.http_requests.get")
    def test_no_github_token_falls_back_to_unauthenticated_fetch(self, mock_get):
        # No installation at all — repo isn't found unauthenticated either
        # (private and inaccessible, or genuinely doesn't exist).
        mock_get.return_value = _mock_github_404()
        resp = self._post({"repo": "owner/repo"})
        self.assertEqual(resp.status_code, 400)
        self.assertIn("private and not accessible", resp.json()["error"])
        self.assertNotIn("Authorization", mock_get.call_args.kwargs["headers"])

    @patch("apps.graph.views.github_import.http_requests.get")
    def test_no_github_token_still_imports_public_repo(self, mock_get):
        # No installation covers this repo, but it's public — GitHub serves
        # it without auth, so import should still succeed.
        mock_get.return_value = _mock_github_ok()
        resp = self._post({"repo": "someoneelse/public-repo"})
        self.assertEqual(resp.status_code, 201)
        self.assertNotIn("Authorization", mock_get.call_args.kwargs["headers"])

    @patch("apps.graph.views.github_import.http_requests.get")
    def test_no_installation_says_so_instead_of_blaming_permissions(self, mock_get):
        # No installation row at all, so the read went out anonymous; a 403 here
        # is not a permission the user can grant on a repo they already own.
        mock_get.return_value = _mock_github_403()
        resp = self._post({"repo": "owner/repo"})
        self.assertEqual(resp.status_code, 400)
        self.assertIn("No GitHub App installation is linked", resp.json()["error"])

    @patch("apps.graph.views.github_import.http_requests.get")
    def test_installation_not_covering_repo_falls_back_to_unauthenticated(self, mock_get):
        # Installation exists but for a different account than this repo's
        # owner — first (authenticated) call 404s, retry unauthenticated succeeds.
        self._make_token()
        # Each optional member is fetched after the workspace and 404s here, twice over (auth then anonymous).
        mock_get.side_effect = [
            _mock_github_404(), _mock_github_ok(),
            _mock_github_404(), _mock_github_404(),
            _mock_github_404(), _mock_github_404(),
            # The weighing read of the commit's tree, which this repo answers no better than its members.
            _mock_github_404(), _mock_github_404(),
        ]
        resp = self._post({"repo": "someoneelse/public-repo"})
        self.assertEqual(resp.status_code, 201)
        self.assertIn("Authorization", mock_get.call_args_list[0].kwargs["headers"])
        self.assertNotIn("Authorization", mock_get.call_args_list[1].kwargs["headers"])
        self.assertIn("workspace.json", mock_get.call_args_list[0].args[0])
        self.assertIn("workspace.json", mock_get.call_args_list[1].args[0])
        self.assertIsNone(ProjectMap.objects.get().features_json)

    def test_token_minting_failure_returns_400(self):
        # Installation row exists locally, but GitHub rejects the token-mint
        # call (e.g. the installation was revoked on GitHub's side).
        from apps.graph.models import GitHubAppInstallation
        GitHubAppInstallation.objects.create(installation_id="999", user=self.user)
        with patch(
            "apps.graph.github_app.GitHubAppTokenManager.installation_token",
            side_effect=requests.HTTPError("401 Client Error"),
        ):
            resp = self._post({"repo": "owner/repo"})
        self.assertEqual(resp.status_code, 400)
        self.assertIn("could not be minted", resp.json()["error"])

    @patch("apps.graph.views.github_import.http_requests.get")
    def test_workspace_not_found_returns_clear_error(self, mock_get):
        self._make_token()
        mock_get.return_value = _mock_github_404()
        resp = self._post({"repo": "owner/repo"})
        self.assertEqual(resp.status_code, 400)
        self.assertIn(".seeforce/workspace.json", resp.json()["error"])
        self.assertIn("just scan", resp.json()["error"])

    @patch("apps.graph.views.github_import.http_requests.get")
    def test_forbidden_private_repo_returns_clear_error(self, mock_get):
        self._make_token()
        mock_get.return_value = _mock_github_403()
        resp = self._post({"repo": "owner/private-repo"})
        self.assertEqual(resp.status_code, 400)
        self.assertIn("GitHub App installation", resp.json()["error"])

    @patch("apps.graph.views.github_import.http_requests.get")
    def test_exhausted_rate_limit_does_not_blame_permissions(self, mock_get):
        self._make_token()
        mock_get.return_value = _mock_github_403_rate_limited()
        resp = self._post({"repo": "owner/public-repo"})
        self.assertEqual(resp.status_code, 400)
        self.assertIn("rate limit", resp.json()["error"])
        self.assertNotIn("Access denied", resp.json()["error"])

    @patch("apps.graph.views.github_import.http_requests.get")
    def test_expired_token_returns_clear_error(self, mock_get):
        self._make_token()
        mock_get.return_value = _mock_github_401()
        resp = self._post({"repo": "owner/repo"})
        self.assertEqual(resp.status_code, 400)
        self.assertIn("expired", resp.json()["error"])

    @patch("apps.graph.views.github_import.http_requests.get")
    def test_successful_import_creates_project(self, mock_get):
        self._make_token()
        mock_get.return_value = _mock_github_ok()
        resp = self._post({"repo": "owner/repo"})
        self.assertEqual(resp.status_code, 201)
        data = resp.json()
        self.assertTrue(data["created"])
        pm = ProjectMap.objects.get(id=data["id"])
        self.assertEqual(pm.project_id, "github:owner/repo")
        self.assertEqual(pm.github_repo, "owner/repo")
        self.assertEqual(pm.github_branch, "main")
        self.assertEqual(pm.owner, self.user)

    @patch("apps.graph.views.github_import.http_requests.get")
    def test_reimport_updates_existing_project(self, mock_get):
        self._make_token()
        mock_get.return_value = _mock_github_ok()
        self._post({"repo": "owner/repo"})
        # Re-import same repo
        mock_get.return_value = _mock_github_ok({"name": "updated", "model": {"people": [], "softwareSystems": []}, "views": {"systemContextViews": [], "containerViews": [], "componentViews": [], "configuration": {"styles": {"elements": [], "relationships": []}}}})
        resp = self._post({"repo": "owner/repo"})
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(resp.json()["created"])
        self.assertEqual(ProjectMap.objects.filter(project_id="github:owner/repo").count(), 1)

    @patch("apps.graph.views.github_import.http_requests.get")
    def test_reimport_with_different_casing_reuses_the_same_project(self, mock_get):
        # GitHub owner/repo are case-insensitive, so "Owner/Repo" is the same
        # repo as "owner/repo" and must not create a second project.
        self._make_token()
        mock_get.return_value = _mock_github_ok()
        self._post({"repo": "owner/repo"})
        resp = self._post({"repo": "Owner/Repo"})
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(resp.json()["created"])
        self.assertEqual(ProjectMap.objects.count(), 1)
        self.assertEqual(ProjectMap.objects.get().project_id, "github:owner/repo")

    @patch("apps.graph.views.github_import.http_requests.get")
    def test_import_stamps_last_synced_at(self, mock_get):
        self._make_token()
        mock_get.return_value = _mock_github_ok()
        self._post({"repo": "owner/repo"})
        self.assertIsNotNone(ProjectMap.objects.get().last_synced_at)

    @patch("apps.graph.views.github_import.http_requests.get")
    def test_custom_branch(self, mock_get):
        self._make_token()
        mock_get.return_value = _mock_github_ok()
        resp = self._post({"repo": "owner/repo", "branch": "develop"})
        self.assertEqual(resp.status_code, 201)
        pm = ProjectMap.objects.get(project_id="github:owner/repo")
        self.assertEqual(pm.github_branch, "develop")
        workspace_reads = [c[0][0] for c in mock_get.call_args_list if "contents/.seeforce/workspace.json" in c[0][0]]
        self.assertIn("ref=develop", workspace_reads[0])


class SyncFromGitHubTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="syncer", password="pass")
        self.client.force_login(self.user)
        self.pm = ProjectMap.objects.create(
            name="myrepo",
            source_json=SAMPLE_WORKSPACE,
            owner=self.user,
            project_id="github:owner/myrepo",
            github_repo="owner/myrepo",
            github_branch="main",
        )

    def _make_token(self):
        from apps.graph.models import GitHubAppInstallation
        GitHubAppInstallation.objects.create(installation_id="999", user=self.user)
        # Patch at apps.graph.github_app, not apps.graph.views.github_import:
        # _github_token() does `from ..github_app import GitHubAppTokenManager`
        # *inside* the function (matches this file's existing local-import style),
        # so the class is never a module-level attribute of github_import — patch
        # it where it's actually defined instead.
        patcher = patch(
            "apps.graph.github_app.GitHubAppTokenManager.installation_token",
            return_value="ghs-installation-token-abc",
        )
        self.addCleanup(patcher.stop)
        patcher.start()

    def _sync(self):
        return self.client.post(f"/api/graph/{self.pm.id}/sync-github/")

    def test_unauthenticated_returns_401(self):
        self.client.logout()
        resp = self._sync()
        self.assertEqual(resp.status_code, 401)

    def test_non_github_project_returns_400(self):
        self._make_token()
        pm = ProjectMap.objects.create(name="local", source_json=SAMPLE_WORKSPACE, owner=self.user)
        resp = self.client.post(f"/api/graph/{pm.id}/sync-github/")
        self.assertEqual(resp.status_code, 400)
        self.assertIn("not imported from GitHub", resp.json()["error"])

    def test_other_user_cannot_sync(self):
        other = User.objects.create_user(username="other", password="pass")
        self.client.force_login(other)
        resp = self._sync()
        self.assertEqual(resp.status_code, 403)

    @patch("apps.graph.views.github_import.http_requests.get")
    def test_workspace_gone_after_sync_attempt(self, mock_get):
        self._make_token()
        mock_get.return_value = _mock_github_404()
        resp = self._sync()
        self.assertEqual(resp.status_code, 400)
        self.assertIn("just scan", resp.json()["error"])

    @patch("apps.graph.views.github_import.http_requests.get")
    def test_successful_sync_updates_source_json(self, mock_get):
        self._make_token()
        updated = {**SAMPLE_WORKSPACE, "name": "refreshed"}
        mock_get.return_value = _mock_github_ok(updated)
        resp = self._sync()
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.json()["synced"])
        self.pm.refresh_from_db()
        self.assertEqual(self.pm.source_json["name"], "refreshed")
        self.assertIsNotNone(self.pm.last_synced_at)


class LinkToGithubTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="linker", password="pass")
        self.client.force_login(self.user)
        self.pm = ProjectMap.objects.create(
            name="uploaded project",
            source_json=SAMPLE_WORKSPACE,
            owner=self.user,
        )

    def _make_token(self):
        from apps.graph.models import GitHubAppInstallation
        GitHubAppInstallation.objects.create(installation_id="999", user=self.user)
        # Patch at apps.graph.github_app, not apps.graph.views.github_import:
        # _github_token() does `from ..github_app import GitHubAppTokenManager`
        # *inside* the function (matches this file's existing local-import style),
        # so the class is never a module-level attribute of github_import — patch
        # it where it's actually defined instead.
        patcher = patch(
            "apps.graph.github_app.GitHubAppTokenManager.installation_token",
            return_value="ghs-installation-token-abc",
        )
        self.addCleanup(patcher.stop)
        patcher.start()

    def _link(self, data):
        return self.client.post(
            f"/api/graph/{self.pm.id}/link-github/",
            data=json.dumps(data),
            content_type="application/json",
        )

    def test_unauthenticated_returns_401(self):
        self.client.logout()
        resp = self._link({"repo": "owner/repo"})
        self.assertEqual(resp.status_code, 401)

    def test_other_user_cannot_link(self):
        other = User.objects.create_user(username="other2", password="pass")
        self.client.force_login(other)
        resp = self._link({"repo": "owner/repo"})
        self.assertEqual(resp.status_code, 403)

    def test_invalid_repo_format_returns_400(self):
        self._make_token()
        resp = self._link({"repo": "not-a-valid-repo"})
        self.assertEqual(resp.status_code, 400)

    def test_already_linked_project_returns_400(self):
        self._make_token()
        self.pm.github_repo = "owner/already"
        self.pm.save(update_fields=["github_repo"])
        resp = self._link({"repo": "owner/other"})
        self.assertEqual(resp.status_code, 400)
        self.assertIn("already linked", resp.json()["error"])

    def test_repo_already_imported_elsewhere_returns_400(self):
        self._make_token()
        ProjectMap.objects.create(
            name="other project",
            source_json=SAMPLE_WORKSPACE,
            owner=self.user,
            project_id="github:owner/taken",
            github_repo="owner/taken",
            github_branch="main",
        )
        resp = self._link({"repo": "owner/taken"})
        self.assertEqual(resp.status_code, 400)
        self.assertIn("already imported", resp.json()["error"])

    @patch("apps.graph.views.github_import.http_requests.get")
    def test_successful_link_attaches_repo_in_place(self, mock_get):
        self._make_token()
        mock_get.return_value = _mock_github_ok(SAMPLE_WORKSPACE)
        resp = self._link({"repo": "owner/newrepo", "branch": "develop"})
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.json()["linked"])
        self.assertEqual(resp.json()["id"], self.pm.id)
        self.pm.refresh_from_db()
        self.assertEqual(self.pm.github_repo, "owner/newrepo")
        self.assertEqual(self.pm.github_branch, "develop")
        self.assertEqual(self.pm.project_id, "github:owner/newrepo")
        # Same row, not a new project.
        self.assertEqual(ProjectMap.objects.count(), 1)


SAMPLE_CATALOGUE = {
    "version": 1,
    "generated_at": "2026-11-10T00:00:00Z",
    "categories": [
        {
            "name": "Reading the architecture",
            "features": [
                {
                    "id": "explore-the-map",
                    "name": "Explore the map",
                    "intent": "Navigate what the annotations declare.",
                    "kind": "capability",
                    "components": ["Architecture Visualizer (Frontend)"],
                    "reviewed_at": "abc1234",
                    "entry_points": ["page:/project/:id"],
                    "paths": [],
                }
            ],
        }
    ],
}


class ImportStoresCatalogueTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="cataloguer", password="pw")
        self.client.force_login(self.user)

    @patch("apps.graph.views.github_import.http_requests.get")
    def test_catalogue_is_stored_from_the_same_commit_as_the_model(self, mock_get):
        mock_get.side_effect = [
            _mock_github_ok(), _mock_github_ok(SAMPLE_CATALOGUE), _mock_github_404(), _mock_github_empty_tree(),
        ]
        resp = self.client.post(
            "/api/graph/import/github/",
            data=json.dumps({"repo": "owner/repo"}),
            content_type="application/json",
        )
        self.assertEqual(resp.status_code, 201)
        self.assertIn("workspace.json", mock_get.call_args_list[0].args[0])
        self.assertIn("features.json", mock_get.call_args_list[1].args[0])
        self.assertEqual(ProjectMap.objects.get().features_json, SAMPLE_CATALOGUE)

    @patch("apps.graph.views.github_import.http_requests.get")
    def test_a_missing_catalogue_stores_null_rather_than_failing_the_import(self, mock_get):
        mock_get.side_effect = [
            _mock_github_ok(), _mock_github_404(), _mock_github_404(), _mock_github_empty_tree(),
        ]
        resp = self.client.post(
            "/api/graph/import/github/",
            data=json.dumps({"repo": "owner/repo"}),
            content_type="application/json",
        )
        self.assertEqual(resp.status_code, 201)
        self.assertIsNone(ProjectMap.objects.get().features_json)


class CataloguePayloadTest(TestCase):
    def test_reviewed_at_is_collapsed_to_a_boolean_and_the_sha_never_leaves(self):
        from apps.graph.serializers import public_catalogue

        payload = public_catalogue(SAMPLE_CATALOGUE)
        feature = payload["categories"][0]["features"][0]
        self.assertIs(feature["reviewed"], True)
        self.assertNotIn("reviewed_at", feature)

    def test_a_path_reaches_the_reader_as_stored(self):
        from apps.graph.serializers import public_catalogue

        traced = json.loads(json.dumps(SAMPLE_CATALOGUE))
        path = {
            "trigger": "A reader opens a project.",
            "steps": [
                {
                    "kind": "action",
                    "at": "Architecture Visualizer (Frontend)",
                    "description": "Lays the declared elements out.",
                    "source_locations": ["frontend/src/pages/GraphView.tsx:1"],
                }
            ],
        }
        traced["categories"][0]["features"][0]["paths"] = [path]
        payload = public_catalogue(traced)
        self.assertEqual(payload["categories"][0]["features"][0]["paths"], [path])

    def test_no_catalogue_serves_an_empty_one_rather_than_an_error(self):
        from apps.graph.serializers import public_catalogue

        self.assertEqual(public_catalogue(None), {"categories": []})
