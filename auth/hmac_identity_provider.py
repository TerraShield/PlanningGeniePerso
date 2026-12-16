"""Verify short-lived HMAC identity assertions issued by the trusted gateway."""

import base64
import binascii
import hashlib
import hmac
import os
import re
import sqlite3
import time
from typing import Optional

from fastapi import Request

from auth.identity_provider import IdentityProvider
from auth.windows_session import WindowsSessionResolver
from db.connection import DatabaseConnectionManager


IDENTITY_HEADER = "X-PlanningGenie-Identity"
TIMESTAMP_HEADER = "X-PlanningGenie-Timestamp"
NONCE_HEADER = "X-PlanningGenie-Nonce"
SIGNATURE_HEADER = "X-PlanningGenie-Signature"
AUDIENCE_HEADER = "X-PlanningGenie-Audience"
DEFAULT_AUDIENCE = "planninggenie-api"
PROTOCOL_VERSION = "planninggenie-identity-v1"
NONCE_PATTERN = re.compile(r"^[0-9a-f]{32}$")
SIGNATURE_PATTERN = re.compile(r"^[0-9a-f]{64}$")
AUDIENCE_PATTERN = re.compile(r"^[A-Za-z0-9._-]{1,128}$")


class SQLiteAssertionReplayStore:
    """Persist consumed assertion nonces so process restarts do not reset replay protection."""

    def __init__(self, db_manager: DatabaseConnectionManager) -> None:
        self.db_manager = db_manager

    def ensure_schema(self) -> None:
        with self.db_manager.connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS auth_identity_assertion_nonces (
                    nonce TEXT PRIMARY KEY,
                    expires_at INTEGER NOT NULL
                );
                """
            )
            conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_auth_identity_assertion_nonces_expiry
                ON auth_identity_assertion_nonces(expires_at);
                """
            )

    def consume(self, nonce: str, expires_at: int, now: int) -> bool:
        """Atomically register a nonce once; return False when it was already used."""
        try:
            with self.db_manager.connect(immediate=True) as conn:
                conn.execute(
                    "DELETE FROM auth_identity_assertion_nonces WHERE expires_at <= ?;",
                    (now,),
                )
                conn.execute(
                    """
                    INSERT INTO auth_identity_assertion_nonces (nonce, expires_at)
                    VALUES (?, ?);
                    """,
                    (nonce, expires_at),
                )
            return True
        except sqlite3.IntegrityError:
            return False


class HmacWindowsIdentityProvider(IdentityProvider):
    """Accept only gateway assertions signed with a shared secret."""

    def __init__(
        self,
        *,
        secret: bytes,
        replay_store: SQLiteAssertionReplayStore,
        audience: str = DEFAULT_AUDIENCE,
        max_clock_skew_seconds: int = 60,
    ) -> None:
        if len(secret) < 32:
            raise ValueError("La clé HMAC doit contenir au moins 32 octets.")
        if not AUDIENCE_PATTERN.fullmatch(audience):
            raise ValueError("Audience d'identité invalide.")
        if max_clock_skew_seconds < 1:
            raise ValueError("La fenêtre temporelle HMAC doit être positive.")
        self.secret = bytes(secret)
        self.replay_store = replay_store
        self.audience = audience
        self.max_clock_skew_seconds = max_clock_skew_seconds

    @classmethod
    def from_environment(
        cls, replay_store: SQLiteAssertionReplayStore
    ) -> "HmacWindowsIdentityProvider":
        encoded_key = os.environ.get("PLANNINGGENIE_IDENTITY_HMAC_KEY", "")
        try:
            secret = base64.b64decode(encoded_key, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise ValueError(
                "PLANNINGGENIE_IDENTITY_HMAC_KEY doit être une clé Base64 valide."
            ) from exc
        audience = os.environ.get(
            "PLANNINGGENIE_IDENTITY_AUDIENCE", DEFAULT_AUDIENCE
        )
        return cls(secret=secret, replay_store=replay_store, audience=audience)

    @staticmethod
    def _single_header(request: Request, name: str) -> Optional[str]:
        values = request.headers.getlist(name)
        if len(values) != 1:
            return None
        return values[0]

    def get_authenticated_login(self, request: Request) -> Optional[str]:
        login = self._single_header(request, IDENTITY_HEADER)
        timestamp_text = self._single_header(request, TIMESTAMP_HEADER)
        nonce = self._single_header(request, NONCE_HEADER)
        signature = self._single_header(request, SIGNATURE_HEADER)
        audience = self._single_header(request, AUDIENCE_HEADER)

        if not all((login, timestamp_text, nonce, signature, audience)):
            return None
        if len(login) > 256 or not login.isascii() or login != login.strip():
            return None
        if any(ord(char) < 32 or ord(char) == 127 for char in login):
            return None
        if not NONCE_PATTERN.fullmatch(nonce):
            return None
        if not SIGNATURE_PATTERN.fullmatch(signature):
            return None
        if not timestamp_text.isascii() or not timestamp_text.isdecimal():
            return None
        try:
            timestamp = int(timestamp_text)
        except ValueError:
            return None

        now = int(time.time())
        if abs(now - timestamp) > self.max_clock_skew_seconds:
            return None
        if not hmac.compare_digest(audience, self.audience):
            return None

        signed_message = "\n".join(
            (PROTOCOL_VERSION, audience, login, str(timestamp), nonce)
        ).encode("utf-8")
        expected_signature = hmac.new(
            self.secret, signed_message, hashlib.sha256
        ).hexdigest()
        if not hmac.compare_digest(signature, expected_signature):
            return None

        # The nonce is committed only after every assertion field and signature
        # has been validated. SQLite makes consumption atomic across restarts.
        if not self.replay_store.consume(
            nonce,
            timestamp + self.max_clock_skew_seconds + 1,
            now,
        ):
            return None

        normalized_login = WindowsSessionResolver.normalize(login)
        return normalized_login or None
