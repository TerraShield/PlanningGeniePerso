"""HTTP tests for agent meal-exclusion declarations."""

import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from fastapi.testclient import TestClient

from app import create_app
from db.connection import DatabaseConnectionManager


class FakeIdentityProvider:
    def __init__(self, login):
        self.login = login

    def get_authenticated_login(self, request):
        return self.login


class MealExclusionHttpTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "meal-exclusions.sqlite"
        self._initialize_database()

    def tearDown(self):
        self.temp_dir.cleanup()

    def _initialize_database(self):
        schema_path = Path(__file__).resolve().parents[1] / "SQL" / "BDD.sql"
        with closing(sqlite3.connect(self.db_path)) as conn:
            conn.execute("PRAGMA foreign_keys = ON;")
            conn.executescript(schema_path.read_text(encoding="utf-8"))
            conn.execute(
                "INSERT INTO roles (code_role, libelle) VALUES ('AGENT', 'Agent');"
            )
            role_id = conn.execute(
                "SELECT id_role FROM roles WHERE code_role = 'AGENT';"
            ).fetchone()[0]
            conn.executemany(
                """
                INSERT INTO agents (login_windows, nom, prenom, id_role, actif)
                VALUES (?, ?, ?, ?, 1);
                """,
                [
                    ("meal.agent1", "AGENT1", "Test", role_id),
                    ("meal.agent2", "AGENT2", "Test", role_id),
                ],
            )
            conn.commit()

    def _client(self, login):
        application = create_app(
            db_manager_override=DatabaseConnectionManager(self.db_path),
            identity_provider=FakeIdentityProvider(login),
            public_origin_override="https://planning-genie.test",
        )
        return TestClient(
            application,
            base_url="https://planning-genie.test",
            headers={"Origin": "https://planning-genie.test"},
        )

    def _login(self, client):
        response = client.post("/api/auth/login")
        self.assertEqual(response.status_code, 200)

    @staticmethod
    def _csrf_headers(client):
        token = client.cookies.get("planning_genie_csrf")
        return {"X-CSRF-Token": token}

    def test_meal_exclusions_require_an_authenticated_session(self):
        application = create_app(
            db_manager_override=DatabaseConnectionManager(self.db_path),
            identity_provider=FakeIdentityProvider("meal.agent1"),
            public_origin_override="https://planning-genie.test",
        )
        with TestClient(
            application,
            base_url="https://planning-genie.test",
            headers={"Origin": "https://planning-genie.test"},
        ) as client:
            response = client.get("/api/agent/repas?month=2026-12")
        self.assertEqual(response.status_code, 401)

    def test_mutation_requires_csrf_token(self):
        with self._client("meal.agent1") as client:
            self._login(client)
            response = client.post(
                "/api/agent/repas/non-mangeant",
                json={"date_jour": "2026-12-18", "non_mangeant": True},
            )
        self.assertEqual(response.status_code, 403)

    def test_agent_can_create_update_list_and_remove_own_exclusion(self):
        with self._client("meal.agent1") as client:
            self._login(client)
            headers = self._csrf_headers(client)
            created = client.post(
                "/api/agent/repas/non-mangeant",
                json={
                    "date_jour": "2026-12-18",
                    "non_mangeant": True,
                    "motif": "Déjeuner extérieur",
                },
                headers=headers,
            )
            self.assertEqual(created.status_code, 200)
            self.assertTrue(created.json()["saved"])

            updated = client.post(
                "/api/agent/repas/non-mangeant",
                json={
                    "date_jour": "2026-12-18",
                    "non_mangeant": True,
                    "motif": "Retour domicile",
                },
                headers=headers,
            )
            self.assertEqual(updated.status_code, 200)

            listed = client.get("/api/agent/repas?month=2026-12")
            self.assertEqual(listed.status_code, 200)
            self.assertEqual(len(listed.json()["exclusions"]), 1)
            self.assertEqual(
                listed.json()["exclusions"][0]["motif"],
                "Retour domicile",
            )

            removed = client.post(
                "/api/agent/repas/non-mangeant",
                json={"date_jour": "2026-12-18", "non_mangeant": False},
                headers=headers,
            )
            self.assertEqual(removed.status_code, 200)
            self.assertTrue(removed.json()["deleted"])

            listed_after_delete = client.get("/api/agent/repas?month=2026-12")
            self.assertEqual(listed_after_delete.json()["exclusions"], [])

    def test_agent_cannot_read_another_agents_exclusions(self):
        with self._client("meal.agent1") as first_client:
            self._login(first_client)
            response = first_client.post(
                "/api/agent/repas/non-mangeant",
                json={"date_jour": "2026-12-19", "non_mangeant": True},
                headers=self._csrf_headers(first_client),
            )
            self.assertEqual(response.status_code, 200)

        with self._client("meal.agent2") as second_client:
            self._login(second_client)
            listed = second_client.get("/api/agent/repas?month=2026-12")
            self.assertEqual(listed.status_code, 200)
            self.assertEqual(listed.json()["exclusions"], [])

    def test_invalid_month_and_overlong_reason_are_rejected(self):
        with self._client("meal.agent1") as client:
            self._login(client)
            invalid_month = client.get("/api/agent/repas?month=2026-13")
            overlong_reason = client.post(
                "/api/agent/repas/non-mangeant",
                json={
                    "date_jour": "2026-12-20",
                    "non_mangeant": True,
                    "motif": "x" * 251,
                },
                headers=self._csrf_headers(client),
            )

        self.assertEqual(invalid_month.status_code, 400)
        self.assertEqual(overlong_reason.status_code, 422)


if __name__ == "__main__":
    unittest.main()
