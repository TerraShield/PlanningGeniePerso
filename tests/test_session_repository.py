"""Persistence tests for browser authentication sessions."""

import unittest
from datetime import datetime, timedelta

from auth_test_support import create_auth_test_database
from repositories.session_repository import SessionRepository


class SessionRepositoryTests(unittest.TestCase):
    def setUp(self):
        self.conn, self.agent_id = create_auth_test_database()
        self.repository = SessionRepository(self.conn)
        self.created_at = datetime(2026, 12, 14, 12, 0, 0)
        self.expires_at = self.created_at + timedelta(minutes=30)
        self.token_hash = "a" * 64

    def tearDown(self):
        self.conn.close()

    def _create_session(self):
        self.repository.create(
            session_id_hash=self.token_hash,
            id_agent=self.agent_id,
            now=self.created_at,
            expires_at=self.expires_at,
        )
        self.conn.commit()

    def test_create_and_find_session(self):
        self._create_session()

        session = self.repository.find(self.token_hash)

        self.assertIsNotNone(session)
        self.assertEqual(session["session_id_hash"], self.token_hash)
        self.assertEqual(session["id_agent"], self.agent_id)
        self.assertEqual(session["created_at"], "2026-12-14 12:00:00")
        self.assertEqual(session["last_seen_at"], "2026-12-14 12:00:00")
        self.assertEqual(session["expires_at"], "2026-12-14 12:30:00")
        self.assertIsNone(session["revoked_at"])

    def test_find_unknown_session_returns_none(self):
        self.assertIsNone(self.repository.find("b" * 64))

    def test_update_activity_refreshes_timestamps(self):
        self._create_session()
        refreshed_at = self.created_at + timedelta(minutes=5)
        refreshed_expiration = refreshed_at + timedelta(minutes=30)

        self.repository.update_activity(
            session_id_hash=self.token_hash,
            now=refreshed_at,
            expires_at=refreshed_expiration,
        )
        self.conn.commit()

        session = self.repository.find(self.token_hash)
        self.assertEqual(session["last_seen_at"], "2026-12-14 12:05:00")
        self.assertEqual(session["expires_at"], "2026-12-14 12:35:00")

    def test_revoke_is_idempotent(self):
        self._create_session()

        revoked_at = self.created_at + timedelta(minutes=1)
        self.assertTrue(self.repository.revoke(self.token_hash, revoked_at))
        self.conn.commit()

        self.assertFalse(self.repository.revoke(self.token_hash, revoked_at))
        session = self.repository.find(self.token_hash)
        self.assertEqual(session["revoked_at"], "2026-12-14 12:01:00")

    def test_deleting_agent_cascades_to_sessions(self):
        self._create_session()

        self.conn.execute(
            "DELETE FROM agents WHERE id_agent = ?;", (self.agent_id,)
        )
        self.conn.commit()

        self.assertIsNone(self.repository.find(self.token_hash))

    def test_repository_leaves_transaction_control_to_caller(self):
        self.repository.create(
            session_id_hash=self.token_hash,
            id_agent=self.agent_id,
            now=self.created_at,
            expires_at=self.expires_at,
        )

        self.assertTrue(self.conn.in_transaction)
        self.conn.rollback()
        self.assertIsNone(self.repository.find(self.token_hash))


if __name__ == "__main__":
    unittest.main()
