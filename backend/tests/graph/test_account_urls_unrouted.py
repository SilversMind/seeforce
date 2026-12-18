"""allauth's password pages must be unrouted in production but present on previews and on-prem."""

import importlib
import os
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from django.urls import NoReverseMatch, reverse

User = get_user_model()

PASSWORD_PAGES = [
    "/accounts/signup/",
    "/accounts/password/reset/",
    "/accounts/password/change/",
    "/accounts/logout/",
]


class ProductionUrlsTest(TestCase):
    def test_password_pages_are_gone(self):
        client = Client()
        for page in PASSWORD_PAGES:
            self.assertEqual(client.get(page).status_code, 404, page)

    def test_password_views_cannot_be_reversed(self):
        for name in ["account_signup", "account_reset_password", "account_logout"]:
            with self.assertRaises(NoReverseMatch, msg=name):
                reverse(name)

    def test_login_redirects_to_github_instead_of_serving_a_form(self):
        response = Client().get("/accounts/login/")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response["Location"], "/accounts/github/login/")

    def test_login_carries_next_through_to_github(self):
        """cli_auth sends anonymous callers to account_login, so ?next= must survive the hop."""
        response = Client().get("/accounts/login/?next=/cli/auth/")
        self.assertEqual(response["Location"], "/accounts/github/login/?next=/cli/auth/")

    def test_github_login_still_reaches_github(self):
        response = Client().get("/accounts/github/login/")
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response["Location"].startswith("https://github.com/login/oauth/authorize"))

    def test_social_signup_does_not_explode(self):
        """It reverses account_login; dropping that name turned GitHub signup into a 500."""
        response = Client().get("/accounts/3rdparty/signup/")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response["Location"], "/accounts/login/")

    def test_oauth_cancelled_page_still_renders(self):
        self.assertEqual(Client().get("/accounts/3rdparty/login/cancelled/").status_code, 200)

    def test_catch_all_does_not_swallow_accounts(self):
        self.assertEqual(Client().get("/accounts/nonexistent/").status_code, 404)


@override_settings(ROOT_URLCONF="c4_project.password_urls")
class PasswordUrlsTest(TestCase):
    def test_password_login_form_is_served(self):
        response = Client().get("/accounts/login/")
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "account/login.html")

    def test_github_login_is_still_routed(self):
        self.assertEqual(reverse("github_login"), "/accounts/github/login/")

    def test_api_routes_are_unchanged(self):
        """build_urlpatterns is shared, so a preview keeps every non-account route."""
        self.assertEqual(Client().get("/api/auth/me/").status_code, 401)


class OnpremSettingsTest(TestCase):
    """The on-prem profile is only useful if it routes the password form and derives its URLs."""

    def test_onprem_routes_the_password_login_form(self):
        root_urlconf = importlib.import_module("c4_project.settings.onprem").ROOT_URLCONF
        with override_settings(ROOT_URLCONF=root_urlconf):
            response = Client().get("/accounts/login/")
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "account/login.html")

    def test_onprem_derives_hosts_cors_and_redirect_from_one_variable(self):
        with patch.dict(os.environ, {"SEEFORCE_BASE_URL": "http://workstation.lan:3000/"}):
            settings = importlib.reload(importlib.import_module("c4_project.settings.onprem"))
        self.assertIn("workstation.lan", settings.ALLOWED_HOSTS)
        self.assertEqual(settings.CORS_ALLOWED_ORIGINS, ["http://workstation.lan:3000"])
        self.assertEqual(settings.LOGIN_REDIRECT_URL, "http://workstation.lan:3000/")

    def test_onprem_defaults_to_localhost(self):
        with patch.dict(os.environ, {}, clear=True):
            settings = importlib.reload(importlib.import_module("c4_project.settings.onprem"))
        self.assertEqual(settings.LOGIN_REDIRECT_URL, "http://localhost:3000/")


@override_settings(ROOT_URLCONF="c4_project.password_urls")
class LoginTemplateTest(TestCase):
    """The project's own account/login.html is the single login surface on a self-hosted instance."""

    def test_our_template_overrides_allauths_own(self):
        response = Client().get("/accounts/login/")
        self.assertContains(response, "manage.py createsuperuser")

    def test_form_carries_a_csrf_token(self):
        """CsrfViewMiddleware is off today, so only the token keeps login working if it comes back."""
        self.assertContains(Client().get("/accounts/login/"), "name=\"csrfmiddlewaretoken\"")

    def test_a_wrong_password_reports_the_error_on_the_same_page(self):
        User.objects.create_user(username="dev", password="right-password")
        response = Client().post("/accounts/login/", {"login": "dev", "password": "wrong-password"})
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "account/login.html")
        self.assertContains(response, "manage.py createsuperuser")
        self.assertRegex(response.content.decode(), r"class=\"errors\"")

    def test_a_right_password_leaves_for_the_app(self):
        User.objects.create_user(username="dev", password="right-password")
        response = Client().post("/accounts/login/", {"login": "dev", "password": "right-password"})
        self.assertEqual(response.status_code, 302)
