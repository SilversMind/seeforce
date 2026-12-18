"""
@c1:external
name: GitHub
description: |
  - Hosts each repo's .seeforce/workspace.json, read on import and sync
  - Signs SeeForce users in through OAuth 2.0
  - Issues installation tokens for the SeeForce GitHub App
  - Serves the pull requests compared in the delta view
  - Serves the source files nodes link to
short_desc: Hosts the scanned repos and signs SeeForce users in
"""

import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent.parent
load_dotenv(BASE_DIR / ".env")

SECRET_KEY = os.environ.get("SECRET_KEY", "dev-secret-change-in-prod")

INSTALLED_APPS = [
    "django.contrib.contenttypes",
    "django.contrib.auth",
    "django.contrib.sessions",
    "django.contrib.sites",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "allauth",
    "allauth.account",
    "allauth.socialaccount",
    "allauth.socialaccount.providers.github",
    "rest_framework",
    "rest_framework.authtoken",
    "corsheaders",
    "apps.graph",
]

MIDDLEWARE = [
    "corsheaders.middleware.CorsMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "allauth.account.middleware.AccountMiddleware",
]

ROOT_URLCONF = "c4_project.urls"

STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STATICFILES_DIRS = []
# Serve the built SPA directly at the web root (/, /assets/*, etc.)
WHITENOISE_ROOT = BASE_DIR / "../frontend/dist"
WHITENOISE_INDEX_FILE = True

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        # NOTE: templates/ first, so account/login.html overrides allauth's unstyled page.
        "DIRS": [BASE_DIR / "templates", BASE_DIR / "../frontend/dist"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    }
]

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": os.environ.get("DATABASE_PATH", BASE_DIR / "db.sqlite3"),
    }
}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

REST_FRAMEWORK = {
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "apps.graph.authentication.CsrfExemptSessionAuthentication",
        "rest_framework.authentication.TokenAuthentication",
    ],
    # Deny by default: a view that forgets its own check is closed, not open.
    # Public endpoints opt out with @permission_classes([AllowAny]).
    "DEFAULT_PERMISSION_CLASSES": [
        "apps.graph.views._permissions.IsAuthenticatedOrReturn401",
    ],
    "EXCEPTION_HANDLER": "apps.graph.views._permissions.not_authenticated_as_401",
}

AUTHENTICATION_BACKENDS = [
    "django.contrib.auth.backends.ModelBackend",
    "allauth.account.auth_backends.AuthenticationBackend",
]

# True only on a self-hosted instance; gates the first-account seeding.
SEEFORCE_ONPREM = False

SOCIALACCOUNT_PROVIDERS = {
    "github": {
        "SCOPE": ["user:email"],
        "APP": {
            "client_id": os.environ.get("GITHUB_CLIENT_ID", ""),
            "secret": os.environ.get("GITHUB_CLIENT_SECRET", ""),
            "key": "",
        },
    }
}

SITE_ID = 1
LOGIN_REDIRECT_URL = "/"
ACCOUNT_EMAIL_VERIFICATION = "none"
# NOTE: allauth.urls routes /accounts/signup/, which with no email verification let anyone register.
ACCOUNT_ADAPTER = "c4_project.account_adapter.NoPasswordSignupAdapter"
SOCIALACCOUNT_ADAPTER = "c4_project.account_adapter.GithubSignupAdapter"
SOCIALACCOUNT_LOGIN_ON_GET = True
SOCIALACCOUNT_STORE_TOKENS = False
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
