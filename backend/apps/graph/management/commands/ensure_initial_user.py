"""
@c3:component
name: Initial User Seeder
container: Backend
description: |
  - Creates the one administrator account a self-hosted instance starts with, and only when the instance has none
  - Takes the password from SEEFORCE_ADMIN_PASSWORD, or draws one and prints it so the operator can read it in the startup output
  - Refuses to run outside the self-hosted profile, so no deployment of SeeForce's own can be seeded by accident
short_desc: Seeds the first administrator account on a self-hosted instance
uses:
- Database/Database: "creates the first superuser row when the instance has no account"
"""
import os
import secrets

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

USERNAME = "admin"
PASSWORD_VAR = "SEEFORCE_ADMIN_PASSWORD"


class Command(BaseCommand):
    help = "Create the first administrator account of a self-hosted instance, once."

    def handle(self, *args, **options):
        if not getattr(settings, "SEEFORCE_ONPREM", False):
            raise CommandError(
                f"{PASSWORD_VAR} seeding only runs on a self-hosted instance "
                "(DJANGO_SETTINGS_MODULE=c4_project.settings.onprem)"
            )

        user_model = get_user_model()
        if user_model.objects.exists():
            self.stdout.write("An account already exists — nothing to seed.")
            return

        supplied = os.environ.get(PASSWORD_VAR) or ""
        password = supplied or secrets.token_urlsafe(12)
        user_model.objects.create_superuser(username=USERNAME, email="", password=password)

        if supplied:
            self.stdout.write(f"Created the '{USERNAME}' account with the password from {PASSWORD_VAR}.")
        else:
            self.stdout.write(f"Created the '{USERNAME}' account. Password: {password}")
            self.stdout.write("This is the only time it is shown — sign in and change it.")
