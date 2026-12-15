# auth/session_service.py
import hashlib
import secrets
from datetime import datetime, timedelta
from typing import Callable, Optional

from repositories.session_repository import SessionRepository


class SessionService:
    """Create, validate, refresh and revoke application browser sessions.

    The caller owns the SQLite connection and its transaction.
    Timestamps are stored as UTC, using SQLite's sortable timestamp format.
    """

    IDLE_TIMEOUT = timedelta(minutes=30)
    ABSOLUTE_TIMEOUT = timedelta(hours=8)
    ACTIVITY_REFRESH_INTERVAL = timedelta(minutes=5)

    def __init__(
        self,
        repository: SessionRepository,
        clock: Optional[Callable[[], datetime]] = None,
    ) -> None:
        self.repository = repository
        self.clock = clock or datetime.utcnow

    @staticmethod
    def _hash_token(token: str) -> str:
        return hashlib.sha256(token.encode("utf-8")).hexdigest()

    @staticmethod
    def _parse_timestamp(value: str) -> datetime:
        return datetime.strptime(value, "%Y-%m-%d %H:%M:%S")

    @staticmethod
    def _format_timestamp(value: datetime) -> str:
        return value.strftime("%Y-%m-%d %H:%M:%S")

    def create_session(self, id_agent: int) -> dict:
        if not isinstance(id_agent, int) or id_agent <= 0:
            raise ValueError("id_agent doit être un entier positif.")

        now = self.clock()
        absolute_expiration = now + self.ABSOLUTE_TIMEOUT
        token = secrets.token_urlsafe(32)
        self.repository.create(
            session_id_hash=self._hash_token(token),
            id_agent=id_agent,
            now=now,
            expires_at=min(now + self.IDLE_TIMEOUT, absolute_expiration),
        )
        return {
            "token": token,
            "expires_at": self._format_timestamp(
                min(now + self.IDLE_TIMEOUT, absolute_expiration)
            ),
        }

    def validate_session(self, token: Optional[str]) -> Optional[dict]:
        if not token:
            return None

        now = self.clock()
        token_hash = self._hash_token(token)
        session = self.repository.find(token_hash)
        if not session or session["revoked_at"] is not None:
            return None

        created_at = self._parse_timestamp(session["created_at"])
        last_seen_at = self._parse_timestamp(session["last_seen_at"])
        expires_at = self._parse_timestamp(session["expires_at"])
        absolute_expiration = created_at + self.ABSOLUTE_TIMEOUT

        if now >= expires_at or now >= absolute_expiration:
            self.repository.revoke(token_hash, now)
            return None

        if now - last_seen_at >= self.ACTIVITY_REFRESH_INTERVAL:
            new_expiration = min(now + self.IDLE_TIMEOUT, absolute_expiration)
            self.repository.update_activity(
                session_id_hash=token_hash,
                now=now,
                expires_at=new_expiration,
            )
            session["last_seen_at"] = self._format_timestamp(now)
            session["expires_at"] = self._format_timestamp(new_expiration)

        return {
            "id_agent": session["id_agent"],
            "created_at": session["created_at"],
            "last_seen_at": session["last_seen_at"],
            "expires_at": session["expires_at"],
        }

    def revoke_session(self, token: Optional[str]) -> bool:
        if not token:
            return False
        return self.repository.revoke(self._hash_token(token), self.clock())
