import sqlite3
import unittest
from datetime import datetime, timedelta

from auth.session_service import SessionService
from repositories.session_repository import SessionRepository


class SessionServiceTests(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.conn.execute("PRAGMA foreign_keys = ON;")
        self.conn.execute("CREATE TABLE agents (id_agent INTEGER PRIMARY KEY);")
        self.conn.execute("INSERT INTO agents (id_agent) VALUES (1);")
        self.conn.execute(
            """
            CREATE TABLE auth_sessions (
                session_id_hash TEXT PRIMARY KEY NOT NULL,
                id_agent INTEGER NOT NULL,
                created_at TEXT NOT NULL,
                last_seen_at TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                revoked_at TEXT,
                FOREIGN KEY (id_agent) REFERENCES agents(id_agent) ON DELETE CASCADE,
                UNIQUE (session_id_hash, id_agent)
            );
            """
        )
        self.conn.commit()
        self.now = datetime(2026, 12, 14, 12, 0, 0)
        self.service = SessionService(
            SessionRepository(self.conn),
            clock=lambda: self.now,
        )

    def tearDown(self):
        self.conn.close()

    def test_create_stores_only_token_hash(self):
        created = self.service.create_session(1)
        self.assertTrue(created["token"])
        self.assertEqual(len(created["token"]), 43)
        row = self.conn.execute(
            "SELECT session_id_hash, id_agent FROM auth_sessions;"
        ).fetchone()
        self.assertNotEqual(row[0], created["token"])
        self.assertEqual(len(row[0]), 64)
        self.assertEqual(row[1], 1)

    def test_valid_session_is_returned(self):
        created = self.service.create_session(1)
        session = self.service.validate_session(created["token"])
        self.assertIsNotNone(session)
        self.assertEqual(session["id_agent"], 1)

    def test_activity_is_refreshed_only_after_five_minutes(self):
        created = self.service.create_session(1)
        self.now += timedelta(minutes=4)
        self.service.validate_session(created["token"])
        row = self.conn.execute("SELECT last_seen_at FROM auth_sessions;").fetchone()
        self.assertEqual(row[0], "2026-12-14 12:00:00")

        self.now += timedelta(minutes=1)
        self.service.validate_session(created["token"])
        row = self.conn.execute(
            "SELECT last_seen_at, expires_at FROM auth_sessions;"
        ).fetchone()
        self.assertEqual(row[0], "2026-12-14 12:05:00")
        self.assertEqual(row[1], "2026-12-14 12:35:00")

    def test_idle_expiration_revokes_session(self):
        created = self.service.create_session(1)
        self.now += timedelta(minutes=30)
        self.assertIsNone(self.service.validate_session(created["token"]))
        revoked_at = self.conn.execute("SELECT revoked_at FROM auth_sessions;").fetchone()[0]
        self.assertIsNotNone(revoked_at)

    def test_absolute_expiration_is_eight_hours_even_with_activity(self):
        created = self.service.create_session(1)
        for _ in range(95):
            self.now += timedelta(minutes=5)
            self.assertIsNotNone(self.service.validate_session(created["token"]))
        self.now += timedelta(minutes=5)
        self.assertIsNone(self.service.validate_session(created["token"]))

    def test_revoked_session_cannot_be_reused(self):
        created = self.service.create_session(1)
        self.assertTrue(self.service.revoke_session(created["token"]))
        self.assertIsNone(self.service.validate_session(created["token"]))
        self.assertFalse(self.service.revoke_session(created["token"]))

    def test_unknown_token_is_rejected(self):
        self.assertIsNone(self.service.validate_session("unknown-token"))

    def test_invalid_agent_is_rejected(self):
        with self.assertRaises(ValueError):
            self.service.create_session(0)


if __name__ == "__main__":
    unittest.main()
