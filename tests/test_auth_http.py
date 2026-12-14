"""HTTP-level tests for the existing authentication boundary.

These tests establish the FastAPI TestClient setup and isolated application
database. Cookie-based login/logout contract tests will be added with the
corresponding routes, before those routes are implemented.
"""

import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from fastapi.testclient import TestClient

from app import create_app
from db.connection import DatabaseConnectionManager


class FakeSessionResolver:
    def __init__(self, login):
        self.login = login

    def resolve(self, override_login=None):
        return {
            "login_windows": self.login,
            "system_login_windows": self.login,
            "auth_mode": "test",
        }


class AuthenticationHttpTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "auth-http.sqlite"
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
                ("Service HTTP test",),
            )
            service_id = conn.execute(
                "SELECT id_service FROM services WHERE nom_service = ?;",
                ("Service HTTP test",),
            ).fetchone()[0]
            conn.execute(
                """
                INSERT INTO agents (
                    matricule, login_windows, nom, prenom,
                    id_role, id_service, actif
                ) VALUES (?, ?, ?, ?, ?, ?, 1);
                """,
                (
                    "AUTH-HTTP-001",
                    "auth.http",
                    "HTTP",
                    "Test",
                    role_id,
                    service_id,
                ),
            )
            conn.commit()

    def _client(self, login):
        application = create_app(
            db_manager_override=DatabaseConnectionManager(self.db_path),
            session_resolver_override=FakeSessionResolver(login),
        )
        return TestClient(application)

    def test_auth_session_returns_active_agent_profile(self):
        with self._client("auth.http") as client:
            response = client.get("/api/auth/session")

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertTrue(payload["authenticated"])
        self.assertEqual(payload["user"]["login_windows"], "auth.http")
        self.assertEqual(payload["user"]["role"]["code_role"], "AGENT")

    def test_auth_session_rejects_unknown_agent(self):
        with self._client("unknown.user") as client:
            response = client.get("/api/auth/session")

        self.assertEqual(response.status_code, 403)

    def test_auth_session_rejects_missing_windows_identity(self):
        with self._client("") as client:
            response = client.get("/api/auth/session")

        self.assertEqual(response.status_code, 401)


if __name__ == "__main__":
    unittest.main()
