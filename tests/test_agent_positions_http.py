"""HTTP tests for agent planning update and cancellation routes."""

import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path

from fastapi.testclient import TestClient

from app import create_app
from db.connection import DatabaseConnectionManager
from services.position_service import PositionService
from auth.http_security import CSRF_COOKIE_NAME


class FakeIdentityProvider:
    def __init__(self, login):
        self.login = login

    def get_authenticated_login(self, request):
        return self.login


class AgentPositionHttpTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "agent-position-http.sqlite"
        self.manager = DatabaseConnectionManager(self.db_path)
        self._initialize_database()
        self.app = create_app(
            db_manager_override=self.manager,
            identity_provider=FakeIdentityProvider("agent.http"),
            public_origin_override="https://planning-genie.test",
        )
        self.client = TestClient(
            self.app,
            base_url="https://planning-genie.test",
            headers={"Origin": "https://planning-genie.test"},
        )
        login = self.client.post("/api/auth/login")
        self.assertEqual(login.status_code, 200)
        self.csrf = self.client.cookies.get(CSRF_COOKIE_NAME)

    def tearDown(self):
        self.client.close()
        self.temp_dir.cleanup()

    def _initialize_database(self):
        schema_path = Path(__file__).resolve().parents[1] / "SQL" / "BDD.sql"
        with closing(sqlite3.connect(self.db_path)) as conn:
            conn.execute("PRAGMA foreign_keys = ON;")
            conn.executescript(schema_path.read_text(encoding="utf-8"))
            conn.execute("INSERT INTO roles (code_role, libelle) VALUES ('MANAGER', 'Manager');")
            conn.execute("INSERT INTO roles (code_role, libelle) VALUES ('AGENT', 'Agent');")
            service_id = conn.execute(
                "INSERT INTO services (nom_service) VALUES ('Service HTTP');"
            ).lastrowid
            manager_role = conn.execute(
                "SELECT id_role FROM roles WHERE code_role = 'MANAGER';"
            ).fetchone()[0]
            agent_role = conn.execute(
                "SELECT id_role FROM roles WHERE code_role = 'AGENT';"
            ).fetchone()[0]
            manager_id = conn.execute(
                """
                INSERT INTO agents (matricule, login_windows, nom, prenom, id_role, id_service, actif)
                VALUES ('MGRHTTP', 'manager.http', 'Manager', 'Test', ?, ?, 1);
                """,
                (manager_role, service_id),
            ).lastrowid
            agent_id = conn.execute(
                """
                INSERT INTO agents (
                    matricule, login_windows, nom, prenom, id_role, id_service,
                    id_responsable_n1, actif
                ) VALUES ('AGTHTTP', 'agent.http', 'Agent', 'Test', ?, ?, ?, 1);
                """,
                (agent_role, service_id, manager_id),
            ).lastrowid
            conn.execute(
                """
                INSERT INTO agents (
                    matricule, login_windows, nom, prenom, id_role, id_service,
                    id_responsable_n1, actif
                ) VALUES ('OTHHTTP', 'other.http', 'Other', 'Test', ?, ?, ?, 1);
                """,
                (agent_role, service_id, manager_id),
            )
            workflow_id = conn.execute(
                "INSERT INTO workflows (nom_workflow, description) VALUES ('Workflow HTTP', 'Test');"
            ).lastrowid
            conn.execute(
                """
                INSERT INTO workflow_etapes (id_workflow, ordre_etape, type_valideur)
                VALUES (?, 1, 'N+1');
                """,
                (workflow_id,),
            )
            conn.execute(
                """
                INSERT INTO types_positions (
                    code_type, libelle, categorie, necessite_validation,
                    id_workflow_defaut, actif
                ) VALUES ('MISSION', 'Mission', 'ACTIVITE', 1, ?, 1);
                """,
                (workflow_id,),
            )
            conn.commit()
        self.agent_id = agent_id
        self.manager_id = manager_id

    def _create_position(self):
        with self.manager.connect(immediate=True) as conn:
            return PositionService(conn).create_position(
                agent={
                    "id_agent": self.agent_id,
                    "id_responsable_n1": self.manager_id,
                },
                code_type="MISSION",
                date_debut=date.today() + timedelta(days=30),
                date_fin=date.today() + timedelta(days=30),
                motif="Mission initiale",
            )["id_position"]

    def _mutation_headers(self):
        return {"X-CSRF-Token": self.csrf}

    def test_create_planning_position_is_immediate_without_validation(self):
        response = self.client.post(
            "/api/agent/planning/position",
            headers=self._mutation_headers(),
            json={
                "code_type": "MISSION",
                "date_debut": (date.today() + timedelta(days=32)).isoformat(),
                "date_fin": (date.today() + timedelta(days=32)).isoformat(),
                "demi_journee_debut": "MATIN",
                "demi_journee_fin": "APRES_MIDI",
                "motif": "Mission saisie directement",
            },
        )
        self.assertEqual(response.status_code, 201, response.text)
        self.assertEqual(response.json()["statut_global"], "VALIDE")
        self.assertFalse(response.json()["necessite_validation"])
        with self.manager.connect() as conn:
            row = conn.execute(
                "SELECT statut_global, etape_courante FROM positions_administratives WHERE id_position = ?;",
                (response.json()["id_position"],),
            ).fetchone()
            validation_count = conn.execute(
                "SELECT COUNT(*) FROM validations_suivi WHERE id_position = ?;",
                (response.json()["id_position"],),
            ).fetchone()[0]
        self.assertEqual(tuple(row), ("VALIDE", 0))
        self.assertEqual(validation_count, 0)

    def test_create_planning_position_rejects_exceptional_absence_type(self):
        with self.manager.connect(immediate=True) as conn:
            conn.execute(
                """
                INSERT INTO types_positions (
                    code_type, libelle, categorie, necessite_validation, actif
                ) VALUES ('ABS_EXCEPTIONNELLE', 'Absence exceptionnelle', 'ABSENCE_EXCEPTIONNELLE', 1, 1);
                """
            )
        response = self.client.post(
            "/api/agent/planning/position",
            headers=self._mutation_headers(),
            json={
                "code_type": "ABS_EXCEPTIONNELLE",
                "date_debut": (date.today() + timedelta(days=33)).isoformat(),
                "date_fin": (date.today() + timedelta(days=33)).isoformat(),
                "motif": "Absence exceptionnelle",
            },
        )
        self.assertEqual(response.status_code, 400, response.text)
        self.assertIn("Mes demandes", response.json()["detail"])

    def test_patch_updates_owned_position_without_restarting_validation(self):
        position_id = self._create_position()
        response = self.client.patch(
            f"/api/agent/planning/position/{position_id}",
            headers=self._mutation_headers(),
            json={
                "version": 1,
                "code_type": "MISSION",
                "date_debut": (date.today() + timedelta(days=31)).isoformat(),
                "date_fin": (date.today() + timedelta(days=31)).isoformat(),
                "demi_journee_debut": "MATIN",
                "demi_journee_fin": "APRES_MIDI",
                "motif": "Mission modifiée",
                "emplacement": None,
            },
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["statut_global"], "EN_ATTENTE")
        self.assertEqual(response.json()["version"], 2)
        with self.manager.connect() as conn:
            validation_count = conn.execute(
                "SELECT COUNT(*) FROM validations_suivi WHERE id_position = ?;",
                (position_id,),
            ).fetchone()[0]
        self.assertEqual(validation_count, 1)

    def test_delete_cancels_position_without_physical_deletion(self):
        position_id = self._create_position()
        response = self.client.delete(
            f"/api/agent/planning/position/{position_id}?version=1",
            headers=self._mutation_headers(),
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["statut_global"], "ANNULE")
        with self.manager.connect() as conn:
            row = conn.execute(
                "SELECT statut_global FROM positions_administratives WHERE id_position = ?;",
                (position_id,),
            ).fetchone()
        self.assertEqual(row["statut_global"], "ANNULE")

    def test_mutation_requires_csrf_token(self):
        position_id = self._create_position()
        response = self.client.delete(
            f"/api/agent/planning/position/{position_id}?version=1"
        )
        self.assertEqual(response.status_code, 403)

    def test_agent_cannot_modify_another_agents_position(self):
        position_id = self._create_position()
        with self.manager.connect(immediate=True) as conn:
            other_login = conn.execute(
                "SELECT login_windows FROM agents WHERE login_windows = 'other.http';"
            ).fetchone()["login_windows"]
        self.app.state.identity_provider = FakeIdentityProvider(other_login)
        other_client = TestClient(
            self.app,
            base_url="https://planning-genie.test",
            headers={"Origin": "https://planning-genie.test"},
        )
        try:
            other_client.post("/api/auth/login")
            token = other_client.cookies.get(CSRF_COOKIE_NAME)
            response = other_client.delete(
                f"/api/agent/planning/position/{position_id}?version=1",
                headers={"X-CSRF-Token": token},
            )
            self.assertEqual(response.status_code, 404)
        finally:
            other_client.close()


if __name__ == "__main__":
    unittest.main()
