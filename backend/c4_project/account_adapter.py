"""Closes /accounts/signup/ so GitHub stays the only way to get an account."""

import logging

from allauth.account.adapter import DefaultAccountAdapter
from allauth.socialaccount.adapter import DefaultSocialAccountAdapter

logger = logging.getLogger(__name__)


class NoPasswordSignupAdapter(DefaultAccountAdapter):
    """Refuses password signup, and records the user's GitHub App installations on the way in."""

    def is_open_for_signup(self, request):
        return False

    def post_login(self, request, user, **kwargs):
        # NOTE: the only moment the user-to-server token exists, since STORE_TOKENS is off.
        sociallogin = (kwargs.get("signal_kwargs") or {}).get("sociallogin")
        token = getattr(getattr(sociallogin, "token", None), "token", None)
        if token:
            from apps.graph.github_installations import sync_installations_for_user

            try:
                sync_installations_for_user(user, token)
            except Exception:
                # A failed discovery must never cost the user their login.
                logger.exception("GitHub App installation discovery failed for %s", user)
        return super().post_login(request, user, **kwargs)


class GithubSignupAdapter(DefaultSocialAccountAdapter):
    """Keeps GitHub signup open.

    NOTE: allauth's social adapter delegates is_open_for_signup to the account adapter,
    so without this override closing password signup also blocks every GitHub sign-up.
    """

    def is_open_for_signup(self, request, sociallogin):
        return True
