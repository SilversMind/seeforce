"""
@c3:component
name: CLI Token Exchange
container: Backend
technology: Python / Django
description: |
  - Sends an unauthenticated caller through the login page first
  - Mints the signed-in user's API token
  - Redirects the browser to the port the local CLI listens on
short_desc: Mints the API token and redirects it to the waiting local CLI
uses:
- Database/Database: "gets or creates the DRF auth token row for the signed-in user"
"""


from urllib.parse import urlencode

from django.http import HttpResponseBadRequest, HttpResponseRedirect
from django.views.decorators.http import require_GET
from rest_framework.authtoken.models import Token


@require_GET
def cli_auth(request):
    port = request.GET.get("port", "").strip()
    state = request.GET.get("state", "").strip()

    if not request.user.is_authenticated:
        next_url = request.get_full_path()
        # NOTE: /accounts/login/ serves a password form on-prem and redirects to GitHub in prod.
        return HttpResponseRedirect(f"/accounts/login/?{urlencode({'next': next_url})}")

    if not port or not port.isdigit():
        return HttpResponseBadRequest("Missing or invalid 'port' parameter.")

    token, _ = Token.objects.get_or_create(user=request.user)
    params = urlencode({"token": token.key, "state": state})
    return HttpResponseRedirect(f"http://localhost:{port}/callback?{params}")
