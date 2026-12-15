"""HTTP tests for Manager delegation lifecycle and overlap protection."""
import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path

from fastapi.testclient import TestClient

from app import create_app
from db.connection import DatabaseConnectionManager


class Identity:
    def __init__(self, login):
        self.login = login

    def get_authenticated_login(self, request):
        return self.login


class ManagerDelegationHttpTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "delegations.sqlite"
        self.today = date.today()
        self.end = self.today + timedelta(days=4)
        schema = Path(__file__).resolve().parents[1] / "SQL" / "BDD.sql"
        with closing(sqlite3.connect(self.db_path)) as conn:
            conn.execute("PRAGMA foreign_keys=ON")
            conn.executescript(schema.read_text(encoding="utf-8"))
            manager_role = conn.execute(
                "INSERT INTO roles(code_role,libelle) VALUES('MANAGER','Manager')"
            ).lastrowid
            agent_role = conn.execute(
                "INSERT INTO roles(code_role,libelle) VALUES('AGENT','Agent')"
            ).lastrowid
            def add(login, role, n1=None, active=1):
                return conn.execute(
                    """INSERT INTO agents(login_windows,nom,prenom,id_role,id_responsable_n1,actif)
                       VALUES(?,?, 'Test',?,?,?)""",
                    (login, login, role, n1, active),
                ).lastrowid
            self.manager = add("deleg.manager", manager_role)
            self.other_manager = add("deleg.other", manager_role)
            self.substitute = add("deleg.sub", agent_role)
            self.substitute2 = add("deleg.sub2", agent_role)
            self.inactive = add("deleg.inactive", agent_role, active=0)
            conn.commit()

    def tearDown(self):
        self.tmp.cleanup()

    def client(self, login):
        app = create_app(
            db_manager_override=DatabaseConnectionManager(self.db_path),
            identity_provider=Identity(login),
            public_origin_override="https://planning-genie.test",
        )
        return TestClient(app, base_url="https://planning-genie.test",
                          headers={"Origin":"https://planning-genie.test"})

    @staticmethod
    def headers(client):
        return {"X-CSRF-Token": client.cookies.get("planning_genie_csrf")}

    def login(self, client):
        self.assertEqual(client.post("/api/auth/login").status_code, 200)

    def payload(self, **overrides):
        data = {
            "id_suppleant": self.substitute,
            "date_debut": self.today.isoformat(),
            "date_fin": self.end.isoformat(),
            "deleguer_validation": True,
            "deleguer_planning": False,
        }
        data.update(overrides)
        return data

    def test_rights_are_independent_and_listed(self):
        with self.client("deleg.manager") as client:
            self.login(client)
            created = client.post("/api/manager/delegations", json=self.payload(),
                                  headers=self.headers(client))
            self.assertEqual(created.status_code, 201, created.text)
            listed = client.get("/api/manager/delegations")
        self.assertEqual(listed.status_code, 200)
        row = listed.json()["delegations"][0]
        self.assertEqual(row["deleguer_validation"], 1)
        self.assertEqual(row["deleguer_planning"], 0)

    def test_manager_can_close_delegation_and_history_is_preserved(self):
        with self.client("deleg.manager") as client:
            self.login(client)
            created = client.post("/api/manager/delegations", json=self.payload(),
                                  headers=self.headers(client))
            self.assertEqual(created.status_code, 201, created.text)
            delegation_id = created.json()["id_suppleance"]
            cancelled = client.delete(
                f"/api/manager/delegations/{delegation_id}",
                headers=self.headers(client),
            )
            listed = client.get("/api/manager/delegations")
            repeated = client.delete(
                f"/api/manager/delegations/{delegation_id}",
                headers=self.headers(client),
            )

        self.assertEqual(cancelled.status_code, 200, cancelled.text)
        self.assertTrue(cancelled.json()["cancelled"])
        self.assertEqual(repeated.status_code, 409)
        self.assertEqual(len(listed.json()["delegations"]), 1)
        row = listed.json()["delegations"][0]
        self.assertEqual(row["id_suppleance"], delegation_id)
        self.assertEqual(row["actif"], 0)
        with closing(sqlite3.connect(self.db_path)) as conn:
            actions = conn.execute(
                "SELECT type_action FROM historique_audit WHERE id_enregistrement_cible = ? ORDER BY id_historique;",
                (delegation_id,),
            ).fetchall()
        self.assertEqual([action[0] for action in actions], ["CREATION_SUPPLEANCE", "ANNULATION_SUPPLEANCE"])

    def test_no_rights_is_rejected(self):
        with self.client("deleg.manager") as client:
            self.login(client)
            response = client.post("/api/manager/delegations",
                json=self.payload(deleguer_validation=False, deleguer_planning=False),
                headers=self.headers(client))
        self.assertEqual(response.status_code, 400)

    def test_inactive_substitute_is_rejected(self):
        with self.client("deleg.manager") as client:
            self.login(client)
            response = client.post("/api/manager/delegations",
                json=self.payload(id_suppleant=self.inactive),
                headers=self.headers(client))
        self.assertEqual(response.status_code, 404)

    def test_same_substitute_cannot_overlap_between_titulaires(self):
        with closing(sqlite3.connect(self.db_path)) as conn:
            conn.execute(
                """INSERT INTO suppleances(id_titulaire,id_suppleant,date_debut,date_fin,
                   deleguer_validation,deleguer_planning,actif) VALUES(?,?,?,?,1,0,1)""",
                (self.other_manager, self.substitute, self.today.isoformat(), self.end.isoformat()))
            conn.commit()
        with self.client("deleg.manager") as client:
            self.login(client)
            response = client.post("/api/manager/delegations", json=self.payload(),
                                    headers=self.headers(client))
        self.assertEqual(response.status_code, 409)

    def test_suppléant_cannot_create_or_cancel_delegations(self):
        with closing(sqlite3.connect(self.db_path)) as conn:
            delegation_id = conn.execute(
                """INSERT INTO suppleances(id_titulaire,id_suppleant,date_debut,date_fin,
                   deleguer_validation,deleguer_planning,actif) VALUES(?,?,?,?,1,0,1)""",
                (self.manager, self.substitute, self.today.isoformat(), self.end.isoformat()))
            delegation_id = delegation_id.lastrowid
            conn.commit()
        with self.client("deleg.sub") as client:
            self.login(client)
            response = client.post("/api/manager/delegations", json=self.payload(id_suppleant=self.substitute2),
                                    headers=self.headers(client))
            cancelled = client.delete(
                f"/api/manager/delegations/{delegation_id}",
                headers=self.headers(client),
            )
        self.assertEqual(response.status_code, 403)
        self.assertEqual(cancelled.status_code, 403)
        with closing(sqlite3.connect(self.db_path)) as conn:
            active = conn.execute(
                "SELECT actif FROM suppleances WHERE id_suppleance = ?;",
                (delegation_id,),
            ).fetchone()[0]
        self.assertEqual(active, 1)


    def test_manager_workspace_and_delegation_candidates_are_available(self):
        with self.client("deleg.manager") as client:
            self.login(client)
            page = client.get("/dashboard/manager/suppleances")
            script = client.get("/html/manager/js/delegations-app.js")
            candidates = client.get("/api/manager/delegation-candidates")
        self.assertEqual(page.status_code, 200)
        self.assertIn("Gestion des suppléances", page.text)
        self.assertEqual(script.status_code, 200)
        self.assertIn("planning_genie_csrf", script.text)
        self.assertEqual(candidates.status_code, 200)
        candidate_ids = {row["id_agent"] for row in candidates.json()["candidates"]}
        self.assertIn(self.substitute, candidate_ids)
        self.assertNotIn(self.manager, candidate_ids)

    def test_non_manager_cannot_load_delegation_candidates(self):
        with self.client("deleg.sub") as client:
            self.login(client)
            response = client.get("/api/manager/delegation-candidates")
        self.assertEqual(response.status_code, 403)


if __name__ == "__main__":
    unittest.main()
