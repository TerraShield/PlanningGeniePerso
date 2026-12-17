"""Admin-only notification settings and test-send HTTP coverage."""

import sqlite3
import tempfile
import unittest
import os
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from app import create_app
from db.connection import DatabaseConnectionManager


class FakeIdentityProvider:
    def __init__(self, login):
        self.login = login

    def get_authenticated_login(self, request):
        return self.login


class AdminNotificationsHttpTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp.name) / "notifications.sqlite"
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
                "INSERT INTO agents(login_windows,nom,prenom,email,id_role) VALUES('notif.admin','Admin','Test','admin@example.test',?)",
                (self.admin_role,),
            ).lastrowid
            self.recipient_id = conn.execute(
                "INSERT INTO agents(login_windows,nom,prenom,email,id_role) VALUES('notif.recipient','Dupont','Élodie','elodie@example.test',?)",
                (self.agent_role,),
            ).lastrowid
            self.no_email_id = conn.execute(
                "INSERT INTO agents(login_windows,nom,prenom,id_role) VALUES('notif.noemail','Sans','Adresse',?)",
                (self.agent_role,),
            ).lastrowid
            migration = Path(__file__).resolve().parents[1] / "SQL" / "migrations" / "0006_add_system_mail_config.sql"
            conn.executescript(migration.read_text(encoding="utf-8"))
            conn.commit()

    def tearDown(self):
        self.temp.cleanup()

    def client(self, login):
        app = create_app(
            db_manager_override=DatabaseConnectionManager(self.db_path),
            identity_provider=FakeIdentityProvider(login),
            public_origin_override="https://planning-genie.test",
        )
        return TestClient(app, base_url="https://planning-genie.test", headers={"Origin": "https://planning-genie.test"})

    @staticmethod
    def login(client):
        response = client.post("/api/auth/login")
        if response.status_code != 200:
            raise AssertionError(response.text)

    @staticmethod
    def csrf(client):
        return {"X-CSRF-Token": client.cookies.get("planning_genie_csrf")}

    def test_admin_can_read_and_save_recipient_selections_and_hours(self):
        with self.client("notif.admin") as client:
            self.login(client)
            page = client.get("/html/admin/admin.html")
            self.assertEqual(page.status_code, 200)
            self.assertIn("Notifications e-mail planifiées", page.text)
            self.assertIn("admin-notification-test-email", page.text)
            current = client.get("/api/admin/notifications/config")
            self.assertEqual(current.status_code, 200, current.text)
            self.assertEqual({row["id_agent"] for row in current.json()["agents"]}, {self.admin_id, self.recipient_id, self.no_email_id})

            body = {
                "rationnaire": {"enabled": True, "hour": 8, "minute": 35, "day_of_week": 4, "recipient_agent_ids": [self.recipient_id]},
                "spa": {"enabled": True, "hour": 10, "minute": 5, "recipient_agent_ids": [self.admin_id]},
            }
            saved = client.put("/api/admin/notifications/config", json=body, headers=self.csrf(client))
            self.assertEqual(saved.status_code, 200, saved.text)
            config = saved.json()["config"]
            self.assertEqual(config["rationnaire"]["hour"], 8)
            self.assertEqual(config["rationnaire"]["minute"], 35)
            self.assertEqual(config["rationnaire"]["day_of_week"], 4)
            self.assertEqual(config["spa"]["recipient_agent_ids"], [self.admin_id])

    def test_config_save_rejects_agent_without_email_atomically(self):
        with self.client("notif.admin") as client:
            self.login(client)
            body = {
                "rationnaire": {"enabled": True, "hour": 9, "minute": 0, "recipient_agent_ids": [self.no_email_id]},
                "spa": {"enabled": True, "hour": 9, "minute": 0, "recipient_agent_ids": [self.recipient_id]},
            }
            response = client.put("/api/admin/notifications/config", json=body, headers=self.csrf(client))
            self.assertEqual(response.status_code, 422, response.text)
            unchanged = client.get("/api/admin/notifications/config").json()["config"]
            self.assertEqual(unchanged["rationnaire"]["recipient_agent_ids"], [])

    def test_admin_can_send_test_to_entered_address_with_expected_exports(self):
        with self.client("notif.admin") as client:
            self.login(client)
            with patch.dict(os.environ, {"SMTP_FROM": "planning@example.test"}, clear=False):
                with patch("routers.admin_notifications.send_message") as send:
                    rationnaire = client.post(
                        "/api/admin/notifications/rationnaire/test",
                        json={"email": "essai@example.test"},
                        headers=self.csrf(client),
                    )
                    spa = client.post(
                        "/api/admin/notifications/spa/test",
                        json={"email": "essai@example.test"},
                        headers=self.csrf(client),
                    )
            self.assertEqual(rationnaire.status_code, 200, rationnaire.text)
            self.assertEqual(rationnaire.json()["attachments"], ["effectif-rationnaire.csv"])
            self.assertEqual(spa.status_code, 200, spa.text)
            self.assertEqual(spa.json()["attachments"], ["planning-spa.csv", "planning-spa.xlsx"])
            self.assertEqual(send.call_count, 2)


    def test_admin_can_save_exchange_settings_without_exposing_password_and_send_test(self):
        with self.client("notif.admin") as client:
            self.login(client)
            payload = {
                "smtp_host": "exchange.example.test",
                "smtp_port": 587,
                "smtp_security": "starttls",
                "sender_address": "planning@example.test",
                "auth_enabled": True,
                "smtp_username": "planning-service",
                "smtp_password": "secret-password",
            }
            with patch("services.mail_configuration.protect_password", return_value="dpapi-ciphertext"):
                saved = client.put(
                    "/api/admin/notifications/mail-config",
                    json=payload,
                    headers=self.csrf(client),
                )
            self.assertEqual(saved.status_code, 200, saved.text)
            self.assertTrue(saved.json()["mail_config"]["password_configured"])
            self.assertNotIn("secret-password", saved.text)
            self.assertNotIn("dpapi-ciphertext", saved.text)
            with closing(sqlite3.connect(self.db_path)) as conn:
                row = conn.execute(
                    "SELECT smtp_host,smtp_port,smtp_security,smtp_password_encrypted FROM system_mail_config WHERE id=1"
                ).fetchone()
            self.assertEqual(row, ("exchange.example.test", 587, "starttls", "dpapi-ciphertext"))
            with patch("services.mail_configuration.unprotect_password", return_value="secret-password"):
                with patch("routers.admin_notifications.send_message") as send:
                    tested = client.post(
                        "/api/admin/notifications/mail-config/test",
                        json={"email": "admin@example.test"},
                        headers=self.csrf(client),
                    )
            self.assertEqual(tested.status_code, 200, tested.text)
            send.assert_called_once()
            self.assertEqual(send.call_args.args[0].password, "secret-password")

    def test_agent_cannot_read_or_change_notification_settings(self):
        with self.client("notif.recipient") as client:
            self.login(client)
            self.assertEqual(client.get("/api/admin/notifications/config").status_code, 403)
            self.assertEqual(client.put(
                "/api/admin/notifications/mail-config",
                json={"smtp_host": "exchange.example.test", "sender_address": "planning@example.test"},
                headers=self.csrf(client),
            ).status_code, 403)
            response = client.post(
                "/api/admin/notifications/spa/test",
                json={"email": "essai@example.test"},
                headers=self.csrf(client),
            )
            self.assertEqual(response.status_code, 403)


if __name__ == "__main__":
    unittest.main()
