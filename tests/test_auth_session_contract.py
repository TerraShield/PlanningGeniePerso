"""Contract tests for cookie-based browser authentication.

The routes are intentionally not implemented yet. These tests define the
HTTP contract that the production implementation must satisfy.
"""

import base64
import hashlib
import hmac
import os
import sqlite3
import tempfile
import time
import unittest
from contextlib import closing
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from app import create_app
from auth.development_identity_provider import DevelopmentIdentityProvider, TEST_LOGIN_HEADER
from auth.session_service import SessionService
from auth.hmac_identity_provider import (
    AUDIENCE_HEADER,
    DEFAULT_AUDIENCE,
    IDENTITY_HEADER,
    NONCE_HEADER,
    SIGNATURE_HEADER,
    TIMESTAMP_HEADER,
    HmacWindowsIdentityProvider,
    PROTOCOL_VERSION,
    SQLiteAssertionReplayStore,
)
from db.connection import DatabaseConnectionManager
from repositories.session_repository import SessionRepository


SESSION_COOKIE = "planning_genie_session"
CSRF_COOKIE = "planning_genie_csrf"
CSRF_HEADER = "X-CSRF-Token"


class FakeIdentityProvider:
    def __init__(self, login):
        self.login = login

    def get_authenticated_login(self, request):
        return self.login


class AuthSessionContractTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "auth-contract.sqlite"
        self._initialize_database()

    def tearDown(self):
        self.temp_dir.cleanup()

    def _initialize_database(self):
        schema_path = Path(__file__).resolve().parents[1] / "SQL" / "BDD.sql"
        with closing(sqlite3.connect(self.db_path)) as conn:
            conn.execute("PRAGMA foreign_keys = ON;")
            conn.executescript(schema_path.read_text(encoding="utf-8"))
            conn.execute(
                "INSERT INTO roles (code_role, libelle) VALUES (?, ?);",
                ("AGENT", "Agent"),
            )
            role_id = conn.execute(
                "SELECT id_role FROM roles WHERE code_role = 'AGENT';"
            ).fetchone()[0]
            conn.execute(
                "INSERT INTO services (nom_service) VALUES (?);",
                ("Service auth contract",),
            )
            service_id = conn.execute(
                "SELECT id_service FROM services WHERE nom_service = ?;",
                ("Service auth contract",),
            ).fetchone()[0]
            conn.execute(
                """
                INSERT INTO agents (
                    matricule, login_windows, nom, prenom,
                    id_role, id_service, actif
                ) VALUES (?, ?, ?, ?, ?, ?, 1);
                """,
                (
                    "AUTH-CONTRACT-001",
                    "auth.contract",
                    "Contract",
                    "Test",
                    role_id,
                    service_id,
                ),
            )
            conn.commit()

    def _client(self, identity_login="auth.contract"):
        manager = DatabaseConnectionManager(self.db_path)

        def session_service_factory(conn):
            return SessionService(SessionRepository(conn))

        application = create_app(
            db_manager_override=manager,
            identity_provider=FakeIdentityProvider(identity_login),
            session_service_factory=session_service_factory,
            public_origin_override="https://127.0.0.1",
        )
        return TestClient(
            application,
            base_url="https://127.0.0.1",
            headers={"Origin": "https://127.0.0.1"},
        )

    def _login(self, client):
        return client.post("/api/auth/login")

    def _hmac_gateway_client(self):
        manager = DatabaseConnectionManager(self.db_path)
        secret = b"planninggenie-integration-test-key-32-bytes"
        replay_store = SQLiteAssertionReplayStore(manager)
        replay_store.ensure_schema()
        provider = HmacWindowsIdentityProvider(
            secret=secret,
            replay_store=replay_store,
            audience=DEFAULT_AUDIENCE,
        )
        application = create_app(
            db_manager_override=manager,
            identity_provider=provider,
            public_origin_override="https://127.0.0.1",
        )
        client = TestClient(
            application,
            base_url="https://127.0.0.1",
            headers={"Origin": "https://127.0.0.1"},
        )
        return client, secret

    @staticmethod
    def _signed_gateway_headers(secret, *, login="DOMAIN\\auth.contract",
                                nonce="abcdef0123456789abcdef0123456789",
                                timestamp=None):
        timestamp = int(time.time()) if timestamp is None else timestamp
        message = "\n".join(
            (
                PROTOCOL_VERSION,
                DEFAULT_AUDIENCE,
                login,
                str(timestamp),
                nonce,
            )
        ).encode("utf-8")
        signature = hmac.new(secret, message, hashlib.sha256).hexdigest()
        return {
            IDENTITY_HEADER: login,
            TIMESTAMP_HEADER: str(timestamp),
            NONCE_HEADER: nonce,
            SIGNATURE_HEADER: signature,
            AUDIENCE_HEADER: DEFAULT_AUDIENCE,
        }


    def _session_hash(self, token):
        return hashlib.sha256(token.encode("utf-8")).hexdigest()

    def _set_session_field(self, token, field, value):
        if field not in ("revoked_at", "expires_at"):
            raise ValueError("Unsupported test field")
        with DatabaseConnectionManager(self.db_path).connect() as conn:
            conn.execute(
                "UPDATE auth_sessions SET " + field + " = ? WHERE session_id_hash = ?;",
                (value, self._session_hash(token)),
            )

    def _get_revoked_at(self, token):
        with DatabaseConnectionManager(self.db_path).connect() as conn:
            row = conn.execute(
                "SELECT revoked_at FROM auth_sessions WHERE session_id_hash = ?;",
                (self._session_hash(token),),
            ).fetchone()
        return row[0] if row else None

    def test_hmac_gateway_assertion_creates_real_application_session(self):
        client, secret = self._hmac_gateway_client()
        with client:
            response = client.post(
                "/api/auth/login",
                headers=self._signed_gateway_headers(secret),
            )
            self.assertEqual(response.status_code, 200)
            self.assertIn(SESSION_COOKIE, response.cookies)
            profile = client.get("/api/auth/session")

        self.assertEqual(profile.status_code, 200)
        self.assertEqual(profile.json()["user"]["login_windows"], "auth.contract")
        with DatabaseConnectionManager(self.db_path).connect() as conn:
            consumed = conn.execute(
                "SELECT COUNT(*) FROM auth_identity_assertion_nonces;"
            ).fetchone()[0]
        self.assertEqual(consumed, 1)

    def test_hmac_gateway_rejects_tampered_identity_and_invalid_signature(self):
        client, secret = self._hmac_gateway_client()
        valid_headers = self._signed_gateway_headers(secret)
        tampered_headers = dict(valid_headers)
        tampered_headers[IDENTITY_HEADER] = "DOMAIN\\attacker"
        with client:
            tampered = client.post("/api/auth/login", headers=tampered_headers)
            self.assertEqual(tampered.status_code, 401)
            self.assertNotIn(SESSION_COOKIE, tampered.cookies)

            invalid_headers = dict(valid_headers)
            invalid_headers[NONCE_HEADER] = "0123456789abcdef0123456789abcdef"
            invalid_headers[SIGNATURE_HEADER] = "0" * 64
            invalid = client.post("/api/auth/login", headers=invalid_headers)
            self.assertEqual(invalid.status_code, 401)
            self.assertNotIn(SESSION_COOKIE, invalid.cookies)

    def test_hmac_gateway_assertion_cannot_be_replayed_over_http(self):
        client, secret = self._hmac_gateway_client()
        headers = self._signed_gateway_headers(secret)
        with client:
            first = client.post("/api/auth/login", headers=headers)
            second = client.post("/api/auth/login", headers=headers)

        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 401)

    def test_hmac_gateway_valid_unknown_agent_is_forbidden(self):
        client, secret = self._hmac_gateway_client()
        headers = self._signed_gateway_headers(
            secret,
            login="DOMAIN\\unknown.account",
        )
        with client:
            response = client.post("/api/auth/login", headers=headers)

        self.assertEqual(response.status_code, 403)
        self.assertNotIn(SESSION_COOKIE, response.cookies)

    def test_login_rejects_missing_windows_identity(self):
        with self._client(None) as client:
            response = self._login(client)

        self.assertEqual(response.status_code, 401)
        self.assertNotIn(SESSION_COOKIE, response.cookies)

    def test_login_rejects_unknown_or_inactive_agent(self):
        with self._client("unknown.account") as client:
            response = self._login(client)

        self.assertEqual(response.status_code, 403)
        self.assertNotIn(SESSION_COOKIE, response.cookies)

    def test_login_sets_secure_session_and_csrf_cookies_without_exposing_token(self):
        with self._client() as client:
            response = self._login(client)

        self.assertEqual(response.status_code, 200)
        self.assertIn(SESSION_COOKIE, response.cookies)
        self.assertIn(CSRF_COOKIE, response.cookies)
        self.assertNotIn("token", response.json())
        self.assertNotIn("session_id", response.json())

        session_cookie = next(
            cookie for cookie in response.headers.get_list("set-cookie")
            if cookie.startswith(f"{SESSION_COOKIE}=")
        )
        self.assertIn("httponly", session_cookie.lower())
        self.assertIn("secure", session_cookie.lower())
        self.assertIn("samesite=lax", session_cookie.lower())

        csrf_cookie = next(
            cookie for cookie in response.headers.get_list("set-cookie")
            if cookie.startswith(f"{CSRF_COOKIE}=")
        )
        self.assertIn("secure", csrf_cookie.lower())
        self.assertIn("samesite=lax", csrf_cookie.lower())
        self.assertNotIn("httponly", csrf_cookie.lower())

    def test_session_endpoint_rejects_missing_cookie(self):
        with self._client() as client:
            response = client.get("/api/auth/session")

        self.assertEqual(response.status_code, 401)

    def test_session_endpoint_accepts_valid_session_cookie(self):
        with self._client() as client:
            login_response = self._login(client)
            self.assertEqual(login_response.status_code, 200)

            response = client.get("/api/auth/session")

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertTrue(payload["authenticated"])
        self.assertEqual(payload["user"]["login_windows"], "auth.contract")
        self.assertNotIn("token", payload)

    def test_logout_revokes_session_and_clears_cookies(self):
        with self._client() as client:
            login_response = self._login(client)
            self.assertEqual(login_response.status_code, 200)
            csrf_token = client.cookies.get(CSRF_COOKIE)

            response = client.post(
                "/api/auth/logout",
                headers={CSRF_HEADER: csrf_token},
            )
            self.assertEqual(response.status_code, 200)

            session_check = client.get("/api/auth/session")

        self.assertEqual(session_check.status_code, 401)
        set_cookie_headers = response.headers.get_list("set-cookie")
        self.assertTrue(any(
            header.startswith(f"{SESSION_COOKIE}=") and "max-age=0" in header.lower()
            for header in set_cookie_headers
        ))
        self.assertTrue(any(
            header.startswith(f"{CSRF_COOKIE}=") and "max-age=0" in header.lower()
            for header in set_cookie_headers
        ))

    def test_logout_rejects_missing_csrf_token(self):
        with self._client() as client:
            login_response = self._login(client)
            self.assertEqual(login_response.status_code, 200)

            response = client.post("/api/auth/logout")

        self.assertEqual(response.status_code, 403)


    def test_session_endpoint_rejects_modified_cookie(self):
        with self._client() as client:
            login_response = self._login(client)
            self.assertEqual(login_response.status_code, 200)
            client.cookies.set(SESSION_COOKIE, "modified-session-token")
            response = client.get("/api/auth/session")
        self.assertEqual(response.status_code, 401)

    def test_revoked_session_cannot_be_reused(self):
        with self._client() as client:
            login_response = self._login(client)
            self.assertEqual(login_response.status_code, 200)
            token = client.cookies.get(SESSION_COOKIE)
            self._set_session_field(token, "revoked_at", "2026-12-14 12:00:00")
            response = client.get("/api/auth/session")
        self.assertEqual(response.status_code, 401)

    def test_expired_session_is_revoked_in_database(self):
        with self._client() as client:
            login_response = self._login(client)
            self.assertEqual(login_response.status_code, 200)
            token = client.cookies.get(SESSION_COOKIE)
            self._set_session_field(token, "expires_at", "2000-01-01 00:00:00")
            response = client.get("/api/auth/session")
        self.assertEqual(response.status_code, 401)
        self.assertIsNotNone(self._get_revoked_at(token))

    def test_logout_rejects_incorrect_csrf_token(self):
        with self._client() as client:
            login_response = self._login(client)
            self.assertEqual(login_response.status_code, 200)
            response = client.post(
                "/api/auth/logout",
                headers={CSRF_HEADER: "not-the-cookie-token"},
            )
            session_check = client.get("/api/auth/session")
        self.assertEqual(response.status_code, 403)
        self.assertEqual(session_check.status_code, 200)

    def test_browser_cannot_override_trusted_windows_identity(self):
        with self._client() as client:
            response = client.post(
                "/api/auth/login",
                params={"as_login": "unknown.attacker"},
            )
            self.assertEqual(response.status_code, 200)
            profile = client.get("/api/auth/session")
        self.assertEqual(profile.status_code, 200)
        self.assertEqual(profile.json()["user"]["login_windows"], "auth.contract")

    def test_development_identity_provider_accepts_only_predefined_test_profiles(self):
        provider = DevelopmentIdentityProvider()
        class RequestStub:
            def __init__(self, headers):
                self.headers = headers
                self.client = type("Client", (), {"host": "127.0.0.1"})()
        self.assertEqual(
            provider.get_authenticated_login(RequestStub({TEST_LOGIN_HEADER: "j.dupont"})),
            "j.dupont",
        )
        self.assertIsNone(
            provider.get_authenticated_login(RequestStub({TEST_LOGIN_HEADER: "unknown.user"}))
        )
        self.assertIsNone(
            provider.get_authenticated_login(RequestStub({}))
        )

    def test_local_test_profile_can_create_a_real_application_session(self):
        with DatabaseConnectionManager(self.db_path).connect() as conn:
            role_id = conn.execute("SELECT id_role FROM roles WHERE code_role = ?;", ("AGENT",)).fetchone()[0]
            service_id = conn.execute("SELECT id_service FROM services WHERE nom_service = ?;", ("Service auth contract",)).fetchone()[0]
            conn.execute(
                """INSERT INTO agents (matricule, login_windows, nom, prenom, id_role, id_service, actif)
                   VALUES (?, ?, ?, ?, ?, ?, 1);""",
                ("TEST-JD-001", "j.dupont", "DUPONT", "Jean", role_id, service_id),
            )

        with patch.dict(os.environ, {"APP_ENV": "development", "APP_ENABLE_TEST_LOGIN": "true"}):
            application = create_app(
                db_manager_override=DatabaseConnectionManager(self.db_path),
                public_origin_override="https://127.0.0.1",
            )
        with TestClient(
            application,
            base_url="https://127.0.0.1",
            headers={"Origin": "https://127.0.0.1"},
            client=("127.0.0.1", 50000),
        ) as client:
            choices = client.get("/api/auth/dev-users")
            self.assertEqual(choices.status_code, 200)
            self.assertEqual(choices.json()["users"][0]["login_windows"], "j.dupont")
            login = client.post("/api/auth/login", headers={TEST_LOGIN_HEADER: "j.dupont"})
            self.assertEqual(login.status_code, 200)
            profile = client.get("/api/auth/session")

        self.assertEqual(profile.status_code, 200)
        self.assertEqual(profile.json()["user"]["login_windows"], "j.dupont")

    def test_local_test_profiles_are_hidden_when_test_mode_is_disabled(self):
        with patch.dict(os.environ, {"APP_ENV": "development", "APP_ENABLE_TEST_LOGIN": "false"}):
            application = create_app(
                db_manager_override=DatabaseConnectionManager(self.db_path),
                public_origin_override="https://127.0.0.1",
            )
        with TestClient(
            application,
            base_url="https://127.0.0.1",
            headers={"Origin": "https://127.0.0.1"},
        ) as client:
            choices = client.get("/api/auth/dev-users")
            login = client.post("/api/auth/login", headers={TEST_LOGIN_HEADER: "j.dupont"})

        self.assertEqual(choices.status_code, 404)
        self.assertEqual(login.status_code, 503)

    def test_login_simulation_is_unavailable_without_identity_provider(self):
        # Isolate this contract from developer-machine environment variables:
        # APP_ENABLE_TEST_LOGIN must not implicitly install the dev provider.
        with patch.dict(
            os.environ,
            {
                "APP_ENV": "production",
                "APP_ENABLE_TEST_LOGIN": "false",
                "ALLOW_LOGIN_OVERRIDE": "true",
            },
        ):
            application = create_app(
                db_manager_override=DatabaseConnectionManager(self.db_path),
                identity_provider=None,
                public_origin_override="https://127.0.0.1",
            )
            with TestClient(
                application,
                base_url="https://127.0.0.1",
                headers={"Origin": "https://127.0.0.1"},
            ) as client:
                response = client.post(
                    "/api/auth/login",
                    params={"as_login": "auth.contract"},
                )
        self.assertEqual(response.status_code, 503)
        self.assertNotIn(SESSION_COOKIE, response.cookies)



    def test_login_rejects_missing_origin(self):
        with self._client() as client:
            response = client.post("/api/auth/login", headers={"Origin": ""})
        self.assertEqual(response.status_code, 403)

    def test_login_rejects_foreign_origin(self):
        with self._client() as client:
            response = client.post(
                "/api/auth/login",
                headers={"Origin": "https://evil.example"},
            )
        self.assertEqual(response.status_code, 403)

    def test_position_creation_requires_csrf_header(self):
        with self._client() as client:
            login_response = self._login(client)
            self.assertEqual(login_response.status_code, 200)
            response = client.post("/api/positions", json={})
        self.assertEqual(response.status_code, 403)

    def test_color_update_requires_csrf_header(self):
        with self._client() as client:
            login_response = self._login(client)
            self.assertEqual(login_response.status_code, 200)
            response = client.patch(
                "/api/agent/settings/colors",
                json={"id_type_position": 1, "couleur_hex": "#112233"},
            )
        self.assertEqual(response.status_code, 403)

    def test_color_reset_requires_csrf_header(self):
        with self._client() as client:
            login_response = self._login(client)
            self.assertEqual(login_response.status_code, 200)
            response = client.delete("/api/agent/settings/colors/1")
        self.assertEqual(response.status_code, 403)

    def test_local_http_requires_explicit_development_flags(self):
        with patch.dict(os.environ, {"APP_ENV": "production", "APP_ALLOW_LOCAL_HTTP": "true"}):
            with self.assertRaises(ValueError):
                create_app(
                    db_manager_override=DatabaseConnectionManager(self.db_path),
                    identity_provider=FakeIdentityProvider("auth.contract"),
                    public_origin_override="http://127.0.0.1:8000",
                )

    def test_local_http_is_allowed_only_for_loopback_in_development(self):
        with patch.dict(os.environ, {"APP_ENV": "development", "APP_ALLOW_LOCAL_HTTP": "true"}):
            with self.assertRaises(ValueError):
                create_app(
                    db_manager_override=DatabaseConnectionManager(self.db_path),
                    identity_provider=FakeIdentityProvider("auth.contract"),
                    public_origin_override="http://192.168.1.20:8000",
                )

            application = create_app(
                db_manager_override=DatabaseConnectionManager(self.db_path),
                identity_provider=FakeIdentityProvider("auth.contract"),
                public_origin_override="http://127.0.0.1:8000",
            )

        with TestClient(
            application,
            base_url="http://127.0.0.1:8000",
            headers={"Origin": "http://127.0.0.1:8000"},
        ) as client:
            response = client.post("/api/auth/login")
            self.assertEqual(response.status_code, 200)
            cookie_headers = response.headers.get_list("set-cookie")
            self.assertTrue(cookie_headers)
            self.assertTrue(all("secure" not in header.lower() for header in cookie_headers))
            profile = client.get("/api/auth/session")
            self.assertEqual(profile.status_code, 200)

    def test_http_origin_is_rejected_when_local_development_is_disabled(self):
        with patch.dict(os.environ, {"APP_ENV": "production", "APP_ALLOW_LOCAL_HTTP": "false"}):
            application = create_app(
                db_manager_override=DatabaseConnectionManager(self.db_path),
                identity_provider=FakeIdentityProvider("auth.contract"),
                public_origin_override="https://127.0.0.1",
            )
        with TestClient(
            application,
            base_url="https://127.0.0.1",
            headers={"Origin": "http://127.0.0.1:8000"},
        ) as client:
            response = client.post("/api/auth/login")
        self.assertEqual(response.status_code, 403)

    def test_mutation_without_public_origin_configuration_fails_closed(self):
        with patch.dict(
            os.environ,
            {"APP_PUBLIC_ORIGIN": "", "APP_ENV": "production", "APP_ALLOW_LOCAL_HTTP": "false"},
        ):
            application = create_app(
                db_manager_override=DatabaseConnectionManager(self.db_path),
                identity_provider=FakeIdentityProvider("auth.contract"),
            )
        with TestClient(
            application,
            base_url="https://127.0.0.1",
            headers={"Origin": "https://127.0.0.1"},
        ) as client:
            response = client.post("/api/auth/login")
        self.assertEqual(response.status_code, 503)

if __name__ == "__main__":
    unittest.main()
