from types import SimpleNamespace
from unittest.mock import patch

from c4_project.account_adapter import NoPasswordSignupAdapter
from django.contrib.auth import get_user_model
from django.test import RequestFactory, TestCase

User = get_user_model()


def _sociallogin(token_value):
    return SimpleNamespace(token=SimpleNamespace(token=token_value))


class PostLoginDiscoveryTests(TestCase):
    def setUp(self):
        self.adapter = NoPasswordSignupAdapter()
        self.user = User.objects.create_user(username="dev")
        self.request = RequestFactory().get("/")

    def _post_login(self, **kwargs):
        with patch.object(
            NoPasswordSignupAdapter.__bases__[0], "post_login", return_value="ok"
        ):
            return self.adapter.post_login(self.request, self.user, **kwargs)

    @patch("apps.graph.github_installations.sync_installations_for_user")
    def test_social_login_syncs_with_the_in_memory_token(self, sync):
        result = self._post_login(signal_kwargs={"sociallogin": _sociallogin("gho_abc")})

        sync.assert_called_once_with(self.user, "gho_abc")
        assert result == "ok"

    @patch("apps.graph.github_installations.sync_installations_for_user")
    def test_login_without_a_sociallogin_skips_discovery(self, sync):
        self._post_login(signal_kwargs={})
        sync.assert_not_called()

    @patch("apps.graph.github_installations.sync_installations_for_user")
    def test_login_without_signal_kwargs_skips_discovery(self, sync):
        self._post_login()
        sync.assert_not_called()

    @patch("apps.graph.github_installations.sync_installations_for_user")
    def test_discovery_failure_never_breaks_the_login(self, sync):
        sync.side_effect = RuntimeError("github is down")

        result = self._post_login(signal_kwargs={"sociallogin": _sociallogin("gho_abc")})

        assert result == "ok"
