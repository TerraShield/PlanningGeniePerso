"""HTTP authorization tests for Manager write routes."""

import sqlite3
import tempfile
import unittest
from datetime import date, timedelta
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


class ManagerAuthorizationHttpTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "manager-http.sqlite"
        self.today = date.today()
        self.tomorrow = self.today + timedelta(days=1)
        self._initialize_database()

    def tearDown(self):
        self.temp_dir.cleanup()

    def _initialize_database(self):
        schema_path = Path(__file__).resolve().parents[1] / "SQL" / "BDD.sql"
        with closing(sqlite3.connect(self.db_path)) as conn:
            conn.execute("PRAGMA foreign_keys = ON;")
            conn.executescript(schema_path.read_text(encoding="utf-8"))
            roles = {}
            for code, can_validate, can_admin in (
                ("AGENT", 0, 0),
                ("MANAGER", 0, 0),
                ("VALIDATOR", 1, 0),
            ):
                cur = conn.execute(
                    """
                    INSERT INTO roles (code_role, libelle, peut_valider, acces_admin)
                    VALUES (?, ?, ?, ?);
                    """,
                    (code, code, can_validate, can_admin),
                )
                roles[code] = cur.lastrowid

            def add_agent(login, role, manager_id=None):
                cur = conn.execute(
                    """
                    INSERT INTO agents (
                        login_windows, nom, prenom, id_role, id_responsable_n1, actif
                    ) VALUES (?, ?, 'Test', ?, ?, 1);
                    """,
                    (login, login, roles[role], manager_id),
                )
                return cur.lastrowid

            self.manager_id = add_agent("mgr.http", "MANAGER")
            self.other_manager_id = add_agent("mgr.other", "MANAGER")
            self.team_agent_id = add_agent("agent.team", "AGENT", self.manager_id)
            self.outside_agent_id = add_agent("agent.outside", "AGENT", self.other_manager_id)
            self.validator_id = add_agent("validator.http", "VALIDATOR")
            self.delegate_id = add_agent("delegate.http", "AGENT")

            self.type_id = conn.execute(
                """
                INSERT INTO types_positions (code_type, libelle, categorie)
                VALUES ('PRESENT', 'Présent au poste', 'PRESENCE');
                """
            ).lastrowid

            def add_position(agent_id, status):
                cur = conn.execute(
                    """
                    INSERT INTO positions_administratives (
                        id_agent, id_type_position, date_debut, date_fin,
                        statut_global, etape_courante, saisi_par
                    ) VALUES (?, ?, ?, ?, ?, 1, ?);
                    """,
                    (agent_id, self.type_id, self.today.isoformat(), self.today.isoformat(), status, self.manager_id),
                )
                position_id = cur.lastrowid
                if status == "EN_ATTENTE":
                    conn.execute(
                        """
                        INSERT INTO validations_suivi (
                            id_position, ordre_etape, id_valideur_attendu, statut_etape
                        ) VALUES (?, 1, ?, 'EN_ATTENTE');
                        """,
                        (position_id, self.manager_id),
                    )
                return position_id

            self.team_position_id = add_position(self.team_agent_id, "VALIDE")
            self.outside_position_id = add_position(self.outside_agent_id, "VALIDE")
            self.pending_position_id = add_position(self.team_agent_id, "EN_ATTENTE")
            self.validator_position_id = add_position(self.validator_id, "VALIDE")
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
    def _headers(client):
        return {"X-CSRF-Token": client.cookies.get("planning_genie_csrf")}

    def test_manager_cannot_decide_request_outside_own_team(self):
        with self._client("mgr.http") as client:
            self._login(client)
            response = client.post(
                f"/api/manager/requests/{self.outside_position_id}/decision",
                json={"action": "VALIDER"},
                headers=self._headers(client),
            )
        self.assertEqual(response.status_code, 404)

    def test_manager_cannot_update_position_outside_own_team(self):
        with self._client("mgr.http") as client:
            self._login(client)
            response = client.patch(
                "/api/manager/planning/position",
                json={
                    "id_position": self.outside_position_id,
                    "version": 1,
                    "code_type": "PRESENT",
                },
                headers=self._headers(client),
            )
        self.assertEqual(response.status_code, 404)

    def test_manager_cannot_transfer_team_position_to_agent_outside_team(self):
        with self._client("mgr.http") as client:
            self._login(client)
            response = client.patch(
                "/api/manager/planning/position",
                json={
                    "id_position": self.team_position_id,
                    "version": 1,
                    "nouvel_agent_id": self.outside_agent_id,
                },
                headers=self._headers(client),
            )
        self.assertEqual(response.status_code, 404)
        with closing(sqlite3.connect(self.db_path)) as conn:
            current_agent = conn.execute(
                "SELECT id_agent FROM positions_administratives WHERE id_position = ?;",
                (self.team_position_id,),
            ).fetchone()[0]
        self.assertEqual(current_agent, self.team_agent_id)

    def test_manager_can_update_position_inside_own_team(self):
        with self._client("mgr.http") as client:
            self._login(client)
            response = client.patch(
                "/api/manager/planning/position",
                json={
                    "id_position": self.team_position_id,
                    "version": 1,
                    "motif": "Modification autorisée",
                },
                headers=self._headers(client),
            )
        self.assertEqual(response.status_code, 200)

    def test_manager_update_rejects_stale_version(self):
        with self._client("mgr.http") as client:
            self._login(client)
            response = client.patch(
                "/api/manager/planning/position",
                json={"id_position": self.team_position_id, "version": 2, "motif": "Obsolète"},
                headers=self._headers(client),
            )
        self.assertEqual(response.status_code, 409)

    def test_bulk_planning_rejects_duplicate_agent_ids(self):
        with self._client("mgr.http") as client:
            self._login(client)
            response = client.post(
                "/api/manager/planning/bulk",
                json={
                    "id_agents": [self.team_agent_id, self.team_agent_id],
                    "date_debut": self.tomorrow.isoformat(),
                    "date_fin": self.tomorrow.isoformat(),
                    "code_type": "PRESENT",
                },
                headers=self._headers(client),
            )
        self.assertEqual(response.status_code, 400)

    def test_bulk_planning_logically_cancels_overlaps_and_preserves_history(self):
        with self._client("mgr.http") as client:
            self._login(client)
            response = client.post(
                "/api/manager/planning/bulk",
                json={
                    "id_agents": [self.team_agent_id],
                    "date_debut": self.today.isoformat(),
                    "date_fin": self.today.isoformat(),
                    "code_type": "PRESENT",
                },
                headers=self._headers(client),
            )

        self.assertEqual(response.status_code, 200, response.text)
        result = response.json()
        self.assertEqual(result["count"], 1)
        self.assertEqual(result["cancelled_count"], 2)
        self.assertCountEqual(result["cancelled_ids"], [self.team_position_id, self.pending_position_id])
        with closing(sqlite3.connect(self.db_path)) as conn:
            old_positions = conn.execute(
                "SELECT id_position, statut_global, version FROM positions_administratives WHERE id_position IN (?, ?) ORDER BY id_position;",
                (self.team_position_id, self.pending_position_id),
            ).fetchall()
            validation = conn.execute(
                "SELECT statut_etape FROM validations_suivi WHERE id_position = ?;",
                (self.pending_position_id,),
            ).fetchone()
            new_position = conn.execute(
                "SELECT statut_global FROM positions_administratives WHERE id_position = ?;",
                (result["ids"][0],),
            ).fetchone()
            cancellation_audits = conn.execute(
                "SELECT COUNT(*) FROM historique_audit WHERE type_action = 'ANNULATION_POSITION' AND id_enregistrement_cible IN (?, ?);",
                (self.team_position_id, self.pending_position_id),
            ).fetchone()[0]
        self.assertEqual([row[1:] for row in old_positions], [("ANNULE", 2), ("ANNULE", 2)])
        self.assertEqual(validation[0], "A_REVOIR")
        self.assertEqual(new_position[0], "VALIDE")
        self.assertEqual(cancellation_audits, 2)

    def test_manager_cannot_delete_position_outside_own_team(self):
        with self._client("mgr.http") as client:
            self._login(client)
            response = client.delete(
                f"/api/manager/planning/position/{self.outside_position_id}?version=1",
                headers=self._headers(client),
            )
        self.assertEqual(response.status_code, 404)

    def test_manager_can_create_position_for_team_agent(self):
        with self._client("mgr.http") as client:
            self._login(client)
            response = client.post(
                "/api/manager/planning/position",
                json={
                    "id_agent": self.team_agent_id,
                    "code_type": "PRESENT",
                    "date_debut": self.tomorrow.isoformat(),
                    "date_fin": self.tomorrow.isoformat(),
                },
                headers=self._headers(client),
            )
        self.assertEqual(response.status_code, 201, response.text)
        with closing(sqlite3.connect(self.db_path)) as conn:
            position = conn.execute(
                "SELECT statut_global, etape_courante FROM positions_administratives WHERE id_position = ?;",
                (response.json()["id_position"],),
            ).fetchone()
            validations = conn.execute(
                "SELECT COUNT(*) FROM validations_suivi WHERE id_position = ?;",
                (response.json()["id_position"],),
            ).fetchone()[0]
        self.assertEqual(tuple(position), ("VALIDE", 0))
        self.assertEqual(validations, 0)

    def test_manager_cannot_create_position_for_agent_outside_team(self):
        with self._client("mgr.http") as client:
            self._login(client)
            response = client.post(
                "/api/manager/planning/position",
                json={
                    "id_agent": self.outside_agent_id,
                    "code_type": "PRESENT",
                    "date_debut": self.tomorrow.isoformat(),
                    "date_fin": self.tomorrow.isoformat(),
                },
                headers=self._headers(client),
            )
        self.assertEqual(response.status_code, 404)

    def test_manager_cancels_position_and_preserves_validation_history(self):
        with self._client("mgr.http") as client:
            self._login(client)
            response = client.delete(
                f"/api/manager/planning/position/{self.pending_position_id}?version=1",
                headers=self._headers(client),
            )
        self.assertEqual(response.status_code, 200, response.text)
        with closing(sqlite3.connect(self.db_path)) as conn:
            position = conn.execute(
                "SELECT statut_global, version FROM positions_administratives WHERE id_position = ?;",
                (self.pending_position_id,),
            ).fetchone()
            validation = conn.execute(
                "SELECT statut_etape FROM validations_suivi WHERE id_position = ?;",
                (self.pending_position_id,),
            ).fetchone()
        self.assertEqual(tuple(position), ("ANNULE", 2))
        self.assertEqual(validation[0], "A_REVOIR")

    def test_manager_cancel_rejects_stale_version(self):
        with self._client("mgr.http") as client:
            self._login(client)
            response = client.delete(
                f"/api/manager/planning/position/{self.team_position_id}?version=2",
                headers=self._headers(client),
            )
        self.assertEqual(response.status_code, 409)

    def test_bulk_planning_rejects_any_agent_outside_team(self):
        with self._client("mgr.http") as client:
            self._login(client)
            response = client.post(
                "/api/manager/planning/bulk",
                json={
                    "id_agents": [self.team_agent_id, self.outside_agent_id],
                    "date_debut": self.tomorrow.isoformat(),
                    "date_fin": self.tomorrow.isoformat(),
                    "code_type": "PRESENT",
                },
                headers=self._headers(client),
            )
        self.assertEqual(response.status_code, 404)
        with closing(sqlite3.connect(self.db_path)) as conn:
            count = conn.execute(
                "SELECT COUNT(*) FROM positions_administratives WHERE date_debut = ?;"
            , (self.tomorrow.isoformat(),)).fetchone()[0]
        self.assertEqual(count, 0)

    def test_validation_only_role_cannot_edit_planning(self):
        with self._client("validator.http") as client:
            self._login(client)
            response = client.patch(
                "/api/manager/planning/position",
                json={"id_position": self.validator_position_id, "version": 1, "code_type": "PRESENT"},
                headers=self._headers(client),
            )
        self.assertEqual(response.status_code, 403)

    def test_validation_only_delegate_can_validate_but_not_edit_planning(self):
        with closing(sqlite3.connect(self.db_path)) as conn:
            conn.execute(
                """
                INSERT INTO suppleances (
                    id_titulaire, id_suppleant, date_debut, date_fin,
                    deleguer_validation, deleguer_planning, actif
                ) VALUES (?, ?, ?, ?, 1, 0, 1);
                """,
                (self.manager_id, self.delegate_id, (self.today - timedelta(days=1)).isoformat(), (self.today + timedelta(days=1)).isoformat()),
            )
            conn.commit()

        with self._client("delegate.http") as client:
            self._login(client)
            headers = self._headers(client)
            denied = client.patch(
                "/api/manager/planning/position",
                json={"id_position": self.team_position_id, "version": 1, "code_type": "PRESENT"},
                headers=headers,
            )
            allowed = client.post(
                f"/api/manager/requests/{self.pending_position_id}/decision",
                json={"action": "VALIDER"},
                headers=headers,
            )

        self.assertEqual(denied.status_code, 403)
        self.assertEqual(allowed.status_code, 200)


    def test_manager_dashboard_page_and_secure_api_are_available(self):
        with self._client("mgr.http") as client:
            self._login(client)
            page = client.get("/dashboard/manager")
            default_page = client.get("/manager")
            manager_page = client.get("/html/manager/manager.html")
            app_script = client.get("/html/manager/js/manager-app.js")
            views_script = client.get("/html/manager/js/manager-views.js")
            utils_script = client.get("/html/manager/js/manager-utils.js")
            partial_statuses = [
                client.get(f"/html/manager/partials/{name}").status_code
                for name in (
                    "header.html", "sidebar.html", "kpis.html", "planning.html",
                    "requests.html", "team-and-settings.html", "tools.html", "modals.html",
                )
            ]
            dashboard = client.get("/api/manager/dashboard")
            places = client.get("/api/manager/places")
        self.assertEqual(page.status_code, 200)
        self.assertIn("Espace Manager", page.text)
        self.assertEqual(default_page.status_code, 200)
        self.assertIn("manager-app.js?v=7", manager_page.text)
        self.assertIn("Espace Manager", default_page.text)
        self.assertEqual(app_script.status_code, 200)
        self.assertEqual(views_script.status_code, 200)
        self.assertEqual(utils_script.status_code, 200)
        self.assertEqual(partial_statuses, [200] * 8)
        self.assertNotIn("as_login", app_script.text)
        self.assertNotIn("as_login", views_script.text)
        self.assertNotIn("as_login", utils_script.text)
        self.assertIn("X-CSRF-Token", app_script.text)
        self.assertIn("ctx-create-position", views_script.text)
        self.assertIn('method = "POST"', app_script.text)
        self.assertIn("?version=", app_script.text)
        self.assertEqual(dashboard.status_code, 200)
        self.assertTrue(dashboard.json()["permissions"]["planning"])
        self.assertIn("team_members", dashboard.json())
        self.assertEqual(places.status_code, 200)
        self.assertIn("places", places.json())

    def test_agent_page_exposes_session_based_manager_switch(self):
        with self._client("mgr.http") as client:
            self._login(client)
            page = client.get("/dashboard/agent")
            script = client.get("/html/agent/js/agent-app.js?v=13")
        self.assertEqual(page.status_code, 200)
        self.assertIn('id="btn-switch-manager"', page.text)
        self.assertIn('href="/manager"', page.text)
        self.assertEqual(script.status_code, 200)
        self.assertIn('fetch("/api/manager/dashboard"', script.text)
        self.assertIn('button.href = "/manager"', script.text)
        self.assertNotIn("as_login", script.text)

    def test_manager_delegations_page_has_separate_route(self):
        with self._client("mgr.http") as client:
            self._login(client)
            page = client.get("/dashboard/manager/suppleances")
        self.assertEqual(page.status_code, 200)
        self.assertIn("Gestion des suppléances", page.text)

    def test_validation_only_manager_can_read_dashboard_but_not_places(self):
        with self._client("validator.http") as client:
            self._login(client)
            dashboard = client.get("/api/manager/dashboard")
            places = client.get("/api/manager/places")
        self.assertEqual(dashboard.status_code, 200)
        self.assertFalse(dashboard.json()["permissions"]["planning"])
        self.assertEqual(places.status_code, 403)


if __name__ == "__main__":
    unittest.main()
