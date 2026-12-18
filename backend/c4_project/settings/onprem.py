"""On-premise settings: password login on a self-hosted instance, no GitHub variables needed."""

import os
from urllib.parse import urlsplit

from .dev import *

DEBUG = False

SEEFORCE_ONPREM = True

# GitHub OAuth cannot come back to an internal hostname, so password login is the way in here.
ROOT_URLCONF = "c4_project.password_urls"

# NOTE: one variable for the address users type, since hosts, CORS and the post-login redirect
# all have to agree with it or the browser is turned away.
SEEFORCE_BASE_URL = os.environ.get("SEEFORCE_BASE_URL", "http://localhost:3000").rstrip("/")
_base = urlsplit(SEEFORCE_BASE_URL)

ALLOWED_HOSTS = sorted({_base.hostname or "localhost", "localhost", "127.0.0.1", "backend"})
CORS_ALLOWED_ORIGINS = [f"{_base.scheme}://{_base.netloc}"]
CORS_ALLOW_CREDENTIALS = True
LOGIN_REDIRECT_URL = f"{SEEFORCE_BASE_URL}/"
