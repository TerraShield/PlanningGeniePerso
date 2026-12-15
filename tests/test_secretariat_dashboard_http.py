"""HTTP authorization and read-model tests for the Secretariat dashboard."""

import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import date
from pathlib import Path

from fastapi.testclient import TestClient

from app import create_app
from db.connection import DatabaseConnectionManager


class FakeIdentityProvider:
    def __init__(self, login):
        self.login = login

    def get_authenticated_login(self, request):
        return self.login


class SecretariatDashboardHttpTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp.name) / "secretariat.sqlite"
        schema_path = Path(__file__).resolve().parents[1] / "SQL" / "BDD.sql"
        with closing(sqlite3.connect(self.db_path)) as conn:
            conn.execute("PRAGMA foreign_keys=ON")
            conn.executescript(schema_path.read_text(encoding="utf-8"))
            secretary_role = conn.execute(
                "INSERT INTO roles(code_role,libelle) VALUES('SECRETARIAT','Secrétariat')"
            ).lastrowid
            agent_role = conn.execute(
                "INSERT INTO roles(code_role,libelle) VALUES('AGENT','Agent')"
            ).lastrowid
            service_id = conn.execute(
                "INSERT INTO services(nom_service,code_section) VALUES('Service Démo','S1')"
            ).lastrowid
            conn.execute(
                "INSERT INTO agents(login_windows,nom,prenom,id_role) VALUES('secretariat.http','Secrétariat','Test',?)",
                (secretary_role,),
            )
            self.agent_id = conn.execute(
                """INSERT INTO agents(login_windows,nom,prenom,id_role,id_service,matricule)
                   VALUES('agent.secretariat','Martin','Alice',?,?,?)""",
                (agent_role, service_id, "MAT-001"),
            ).lastrowid
            conn.execute(
                """INSERT INTO agents(login_windows,nom,prenom,id_role,id_service,matricule)
                   VALUES('agent.other','Durand','Bob',?,?,?)""",
                (agent_role, service_id, "MAT-002"),
            )
            self.present_id = conn.execute(
                "INSERT INTO types_positions(code_type,libelle,categorie) VALUES('PRESENT','Présent','PRESENCE')"
            ).lastrowid
            self.mission_id = conn.execute(
                "INSERT INTO types_positions(code_type,libelle,categorie) VALUES('MISSION','Mission','ACTIVITE_EXT')"
            ).lastrowid
            today = date.today().isoformat()
            conn.execute(
                """INSERT INTO positions_administratives
                   (id_agent,id_type_position,date_debut,date_fin,statut_global,saisi_par)
                   VALUES(?,?,?,?, 'VALIDE', (SELECT id_agent FROM agents WHERE login_windows='secretariat.http'))""",
                (self.agent_id, self.present_id, today, today),
            )
            conn.execute(
                """INSERT INTO positions_administratives
                   (id_agent,id_type_position,date_debut,date_fin,statut_global,saisi_par)
                   VALUES(?,?,?,?, 'VALIDE', (SELECT id_agent FROM agents WHERE login_windows='secretariat.http'))""",
                (self.agent_id, self.mission_id, today, today),
            )
            conn.commit()

    def tearDown(self):
        self.temp.cleanup()

    def client(self, login):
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

    def test_secretariat_page_api_and_client_script_are_served_without_as_login(self):
        with self.client("secretariat.http") as client:
            page = client.get("/secretariat")
            self.assertEqual(client.post("/api/auth/login").status_code, 200)
            script = client.get("/html/secretariat/js/secretariat-app.js")
        self.assertEqual(page.status_code, 200)
        self.assertIn("secretariat-app.js?v=1", page.text)
        self.assertEqual(script.status_code, 200)
        self.assertNotIn("as_login", page.text + script.text)

    def test_secretariat_overview_uses_session_and_real_schema(self):
        with self.client("secretariat.http") as client:
            self.assertEqual(client.post("/api/auth/login").status_code, 200)
            response = client.get(f"/api/secretariat/overview?month={date.today():%Y-%m}")
        self.assertEqual(response.status_code, 200, response.text)
        data = response.json()
        self.assertEqual(len(data["agents"]), 3)
        self.assertEqual(len(data["positions"]), 2)
        self.assertEqual(len(data["anomalies"]), 1)
        self.assertEqual(data["anomalies"][0]["id_agent"], self.agent_id)
        self.assertNotIn("intitule", data["positions"][0])
        self.assertEqual(len(data["rationnaire_s1"]), 5)

    def test_agent_role_cannot_read_secretariat_overview(self):
        with self.client("agent.secretariat") as client:
            self.assertEqual(client.post("/api/auth/login").status_code, 200)
            response = client.get("/api/secretariat/overview")
        self.assertEqual(response.status_code, 403)

    def test_overview_requires_an_authenticated_session(self):
        with self.client("secretariat.http") as client:
            response = client.get("/api/secretariat/overview")
        self.assertEqual(response.status_code, 401)

    def test_overview_rejects_invalid_month(self):
        with self.client("secretariat.http") as client:
            self.assertEqual(client.post("/api/auth/login").status_code, 200)
            response = client.get("/api/secretariat/overview?month=2026-13")
        self.assertEqual(response.status_code, 400)

    def test_overview_filters_by_search_without_changing_auth_scope(self):
        with self.client("secretariat.http") as client:
            self.assertEqual(client.post("/api/auth/login").status_code, 200)
            response = client.get("/api/secretariat/overview?search=Alice")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual([row["id_agent"] for row in response.json()["agents"]], [self.agent_id])
