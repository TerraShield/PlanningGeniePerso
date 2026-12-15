"""HTTP tests for the Manager collective-catering forecast."""

import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path

from fastapi.testclient import TestClient

from app import create_app
from db.connection import DatabaseConnectionManager


class FakeIdentityProvider:
    def __init__(self, login):
        self.login = login

    def get_authenticated_login(self, request):
        return self.login


class ManagerRationnaireHttpTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "rationnaire.sqlite"
        self.today = date.today()
        self.next_monday = self.today + timedelta(days=7 - self.today.weekday())
        self.days = [(self.next_monday + timedelta(days=i)).isoformat() for i in range(5)]
        self._initialize_database()

    def tearDown(self):
        self.temp_dir.cleanup()

    def _initialize_database(self):
        schema = Path(__file__).resolve().parents[1] / "SQL" / "BDD.sql"
        with closing(sqlite3.connect(self.db_path)) as conn:
            conn.execute("PRAGMA foreign_keys = ON;")
            conn.executescript(schema.read_text(encoding="utf-8"))

            manager_role = conn.execute(
                "INSERT INTO roles (code_role, libelle) VALUES ('MANAGER', 'Manager');"
            ).lastrowid
            agent_role = conn.execute(
                "INSERT INTO roles (code_role, libelle) VALUES ('AGENT', 'Agent');"
            ).lastrowid

            def add_agent(login, role_id, manager_id=None):
                return conn.execute(
                    """
                    INSERT INTO agents (
                        login_windows, nom, prenom, id_role, id_responsable_n1, actif
                    ) VALUES (?, ?, 'Test', ?, ?, 1);
                    """,
                    (login, login, role_id, manager_id),
                ).lastrowid

            self.manager_id = add_agent("rationnaire.manager", manager_role)
            other_manager_id = add_agent("rationnaire.other.manager", manager_role)
            self.delegate_id = add_agent("rationnaire.delegate", agent_role)
            agents = {
                name: add_agent(f"rationnaire.{name}", agent_role, self.manager_id)
                for name in ("present", "stage_base", "stage_outside", "mission", "excluded", "latest")
            }
            self.team_agent_ids = agents
            outside_agent_id = add_agent("rationnaire.outside", agent_role, other_manager_id)

            types = {}
            for code, label in (
                ("PRESENT", "Présent au poste"),
                ("STAGE", "Stage"),
                ("MISSION", "Mission"),
            ):
                types[code] = conn.execute(
                    """
                    INSERT INTO types_positions (code_type, libelle, categorie)
                    VALUES (?, ?, 'TEST');
                    """,
                    (code, label),
                ).lastrowid

            self.type_ids = types

            def add_position(agent_id, code, day, location=None, status="VALIDE"):
                conn.execute(
                    """
                    INSERT INTO positions_administratives (
                        id_agent, id_type_position, date_debut, date_fin,
                        emplacement, statut_global, saisi_par
                    ) VALUES (?, ?, ?, ?, ?, ?, ?);
                    """,
                    (agent_id, types[code], day, day, location, status, self.manager_id),
                )

            add_position(agents["present"], "PRESENT", self.days[0])
            add_position(agents["stage_base"], "STAGE", self.days[1], "Angers (49000)")
            add_position(agents["stage_outside"], "STAGE", self.days[2], "Nantes (44000)")
            add_position(agents["mission"], "MISSION", self.days[3])
            add_position(agents["excluded"], "PRESENT", self.days[4])

            # The last position by id wins for an agent/day, as in Benjamin's
            # original calculation: the PRESENT position supersedes MISSION.
            add_position(agents["latest"], "MISSION", self.days[0])
            add_position(agents["latest"], "PRESENT", self.days[0])

            # This person is outside the manager's team and must not be counted.
            add_position(outside_agent_id, "PRESENT", self.days[0])
            conn.execute(
                "INSERT INTO repas_exclusions (id_agent, date_jour, motif) VALUES (?, ?, ?);",
                (agents["excluded"], self.days[4], "Repas personnel"),
            )
            conn.commit()

    def _client(self):
        application = create_app(
            db_manager_override=DatabaseConnectionManager(self.db_path),
            identity_provider=FakeIdentityProvider("rationnaire.manager"),
            public_origin_override="https://planning-genie.test",
        )
        return TestClient(
            application,
            base_url="https://planning-genie.test",
            headers={"Origin": "https://planning-genie.test"},
        )

    def test_dashboard_returns_s1_forecast_with_business_rules_and_exclusions(self):
        with self._client() as client:
            login = client.post("/api/auth/login")
            self.assertEqual(login.status_code, 200)
            response = client.get("/api/manager/dashboard")

        self.assertEqual(response.status_code, 200)
        forecast = response.json()["rationnaire_s1"]
        self.assertEqual(len(forecast), 5)
        self.assertEqual([row["date"] for row in forecast], self.days)
        self.assertEqual([row["jour"] for row in forecast], [
            "Lundi", "Mardi", "Mercredi", "Jeudi", "Vendredi"
        ])

        # Six agents belong to the manager's team; the outside agent is excluded.
        self.assertTrue(all(row["effectif_total"] == 6 for row in forecast))
        self.assertEqual([row["repas_prevus"] for row in forecast], [2, 1, 0, 0, 0])
        self.assertEqual([row["taux_presence"] for row in forecast], [33, 17, 0, 0, 0])

    def test_dashboard_counts_present_agents_for_today_with_latest_position_and_team_scope(self):
        today = self.today.isoformat()
        with closing(sqlite3.connect(self.db_path)) as conn:
            def add_position(agent_id, code, status="VALIDE"):
                conn.execute(
                    """
                    INSERT INTO positions_administratives (
                        id_agent, id_type_position, date_debut, date_fin,
                        statut_global, saisi_par
                    ) VALUES (?, ?, ?, ?, ?, ?);
                    """,
                    (
                        agent_id,
                        self.type_ids[code],
                        today,
                        today,
                        status,
                        self.manager_id,
                    ),
                )

            add_position(self.team_agent_ids["present"], "PRESENT")
            add_position(self.team_agent_ids["stage_base"], "STAGE")
            add_position(self.team_agent_ids["stage_outside"], "PRESENT")
            add_position(self.team_agent_ids["stage_outside"], "MISSION")
            add_position(self.team_agent_ids["mission"], "PRESENT", "REFUSE")
            add_position(self.team_agent_ids["excluded"], "PRESENT", "ANNULE")
            add_position(self.team_agent_ids["latest"], "MISSION")
            add_position(self.team_agent_ids["latest"], "PRESENT")
            conn.commit()

        with self._client() as client:
            login = client.post("/api/auth/login")
            self.assertEqual(login.status_code, 200)
            response = client.get("/api/manager/dashboard")

        self.assertEqual(response.status_code, 200)
        kpis = response.json()["kpis"]
        self.assertEqual(kpis["total_equipe"], 6)
        self.assertEqual(kpis["presents_aujourd_hui"], 2)

    def test_active_delegate_receives_only_the_titular_team_forecast(self):
        with closing(sqlite3.connect(self.db_path)) as conn:
            conn.execute(
                """
                INSERT INTO positions_administratives (
                    id_agent, id_type_position, date_debut, date_fin,
                    statut_global, saisi_par
                ) VALUES (?, ?, ?, ?, 'VALIDE', ?);
                """,
                (
                    self.team_agent_ids["present"],
                    self.type_ids["PRESENT"],
                    self.today.isoformat(),
                    self.today.isoformat(),
                    self.manager_id,
                ),
            )
            conn.execute(
                """
                INSERT INTO suppleances (
                    id_titulaire, id_suppleant, date_debut, date_fin,
                    deleguer_validation, deleguer_planning, actif
                ) VALUES (?, ?, ?, ?, 0, 1, 1);
                """,
                (
                    self.manager_id,
                    self.delegate_id,
                    (self.today - timedelta(days=1)).isoformat(),
                    (self.today + timedelta(days=30)).isoformat(),
                ),
            )
            conn.commit()

        application = create_app(
            db_manager_override=DatabaseConnectionManager(self.db_path),
            identity_provider=FakeIdentityProvider("rationnaire.delegate"),
            public_origin_override="https://planning-genie.test",
        )
        with TestClient(
            application,
            base_url="https://planning-genie.test",
            headers={"Origin": "https://planning-genie.test"},
        ) as client:
            login = client.post("/api/auth/login")
            self.assertEqual(login.status_code, 200)
            response = client.get("/api/manager/dashboard")

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["id_titulaire_effectif"], self.manager_id)
        self.assertTrue(payload["suppleance_en_cours"]["delegated"])
        self.assertEqual(payload["rationnaire_s1"][0]["effectif_total"], 6)
        self.assertEqual(payload["rationnaire_s1"][0]["repas_prevus"], 2)
        self.assertEqual(payload["kpis"]["presents_aujourd_hui"], 1)
        self.assertEqual(payload["kpis"]["total_equipe"], 6)

    def test_manager_rationnaire_navigation_and_scripts_are_served(self):
        with self._client() as client:
            login = client.post("/api/auth/login")
            self.assertEqual(login.status_code, 200)
            page = client.get("/dashboard/manager")
            sidebar = client.get("/html/manager/partials/sidebar.html")
            app_script = client.get("/html/manager/js/manager-app.js?v=4")
            views_script = client.get("/html/manager/js/manager-views.js?v=4")
            kpis_partial = client.get("/html/manager/partials/kpis.html")

        self.assertEqual(page.status_code, 200)
        center_start = page.text.index('<div id="mgr-center-tiles"')
        rationnaire_slot = page.text.index('id="mgr-rationnaire-slot"')
        center_end = page.text.index("</div>", rationnaire_slot)
        self.assertLess(center_start, rationnaire_slot)
        self.assertLess(rationnaire_slot, center_end)
        self.assertEqual(sidebar.status_code, 200)
        self.assertIn('data-nav="rationnaire"', sidebar.text)
        self.assertEqual(app_script.status_code, 200)
        self.assertIn("renderRationnaire", app_script.text)
        self.assertEqual(views_script.status_code, 200)
        self.assertIn("export function renderRationnaire", views_script.text)
        self.assertEqual(kpis_partial.status_code, 200)
        self.assertIn('id="kpi-presents"', kpis_partial.text)
        self.assertIn("kpis?.presents_aujourd_hui", views_script.text)

    def test_agent_without_manager_access_cannot_read_forecast(self):
        application = create_app(
            db_manager_override=DatabaseConnectionManager(self.db_path),
            identity_provider=FakeIdentityProvider("rationnaire.present"),
            public_origin_override="https://planning-genie.test",
        )
        with TestClient(
            application,
            base_url="https://planning-genie.test",
            headers={"Origin": "https://planning-genie.test"},
        ) as client:
            login = client.post("/api/auth/login")
            self.assertEqual(login.status_code, 200)
            response = client.get("/api/manager/dashboard")
        self.assertEqual(response.status_code, 403)


if __name__ == "__main__":
    unittest.main()
