import io
import json
import zipfile
from unittest.mock import MagicMock, patch

from apps.graph.bundle import MAX_MEMBER_BYTES
from apps.graph.models import ProjectMap
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase

User = get_user_model()

WORKSPACE = {
    "name": "Acme Shop",
    "model": {"people": [], "softwareSystems": []},
    "views": {
        "systemContextViews": [],
        "containerViews": [],
        "componentViews": [],
        "configuration": {"styles": {"elements": [], "relationships": []}},
    },
}
CATALOGUE = {
    "version": 1,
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
                    "reviewed_at": "2026-11-10T00:00:00Z",
                }
            ],
        }
    ],
}
PROJECT = {"project_id": "local:acme-shop"}


def _zip(members: dict[str, bytes | str], prefix: str = ".seeforce/") -> SimpleUploadedFile:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, body in members.items():
            zf.writestr(f"{prefix}{name}", body)
    return SimpleUploadedFile("seeforce.zip", buf.getvalue(), content_type="application/zip")


def _bundle_zip(*, features: bool = True, project: bool = True) -> SimpleUploadedFile:
    members = {"workspace.json": json.dumps(WORKSPACE)}
    if features:
        members["features.json"] = json.dumps(CATALOGUE)
    if project:
        members["project.json"] = json.dumps(PROJECT)
    return _zip(members)


class UploadBundleTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="testuser", password="pass")
        self.client.force_login(self.user)

    def _post(self, bundle, **extra):
        return self.client.post("/api/graph/", data={"bundle": bundle, **extra})

    def test_a_full_bundle_creates_the_map_and_the_catalogue(self):
        response = self._post(_bundle_zip())
        self.assertEqual(response.status_code, 201)
        pm = ProjectMap.objects.get()
        self.assertEqual(pm.source_json, WORKSPACE)
        self.assertEqual(pm.features_json, CATALOGUE)
        self.assertEqual(pm.project_id, "local:acme-shop")
        self.assertEqual(pm.owner, self.user)

    def test_the_name_defaults_to_the_one_workspace_json_carries(self):
        self._post(_bundle_zip())
        self.assertEqual(ProjectMap.objects.get().name, "Acme Shop")

    def test_an_explicit_name_wins_over_the_workspace_one(self):
        self._post(_bundle_zip(), name="My Shop")
        self.assertEqual(ProjectMap.objects.get().name, "My Shop")

    def test_a_bundle_without_features_json_still_loads(self):
        response = self._post(_bundle_zip(features=False))
        self.assertEqual(response.status_code, 201)
        pm = ProjectMap.objects.get()
        self.assertEqual(pm.source_json, WORKSPACE)
        self.assertIsNone(pm.features_json)

    def test_a_bundle_without_project_json_gets_no_project_id(self):
        self._post(_bundle_zip(project=False))
        self.assertIsNone(ProjectMap.objects.get().project_id)

    def test_a_flat_zip_of_the_folder_contents_loads_too(self):
        response = self._post(_zip({"workspace.json": json.dumps(WORKSPACE)}, prefix=""))
        self.assertEqual(response.status_code, 201)

    def test_a_bundle_without_workspace_json_is_rejected(self):
        response = self._post(_zip({"features.json": json.dumps(CATALOGUE)}))
        self.assertEqual(response.status_code, 400)
        self.assertIn("workspace.json", response.json()["error"])
        self.assertEqual(ProjectMap.objects.count(), 0)

    def test_re_uploading_the_same_bundle_updates_the_same_project(self):
        self._post(_bundle_zip())
        response = self._post(_bundle_zip(features=False))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(ProjectMap.objects.count(), 1)
        self.assertIsNone(ProjectMap.objects.get().features_json)

    def test_a_project_id_owned_by_someone_else_is_refused(self):
        other = User.objects.create_user(username="other", password="pass")
        ProjectMap.objects.create(project_id="local:acme-shop", name="Theirs", source_json=WORKSPACE, owner=other)
        response = self._post(_bundle_zip())
        self.assertEqual(response.status_code, 409)
        self.assertEqual(ProjectMap.objects.count(), 1)

    def test_a_project_id_on_a_github_linked_project_is_refused(self):
        ProjectMap.objects.create(
            project_id="local:acme-shop", name="Linked", source_json=WORKSPACE,
            owner=self.user, github_repo="acme/shop",
        )
        response = self._post(_bundle_zip())
        self.assertEqual(response.status_code, 409)

    def test_upload_unauthenticated_returns_401(self):
        self.client.logout()
        self.assertEqual(self._post(_bundle_zip()).status_code, 401)


class HostileZipTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="testuser", password="pass")
        self.client.force_login(self.user)

    def _post(self, bundle):
        return self.client.post("/api/graph/", data={"bundle": bundle})

    def test_a_traversing_path_is_not_read_as_a_bundle_member(self):
        response = self._post(_zip({"workspace.json": json.dumps(WORKSPACE)}, prefix="../../etc/"))
        self.assertEqual(response.status_code, 400)
        self.assertIn("workspace.json", response.json()["error"])
        self.assertEqual(ProjectMap.objects.count(), 0)

    def test_an_absolute_path_is_not_read_as_a_bundle_member(self):
        response = self._post(_zip({"workspace.json": json.dumps(WORKSPACE)}, prefix="/etc/"))
        self.assertEqual(response.status_code, 400)
        self.assertEqual(ProjectMap.objects.count(), 0)

    def test_a_nested_path_is_not_read_as_a_bundle_member(self):
        response = self._post(_zip({"workspace.json": json.dumps(WORKSPACE)}, prefix="repo/.seeforce/"))
        self.assertEqual(response.status_code, 400)

    def test_unknown_files_are_ignored_rather_than_refused(self):
        response = self._post(_zip({"workspace.json": json.dumps(WORKSPACE), "flows.json": "{}", "README": "hi"}))
        self.assertEqual(response.status_code, 201)

    def test_a_member_that_decompresses_past_the_cap_is_refused(self):
        huge = json.dumps({"name": "x" * (MAX_MEMBER_BYTES + 10)})
        response = self._post(_zip({"workspace.json": huge}))
        self.assertEqual(response.status_code, 400)
        self.assertIn("larger than", response.json()["error"])

    def test_a_member_that_is_not_json_is_refused(self):
        response = self._post(_zip({"workspace.json": "not json at all"}))
        self.assertEqual(response.status_code, 400)
        self.assertIn("not valid JSON", response.json()["error"])

    def test_a_member_that_is_not_a_json_object_is_refused(self):
        response = self._post(_zip({"workspace.json": "[1, 2, 3]"}))
        self.assertEqual(response.status_code, 400)
        self.assertIn("not a JSON object", response.json()["error"])

    def test_a_file_that_is_not_a_zip_is_refused(self):
        plain = SimpleUploadedFile("workspace.json", json.dumps(WORKSPACE).encode())
        response = self._post(plain)
        self.assertEqual(response.status_code, 400)
        self.assertIn("not a zip", response.json()["error"])


def _resp(status_code=200, payload=None):
    mock = MagicMock()
    mock.ok = 200 <= status_code < 300
    mock.status_code = status_code
    mock.json.return_value = payload
    return mock


class BothPathsAgreeTest(TestCase):
    """The same .seeforce folder must give the same ProjectMap whether it arrives from GitHub or as a zip."""

    def setUp(self):
        cache.clear()
        self.user = User.objects.create_user(username="testuser", password="pass")
        self.client.force_login(self.user)

    def test_a_github_import_and_a_zip_upload_produce_the_same_project_map(self):
        with patch("apps.graph.views.github_import._github_token", return_value=None), \
             patch("apps.graph.views.github_import._get_contents") as get_contents:
            get_contents.side_effect = [
                _resp(200, WORKSPACE), _resp(200, CATALOGUE), _resp(200, PROJECT), _resp(200, {"tree": [], "truncated": False}),
            ]
            imported = self.client.post(
                "/api/graph/import/github/",
                data=json.dumps({"repo": "acme/shop", "branch": "main", "name": "Acme Shop"}),
                content_type="application/json",
            )
        self.assertEqual(imported.status_code, 201)

        self.client.post("/api/graph/", data={"bundle": _bundle_zip(), "name": "Acme Shop"})

        from_github, from_zip = ProjectMap.objects.order_by("id")
        self.assertEqual(from_github.source_json, from_zip.source_json)
        self.assertEqual(from_github.features_json, from_zip.features_json)
        self.assertEqual(from_github.name, from_zip.name)

    def test_the_repo_wins_over_the_project_id_the_repo_s_project_json_carries(self):
        with patch("apps.graph.views.github_import._github_token", return_value=None), \
             patch("apps.graph.views.github_import._get_contents") as get_contents:
            get_contents.side_effect = [
                _resp(200, WORKSPACE), _resp(200, CATALOGUE), _resp(200, PROJECT), _resp(200, {"tree": [], "truncated": False}),
            ]
            self.client.post(
                "/api/graph/import/github/",
                data=json.dumps({"repo": "acme/shop", "branch": "main"}),
                content_type="application/json",
            )
        self.assertEqual(ProjectMap.objects.get().project_id, "github:acme/shop")
