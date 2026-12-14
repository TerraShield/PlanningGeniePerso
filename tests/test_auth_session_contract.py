"""Contract tests for cookie-based browser authentication.

The routes are intentionally not implemented yet. These tests define the
HTTP contract that the production implementation must satisfy.
"""

import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import datetime
from pathlib import Path

from fastapi.testclient import TestClient

from app import create_app
from auth.session_service import SessionService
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
        )
        return TestClient(application, base_url="https://planning-genie.test")

    def _login(self, client):
        return client.post("/api/auth/login")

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


if __name__ == "__main__":
    unittest.main()
