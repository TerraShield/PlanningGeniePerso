"""Explicitly opt-in local test identity provider."""

from typing import Optional

from fastapi import Request

from auth.identity_provider import IdentityProvider

DEVELOPMENT_TEST_USERS = (
    {"login_windows": "j.dupont", "label": "j.dupont — Agent"},
    {"login_windows": "p.martin", "label": "p.martin — Responsable N+1"},
    {"login_windows": "s.bernard", "label": "s.bernard — Secrétariat"},
    {"login_windows": "admin_tartenson", "label": "admin_tartenson — Administrateur"},
)
TEST_LOGIN_HEADER = "X-Planning-Genie-Test-Login"

class DevelopmentIdentityProvider(IdentityProvider):
    """Accept only predefined test identities in explicitly enabled local development."""

    _allowed_logins = frozenset(user["login_windows"].casefold() for user in DEVELOPMENT_TEST_USERS)

    def get_authenticated_login(self, request: Request) -> Optional[str]:
        login = request.headers.get(TEST_LOGIN_HEADER, "").strip()
        if not login or login.casefold() not in self._allowed_logins:
            return None
        return login
