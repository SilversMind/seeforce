from unittest.mock import MagicMock, patch

import requests
from apps.graph.github_installations import sync_installations_for_user
from apps.graph.models import GitHubAppInstallation
from django.contrib.auth import get_user_model
from django.test import TestCase

User = get_user_model()


def _listing(*installations):
    mock = MagicMock()
    mock.ok = True
    mock.status_code = 200
    mock.json.return_value = {"installations": list(installations)}
    return mock


class SyncInstallationsTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="dev")

    def test_records_personal_and_org_installations(self):
        listing = _listing(
            {"id": 160135460, "account": {"login": "SilversMind"}},
            {"id": 999, "account": {"login": "SomeOrg"}},
        )
        with patch("apps.graph.github_installations.http_requests.get", return_value=listing):
            recorded = sync_installations_for_user(self.user, "gho_token")

        assert recorded == 2
        assert set(
            GitHubAppInstallation.objects.values_list("installation_id", "account_login")
        ) == {("160135460", "SilversMind"), ("999", "SomeOrg")}

    def test_is_idempotent_across_logins(self):
        listing = _listing({"id": 160135460, "account": {"login": "SilversMind"}})
        with patch("apps.graph.github_installations.http_requests.get", return_value=listing):
            sync_installations_for_user(self.user, "gho_token")
            sync_installations_for_user(self.user, "gho_token")

        assert GitHubAppInstallation.objects.count() == 1

    def test_two_users_can_share_one_org_installation(self):
        """The whole point of dropping the unique constraint on installation_id."""
        colleague = User.objects.create_user(username="colleague")
        listing = _listing({"id": 999, "account": {"login": "SomeOrg"}})
        with patch("apps.graph.github_installations.http_requests.get", return_value=listing):
            sync_installations_for_user(self.user, "token-a")
            sync_installations_for_user(colleague, "token-b")

        assert GitHubAppInstallation.objects.filter(installation_id="999").count() == 2
        assert self.user.github_app_installations.count() == 1
        assert colleague.github_app_installations.count() == 1

    def test_no_token_means_no_call(self):
        with patch("apps.graph.github_installations.http_requests.get") as get:
            assert sync_installations_for_user(self.user, "") == 0
        get.assert_not_called()

    def test_github_error_is_swallowed(self):
        refused = MagicMock()
        refused.ok = False
        refused.status_code = 401
        with patch("apps.graph.github_installations.http_requests.get", return_value=refused):
            assert sync_installations_for_user(self.user, "gho_token") == 0
        assert GitHubAppInstallation.objects.count() == 0

    def test_unreachable_github_is_swallowed(self):
        with patch(
            "apps.graph.github_installations.http_requests.get",
            side_effect=requests.RequestException("boom"),
        ):
            assert sync_installations_for_user(self.user, "gho_token") == 0

    def test_installation_without_id_is_skipped(self):
        listing = _listing({"account": {"login": "Broken"}})
        with patch("apps.graph.github_installations.http_requests.get", return_value=listing):
            assert sync_installations_for_user(self.user, "gho_token") == 0
        assert GitHubAppInstallation.objects.count() == 0
