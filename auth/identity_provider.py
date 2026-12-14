# auth/identity_provider.py
from abc import ABC, abstractmethod
from typing import Optional

from fastapi import Request


class IdentityProvider(ABC):
    """Boundary between Windows authentication and application sessions.

    Implementations must return an identity established by a trusted
    authentication mechanism. They must never trust a login supplied by the
    browser or infer the browser identity from the application process account.
    """

    @abstractmethod
    def get_authenticated_login(self, request: Request) -> Optional[str]:
        """Return the authenticated Windows login, or None if unavailable."""
        raise NotImplementedError
