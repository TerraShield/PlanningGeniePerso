"""HTTP tests for the administration API security and core mutations."""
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


class AdminHttpTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp.name) / "admin.sqlite"
        schema = Path(__file__).resolve().parents[1] / "SQL" / "BDD.sql"
        with closing(sqlite3.connect(self.db_path)) as conn:
            conn.execute("PRAGMA foreign_keys=ON")
            conn.executescript(schema.read_text(encoding="utf-8"))
            self.admin_role = conn.execute(
                "INSERT INTO roles(code_role,libelle,acces_admin) VALUES('ADMIN','Administrateur',1)"
            ).lastrowid
            self.agent_role = conn.execute(
                "INSERT INTO roles(code_role,libelle) VALUES('AGENT','Agent')"
            ).lastrowid
            self.admin_id = conn.execute(
                """INSERT INTO agents(login_windows,nom,prenom,id_role,actif)
                   VALUES('admin.http','Admin','Test',?,1)""", (self.admin_role,)
            ).lastrowid
            self.agent_id = conn.execute(
                """INSERT INTO agents(login_windows,nom,prenom,id_role,actif)
                   VALUES('agent.http','Agent','Test',?,1)""", (self.agent_role,)
            ).lastrowid
            self.type_id = conn.execute(
                """INSERT INTO types_positions(code_type,libelle,categorie)
                   VALUES('PRESENT','Présent','PRESENCE')"""
            ).lastrowid
            conn.commit()

    def tearDown(self):
        self.temp.cleanup()

    def client(self, login):
        app = create_app(
            db_manager_override=DatabaseConnectionManager(self.db_path),
            identity_provider=FakeIdentityProvider(login),
            public_origin_override="https://planning-genie.test",
        )
        return TestClient(app, base_url="https://planning-genie.test",
                          headers={"Origin": "https://planning-genie.test"})

    @staticmethod
    def login(client):
        response = client.post("/api/auth/login")
        if response.status_code != 200:
            raise AssertionError(response.text)

    @staticmethod
    def csrf(client):
        return {"X-CSRF-Token": client.cookies.get("planning_genie_csrf")}

    def test_admin_page_and_script_are_served(self):
        with self.client("admin.http") as client:
            page = client.get("/admin")
            script = client.get("/html/admin/js/admin-app.js")
        self.assertEqual(page.status_code, 200)
        self.assertIn("admin-app.js", page.text)
        self.assertIn('id="admin-spa-file-input" type="file" accept=".csv,.xlsx" multiple', page.text)
        self.assertIn('id="admin-rationnaire-file-input" type="file" accept=".csv,.xlsx" multiple', page.text)
        self.assertEqual(script.status_code, 200)
        self.assertNotIn("as_login", script.text)

    def test_admin_dashboard_requires_admin_permission(self):
        with self.client("agent.http") as client:
            self.login(client)
            response = client.get("/api/admin/dashboard")
        self.assertEqual(response.status_code, 403)

    def test_admin_dashboard_returns_expected_collections(self):
        with self.client("admin.http") as client:
            self.login(client)
            response = client.get("/api/admin/dashboard")
        self.assertEqual(response.status_code, 200)
        data = response.json()
        for key in ("kpis", "agents", "services", "roles", "types_positions",
                    "lieux", "absence_requests", "audit", "rationnaire_s1"):
            self.assertIn(key, data)

    def test_admin_mutation_requires_csrf(self):
        with self.client("admin.http") as client:
            self.login(client)
            response = client.post("/api/admin/lieux", json={"libelle": "Tours"})
        self.assertEqual(response.status_code, 403)

    def test_admin_can_create_place_and_audit_is_written(self):
        with self.client("admin.http") as client:
            self.login(client)
            response = client.post("/api/admin/lieux", json={"libelle": "Tours"},
                                   headers=self.csrf(client))
        self.assertEqual(response.status_code, 201)
        with closing(sqlite3.connect(self.db_path)) as conn:
            self.assertEqual(conn.execute(
                "SELECT COUNT(*) FROM lieux_autorises WHERE libelle='Tours'"
            ).fetchone()[0], 1)
            self.assertEqual(conn.execute(
                "SELECT COUNT(*) FROM historique_audit WHERE type_action='CREATION_LIEU'"
            ).fetchone()[0], 1)

    def test_admin_cannot_force_position_for_inactive_agent(self):
        with closing(sqlite3.connect(self.db_path)) as conn:
            conn.execute("UPDATE agents SET actif=0 WHERE id_agent=?", (self.agent_id,))
            conn.commit()
        with self.client("admin.http") as client:
            self.login(client)
            response = client.post("/api/admin/positions/force", json={
                "id_agent": self.agent_id, "id_type_position": self.type_id,
                "date_debut": "2026-12-15", "date_fin": "2026-12-15",
            }, headers=self.csrf(client))
        self.assertEqual(response.status_code, 404)

    def test_admin_csv_import_creates_agent_atomically(self):
        with self.client("admin.http") as client:
            self.login(client)
            response = client.post(
                "/api/admin/agents/import-csv",
                files={"file": ("agents.csv", "login_windows;nom;prenom;grade\nnew.agent;Nouveau;Test;CPL\n", "text/csv")},
                headers=self.csrf(client),
            )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["created"], 1)
        with closing(sqlite3.connect(self.db_path)) as conn:
            self.assertEqual(conn.execute(
                "SELECT COUNT(*) FROM agents WHERE login_windows='new.agent'"
            ).fetchone()[0], 1)
            self.assertEqual(conn.execute(
                "SELECT g.code_grade FROM agents a JOIN grades g ON g.id_grade=a.id_grade WHERE a.login_windows='new.agent'"
            ).fetchone()[0], "CPL")
            self.assertEqual(conn.execute(
                "SELECT r.code_role FROM agents a JOIN roles r ON r.id_role=a.id_role WHERE a.login_windows='new.agent'"
            ).fetchone()[0], "AGENT")

    def test_admin_agent_csv_import_accepts_multiple_files(self):
        with self.client("admin.http") as client:
            self.login(client)
            response = client.post(
                "/api/admin/agents/import-csv",
                files=[
                    ("file", ("agents-a.csv", "login_windows;nom;prenom\nnew.agent.a;Nouveau;Alice\n", "text/csv")),
                    ("file", ("agents-b.csv", "login_windows;nom;prenom\nnew.agent.b;Nouveau;Bob\n", "text/csv")),
                ],
                headers=self.csrf(client),
            )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["created"], 2)
        self.assertEqual(response.json()["files_processed"], 2)
        with closing(sqlite3.connect(self.db_path)) as conn:
            self.assertEqual(conn.execute(
                "SELECT COUNT(*) FROM agents WHERE login_windows IN ('new.agent.a','new.agent.b')"
            ).fetchone()[0], 2)

    def test_admin_agent_csv_multi_file_import_is_atomic(self):
        with self.client("admin.http") as client:
            self.login(client)
            response = client.post(
                "/api/admin/agents/import-csv",
                files=[
                    ("file", ("agents-valid.csv", "login_windows;nom;prenom\nnew.agent.atomic;Nouveau;Alice\n", "text/csv")),
                    ("file", ("agents-invalid.csv", "login_windows;nom;prenom;service\nnew.agent.invalid;Nouveau;Bob;SERVICE_INCONNU\n", "text/csv")),
                ],
                headers=self.csrf(client),
            )
        self.assertEqual(response.status_code, 422, response.text)
        self.assertIn("agents-invalid.csv", response.text)
        with closing(sqlite3.connect(self.db_path)) as conn:
            self.assertEqual(conn.execute(
                "SELECT COUNT(*) FROM agents WHERE login_windows IN ('new.agent.atomic','new.agent.invalid')"
            ).fetchone()[0], 0)

    def test_agent_csv_import_keeps_existing_values_when_optional_fields_are_blank(self):
        with closing(sqlite3.connect(self.db_path)) as conn:
            service_id = conn.execute(
                "INSERT INTO services(nom_service,code_section) VALUES('Service Test','ST')"
            ).lastrowid
            grade_id = conn.execute(
                "SELECT id_grade FROM grades WHERE code_grade='CPL'"
            ).fetchone()[0]
            conn.execute(
                "UPDATE agents SET id_service=?,id_grade=?,actif=0 WHERE id_agent=?",
                (service_id, grade_id, self.agent_id),
            )
            conn.commit()

        with self.client("admin.http") as client:
            self.login(client)
            response = client.post(
                "/api/admin/agents/import-csv",
                files={"file": ("agents.csv", "login_windows;nom;prenom;role;service;grade;actif\nagent.http;Agent;Test;;;;\n", "text/csv")},
                headers=self.csrf(client),
            )
        self.assertEqual(response.status_code, 200, response.text)
        with closing(sqlite3.connect(self.db_path)) as conn:
            row = conn.execute(
                "SELECT id_role,id_service,id_grade,actif FROM agents WHERE id_agent=?",
                (self.agent_id,),
            ).fetchone()
            self.assertEqual(row, (self.agent_role, service_id, grade_id, 0))

    def test_admin_csv_import_rejects_unknown_service_without_partial_write(self):
        with self.client("admin.http") as client:
            self.login(client)
            response = client.post(
                "/api/admin/agents/import-csv",
                files={"file": ("agents.csv", "login_windows;nom;prenom;service\nnew.agent;Nouveau;Test;SERVICE_INCONNU\n", "text/csv")},
                headers=self.csrf(client),
            )
        self.assertEqual(response.status_code, 422)
        with closing(sqlite3.connect(self.db_path)) as conn:
            self.assertEqual(conn.execute(
                "SELECT COUNT(*) FROM agents WHERE login_windows='new.agent'"
            ).fetchone()[0], 0)

    def test_agent_csv_export_round_trips_through_the_importer(self):
        with self.client("admin.http") as client:
            self.login(client)
            exported = client.get("/api/admin/agents/export-csv")
            self.assertEqual(exported.status_code, 200)
            self.assertIn("attachment; filename=\"agents-planninggenie.csv\"", exported.headers["content-disposition"])
            csv_text = exported.content.decode("utf-8-sig")
            self.assertTrue(csv_text.startswith("login_windows;nom;prenom;matricule;email;grade;"))
            imported = client.post(
                "/api/admin/agents/import-csv",
                files={"file": ("agents.csv", csv_text, "text/csv")},
                headers=self.csrf(client),
            )
        self.assertEqual(imported.status_code, 200, imported.text)
        self.assertEqual(imported.json()["created"], 0)
        self.assertEqual(imported.json()["updated"], 2)

    def test_agent_csv_export_requires_admin_permission(self):
        with self.client("agent.http") as client:
            self.login(client)
            response = client.get("/api/admin/agents/export-csv")
        self.assertEqual(response.status_code, 403)

    def test_admin_can_change_agent_role(self):
        with self.client("admin.http") as client:
            self.login(client)
            response = client.patch(f"/api/admin/agents/{self.agent_id}/role",
                                    json={"code_role": "ADMIN"},
                                    headers=self.csrf(client))
        self.assertEqual(response.status_code, 200)
        with closing(sqlite3.connect(self.db_path)) as conn:
            role_code = conn.execute(
                """SELECT r.code_role FROM agents a JOIN roles r ON r.id_role=a.id_role
                   WHERE a.id_agent=?""", (self.agent_id,)
            ).fetchone()[0]
        self.assertEqual(role_code, "ADMIN")
