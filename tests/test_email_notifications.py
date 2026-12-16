"""Tests for fixed-recipient scheduled mail generation and SMTP transport."""

import os
import json
import shutil
import sqlite3
import tempfile
import unittest
from unittest.mock import MagicMock, patch
from pathlib import Path
from contextlib import closing
from datetime import datetime

from jobs import send_scheduled_notification
from services.email_notifications import MailSettings, build_message, send_message
from services.notification_config import CONFIG_KEY, DEFAULT_CONFIG


class EmailNotificationTests(unittest.TestCase):
    def test_build_message_adds_multiple_named_attachments(self):
        settings = MailSettings(
            host="mail.example.test", port=587, sender="planning@example.test",
            recipients=("rationnaire@example.test", "backup@example.test"),
            security="starttls",
        )
        message = build_message(
            settings,
            subject="Effectif",
            body="Veuillez trouver le fichier.",
            attachments=[
                ("effectif.csv", b"a;b\n1;0", "text/csv; charset=utf-8"),
                ("planning.xlsx", b"xlsx-content", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
            ],
        )
        self.assertEqual(message["To"], "rationnaire@example.test, backup@example.test")
        parts = list(message.iter_attachments())
        self.assertEqual([part.get_filename() for part in parts], ["effectif.csv", "planning.xlsx"])
        self.assertEqual(parts[0].get_payload(decode=True), b"a;b\n1;0")

    @patch("services.email_notifications.smtplib.SMTP")
    def test_send_uses_starttls_and_authentication_when_configured(self, smtp_factory):
        client = MagicMock()
        smtp_factory.return_value.__enter__.return_value = client
        settings = MailSettings(
            host="mail.example.test", port=587, sender="planning@example.test",
            recipients=("dest@example.test",), security="starttls",
            username="planning-service", password="secret",
        )
        message = build_message(settings, subject="Test", body="Test", attachments=[])
        send_message(settings, message)
        client.starttls.assert_called_once()
        client.login.assert_called_once_with("planning-service", "secret")
        client.send_message.assert_called_once_with(message)

    def test_settings_validate_without_smtp_host_for_dry_run(self):
        with patch.dict(os.environ, {"SMTP_HOST": "", "SMTP_FROM": "planning@example.test"}, clear=False):
            settings = MailSettings.from_env(("spa@example.test", "backup@example.test"))
        settings.validate(require_transport=False)
        self.assertEqual(settings.recipients, ("spa@example.test", "backup@example.test"))

    def test_rejects_missing_recipients_and_partial_smtp_credentials(self):
        missing = MailSettings("mail.example.test", 587, "planning@example.test", (), "starttls")
        with self.assertRaisesRegex(ValueError, "destinataires"):
            missing.validate()
        partial = MailSettings(
            "mail.example.test", 587, "planning@example.test", ("dest@example.test",),
            "starttls", username="planning-service",
        )
        with self.assertRaisesRegex(ValueError, "doivent être configurés ensemble"):
            partial.validate()
        unencrypted = MailSettings(
            "mail.example.test", 25, "planning@example.test", ("dest@example.test",),
            "none", username="planning-service", password="secret",
        )
        with self.assertRaisesRegex(ValueError, "exige STARTTLS ou SSL"):
            unencrypted.validate()

    def test_scheduled_jobs_build_expected_exports_without_sending(self):
        fixture_db = Path(__file__).resolve().parent / "fixtures" / "import_export_kit" / "planninggenie-test-base.sqlite"
        with tempfile.TemporaryDirectory() as temp_dir:
            test_db = Path(temp_dir) / "notification.sqlite"
            shutil.copy2(fixture_db, test_db)
            with closing(sqlite3.connect(test_db)) as conn:
                agent_ids = [row[0] for row in conn.execute(
                    "SELECT id_agent FROM agents WHERE COALESCE(actif,1)=1 ORDER BY id_agent LIMIT 2"
                ).fetchall()]
                conn.execute("UPDATE agents SET email='recipient@example.test' WHERE id_agent IN (?,?)", agent_ids)
                config = json.loads(json.dumps(DEFAULT_CONFIG))
                config["rationnaire"]["recipient_agent_ids"] = [agent_ids[0]]
                config["spa"]["recipient_agent_ids"] = agent_ids
                conn.execute(
                    "INSERT INTO parametres_application(cle_parametre,valeur_parametre,type_donnee,description) VALUES(?,?, 'JSON', '')",
                    (CONFIG_KEY, json.dumps(config)),
                )
                conn.commit()
            env = {
                "APP_DB_PATH": str(test_db),
                "SMTP_HOST": "",
                "SMTP_FROM": "planning@example.test",
            }
            with patch.dict(os.environ, env, clear=False), patch.object(send_scheduled_notification, "DB_PATH", test_db):
                rationnaire_settings, rationnaire_message, rationnaire_files = send_scheduled_notification.prepare_notification("rationnaire", ["rationnaire@example.test"])
                spa_settings, spa_message, spa_files = send_scheduled_notification.prepare_notification("spa", ["spa@example.test"])

            self.assertEqual(len(rationnaire_files), 1)
            self.assertEqual(rationnaire_files[0][0], "effectif-rationnaire.csv")
            self.assertIn("rationnaire@example.test", rationnaire_message["To"])
            self.assertEqual([item[0] for item in spa_files], ["planning-spa.csv", "planning-spa.xlsx"])
            self.assertIn("spa@example.test", spa_message["To"])
            self.assertFalse(rationnaire_settings.host)
            self.assertFalse(spa_settings.host)

    def test_scheduler_sends_once_at_configured_time_and_records_status(self):
        fixture_db = Path(__file__).resolve().parent / "fixtures" / "import_export_kit" / "planninggenie-test-base.sqlite"
        with tempfile.TemporaryDirectory() as temp_dir:
            test_db = Path(temp_dir) / "scheduler.sqlite"
            shutil.copy2(fixture_db, test_db)
            with closing(sqlite3.connect(test_db)) as conn:
                agent_id = conn.execute(
                    "SELECT id_agent FROM agents WHERE COALESCE(actif,1)=1 ORDER BY id_agent LIMIT 1"
                ).fetchone()[0]
                conn.execute("UPDATE agents SET email='recipient@example.test' WHERE id_agent=?", (agent_id,))
                config = json.loads(json.dumps(DEFAULT_CONFIG))
                config["rationnaire"]["recipient_agent_ids"] = [agent_id]
                config["rationnaire"]["day_of_week"] = 4
                config["spa"]["enabled"] = False
                conn.execute(
                    "INSERT INTO parametres_application(cle_parametre,valeur_parametre,type_donnee,description) VALUES(?,?, 'JSON', '')",
                    (CONFIG_KEY, json.dumps(config)),
                )
                conn.commit()
            with patch.dict(os.environ, {"SMTP_HOST": "smtp.example.test", "SMTP_FROM": "planning@example.test"}, clear=False):
                with patch.object(send_scheduled_notification, "DB_PATH", test_db):
                    with patch("jobs.send_scheduled_notification.send_message") as send:
                        from jobs.send_scheduled_notification import run_scheduler_tick
                        wrong_day = run_scheduler_tick(datetime(2026, 12, 16, 9, 0))
                        first = run_scheduler_tick(datetime(2026, 12, 18, 9, 0))
                        second = run_scheduler_tick(datetime(2026, 12, 18, 9, 0))
            self.assertEqual(wrong_day["rationnaire"], "not_due")
            self.assertEqual(first["rationnaire"], "ENVOYE")
            self.assertEqual(second["rationnaire"], "already_attempted")
            self.assertEqual(send.call_count, 1)
            with closing(sqlite3.connect(test_db)) as conn:
                saved = json.loads(conn.execute(
                    "SELECT valeur_parametre FROM parametres_application WHERE cle_parametre=?",
                    (CONFIG_KEY,),
                ).fetchone()[0])
            self.assertEqual(saved["rationnaire"]["last_attempt_status"], "ENVOYE")


if __name__ == "__main__":
    unittest.main()
