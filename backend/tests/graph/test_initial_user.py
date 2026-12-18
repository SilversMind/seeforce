"""The first-account seeding runs once, only on a self-hosted instance."""

import os
from io import StringIO
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings

User = get_user_model()


def _seed() -> str:
    out = StringIO()
    call_command("ensure_initial_user", stdout=out)
    return out.getvalue()


@override_settings(SEEFORCE_ONPREM=True)
class SeedsOnce(TestCase):
    def test_creates_one_superuser_and_prints_the_drawn_password(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("SEEFORCE_ADMIN_PASSWORD", None)
            output = _seed()
        user = User.objects.get()
        self.assertTrue(user.is_superuser)
        password = output.split("Password: ")[1].splitlines()[0]
        self.assertTrue(user.check_password(password))

    def test_uses_the_supplied_password_and_never_prints_it(self):
        with mock.patch.dict(os.environ, {"SEEFORCE_ADMIN_PASSWORD": "from-the-operator"}):
            output = _seed()
        self.assertTrue(User.objects.get().check_password("from-the-operator"))
        self.assertNotIn("from-the-operator", output)

    def test_an_empty_variable_draws_a_password_instead_of_setting_an_empty_one(self):
        with mock.patch.dict(os.environ, {"SEEFORCE_ADMIN_PASSWORD": ""}):
            output = _seed()
        self.assertIn("Password: ", output)
        self.assertFalse(User.objects.get().check_password(""))

    def test_a_second_run_changes_nothing(self):
        User.objects.create_user(username="someone", password="already-here")
        output = _seed()
        self.assertEqual(User.objects.count(), 1)
        self.assertIn("already exists", output)


class RefusesElsewhere(TestCase):
    def test_a_deployment_that_is_not_self_hosted_is_never_seeded(self):
        with self.assertRaises(CommandError):
            _seed()
        self.assertFalse(User.objects.exists())
