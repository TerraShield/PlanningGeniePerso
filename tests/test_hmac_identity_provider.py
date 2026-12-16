"""Security tests for signed identity assertions received from the gateway."""

import hashlib
import json
import hmac
import time
import unittest
from pathlib import Path
import tempfile

from starlette.requests import Request

from auth.hmac_identity_provider import (
    AUDIENCE_HEADER,
    DEFAULT_AUDIENCE,
    IDENTITY_HEADER,
    NONCE_HEADER,
    PROTOCOL_VERSION,
    SIGNATURE_HEADER,
    TIMESTAMP_HEADER,
    HmacWindowsIdentityProvider,
    SQLiteAssertionReplayStore,
)
from db.connection import DatabaseConnectionManager


class MemoryReplayStore:
    def __init__(self):
        self.nonces = set()

    def consume(self, nonce, expires_at, now):
        if nonce in self.nonces:
            return False
        self.nonces.add(nonce)
        return True


class HmacIdentityProviderTests(unittest.TestCase):
    def setUp(self):
        self.secret = b"planninggenie-test-secret-32-bytes-minimum"
        self.store = MemoryReplayStore()
        self.provider = HmacWindowsIdentityProvider(
            secret=self.secret,
            replay_store=self.store,
        )

    def _headers(self, *, login=r"DOMAIN\Agent.Test", timestamp=None,
                 nonce="0123456789abcdef0123456789abcdef",
                 audience=DEFAULT_AUDIENCE, signature_override=None):
        timestamp = int(time.time()) if timestamp is None else timestamp
        message = "\n".join(
            (PROTOCOL_VERSION, audience, login, str(timestamp), nonce)
        ).encode("utf-8")
        signature = hmac.new(self.secret, message, hashlib.sha256).hexdigest()
        if signature_override is not None:
            signature = signature_override
        return [
            (IDENTITY_HEADER.lower().encode(), login.encode()),
            (TIMESTAMP_HEADER.lower().encode(), str(timestamp).encode()),
            (NONCE_HEADER.lower().encode(), nonce.encode()),
            (SIGNATURE_HEADER.lower().encode(), signature.encode()),
            (AUDIENCE_HEADER.lower().encode(), audience.encode()),
        ]

    def _request(self, headers):
        return Request({"type": "http", "headers": headers})

    def test_shared_cross_language_vector_matches_expected_signature(self):
        vector_path = (
            Path(__file__).resolve().parent
            / "fixtures"
            / "hmac"
            / "identity-vector.json"
        )
        vector = json.loads(vector_path.read_text(encoding="utf-8"))
        key = __import__("base64").b64decode(vector["key_base64"], validate=True)
        payload = "\\n".join(
            (
                PROTOCOL_VERSION,
                vector["audience"],
                vector["login"],
                vector["timestamp"],
                vector["nonce"],
            )
        ).encode("utf-8")
        actual = hmac.new(key, payload, hashlib.sha256).hexdigest()
        self.assertEqual(actual, vector["expected_signature"])

    def test_valid_assertion_returns_normalized_windows_login(self):
        login = self.provider.get_authenticated_login(
            self._request(self._headers())
        )
        self.assertEqual(login, "agent.test")

    def test_invalid_signature_is_rejected(self):
        headers = self._headers(signature_override="0" * 64)
        self.assertIsNone(self.provider.get_authenticated_login(self._request(headers)))

    def test_expired_assertion_is_rejected(self):
        headers = self._headers(timestamp=int(time.time()) - 120)
        self.assertIsNone(self.provider.get_authenticated_login(self._request(headers)))

    def test_wrong_audience_is_rejected(self):
        headers = self._headers(audience="another-service")
        self.assertIsNone(self.provider.get_authenticated_login(self._request(headers)))

    def test_replayed_nonce_is_rejected(self):
        headers = self._headers()
        self.assertEqual(
            self.provider.get_authenticated_login(self._request(headers)),
            "agent.test",
        )
        self.assertIsNone(self.provider.get_authenticated_login(self._request(headers)))

    def test_duplicate_identity_header_is_rejected(self):
        headers = self._headers()
        headers.append((IDENTITY_HEADER.lower().encode(), b"forged.user"))
        self.assertIsNone(self.provider.get_authenticated_login(self._request(headers)))

    def test_malformed_nonce_is_rejected(self):
        headers = self._headers(nonce="not-a-guid")
        self.assertIsNone(self.provider.get_authenticated_login(self._request(headers)))

    def test_control_characters_in_login_are_rejected(self):
        headers = self._headers(login="DOMAIN\\\nforged")
        self.assertIsNone(self.provider.get_authenticated_login(self._request(headers)))


class SQLiteAssertionReplayStoreTests(unittest.TestCase):
    def test_nonce_is_persisted_and_only_consumed_once(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            manager = DatabaseConnectionManager(Path(temp_dir) / "replay.sqlite")
            store = SQLiteAssertionReplayStore(manager)
            store.ensure_schema()
            now = int(time.time())

            self.assertTrue(store.consume("nonce-one", now + 60, now))
            self.assertFalse(store.consume("nonce-one", now + 60, now))


if __name__ == "__main__":
    unittest.main()
