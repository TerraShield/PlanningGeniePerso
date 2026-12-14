"""Shared fixtures for application authentication tests."""

import sqlite3
from pathlib import Path
from typing import Optional

from fastapi import Request


class FakeIdentityProvider:
    """Deterministic Windows identity provider for HTTP tests."""

    def __init__(self, login: Optional[str] = None) -> None:
        self.login = login

    def get_authenticated_login(self, request: Request) -> Optional[str]:
        return self.login


def create_auth_test_database() -> tuple[sqlite3.Connection, int]:
    """Create the real application schema and one active test agent."""
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")

    repository_root = Path(__file__).resolve().parents[1]
    schema_path = repository_root / "SQL" / "BDD.sql"
    conn.executescript(schema_path.read_text(encoding="utf-8"))

    conn.execute(
        "INSERT INTO roles (code_role, libelle) VALUES (?, ?);",
        ("AGENT", "Agent"),
    )
    role_id = conn.execute(
        "SELECT id_role FROM roles WHERE code_role = ?;", ("AGENT",)
    ).fetchone()["id_role"]

    conn.execute(
        "INSERT INTO services (nom_service) VALUES (?);",
        ("Service de test",),
    )
    service_id = conn.execute(
        "SELECT id_service FROM services WHERE nom_service = ?;",
        ("Service de test",),
    ).fetchone()["id_service"]

    conn.execute(
        """
        INSERT INTO agents (
            matricule, login_windows, nom, prenom, id_role, id_service, actif
        ) VALUES (?, ?, ?, ?, ?, ?, 1);
        """,
        ("AUTH-TEST-001", "auth.test", "TEST", "Auth", role_id, service_id),
    )
    agent_id = conn.execute(
        "SELECT id_agent FROM agents WHERE login_windows = ?;",
        ("auth.test",),
    ).fetchone()["id_agent"]
    conn.commit()
    return conn, agent_id
