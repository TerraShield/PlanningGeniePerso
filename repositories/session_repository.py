# repositories/session_repository.py
import sqlite3
from datetime import datetime
from typing import Optional


class SessionRepository:
    """Persistence operations for browser sessions."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn

    def create(
        self,
        session_id_hash: str,
        id_agent: int,
        now: datetime,
        expires_at: datetime,
    ) -> None:
        timestamp = now.strftime("%Y-%m-%d %H:%M:%S")
        self.conn.execute(
            """
            INSERT INTO auth_sessions (
                session_id_hash, id_agent, created_at, last_seen_at, expires_at
            )
            VALUES (?, ?, ?, ?, ?);
            """,
            (
                session_id_hash,
                id_agent,
                timestamp,
                timestamp,
                expires_at.strftime("%Y-%m-%d %H:%M:%S"),
            ),
        )

    def find(self, session_id_hash: str) -> Optional[dict]:
        self.conn.row_factory = sqlite3.Row
        row = self.conn.execute(
            """
            SELECT session_id_hash, id_agent, created_at, last_seen_at,
                   expires_at, revoked_at
            FROM auth_sessions
            WHERE session_id_hash = ?;
            """,
            (session_id_hash,),
        ).fetchone()
        return dict(row) if row else None

    def update_activity(
        self,
        session_id_hash: str,
        now: datetime,
        expires_at: datetime,
    ) -> None:
        self.conn.execute(
            """
            UPDATE auth_sessions
            SET last_seen_at = ?, expires_at = ?
            WHERE session_id_hash = ? AND revoked_at IS NULL;
            """,
            (
                now.strftime("%Y-%m-%d %H:%M:%S"),
                expires_at.strftime("%Y-%m-%d %H:%M:%S"),
                session_id_hash,
            ),
        )

    def revoke(self, session_id_hash: str, now: datetime) -> bool:
        cursor = self.conn.execute(
            """
            UPDATE auth_sessions
            SET revoked_at = ?
            WHERE session_id_hash = ? AND revoked_at IS NULL;
            """,
            (now.strftime("%Y-%m-%d %H:%M:%S"), session_id_hash),
        )
        return cursor.rowcount == 1
