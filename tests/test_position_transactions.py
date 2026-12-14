"""Tests for SQLite transaction guarantees around position creation.

Run from the repository root with:
    python -m unittest discover -s tests -v
"""

import sqlite3
import tempfile
from contextlib import closing
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

from db.connection import DatabaseConnectionManager
from services.position_service import PositionService


class PositionTransactionTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "test.sqlite"
        self.manager = DatabaseConnectionManager(self.db_path)

        schema_path = Path(__file__).resolve().parents[1] / "SQL" / "BDD.sql"
        # sqlite3.Connection's context manager commits/rolls back but does not
        # close the connection. closing() is required on Windows before the
        # temporary database directory can be removed.
        with closing(sqlite3.connect(self.db_path)) as conn:
            with conn:
                conn.execute("PRAGMA foreign_keys = ON;")
                conn.executescript(schema_path.read_text(encoding="utf-8"))
                self._seed_database(conn)

    def tearDown(self):
        self.temp_dir.cleanup()

    def _seed_database(self, conn):
        conn.execute(
            "INSERT INTO roles (code_role, libelle) VALUES ('MANAGER', 'Manager');"
        )
        conn.execute(
            "INSERT INTO roles (code_role, libelle) VALUES ('AGENT', 'Agent');"
        )
        conn.execute("INSERT INTO services (nom_service) VALUES ('Service test');")
        service_id = conn.execute(
            "SELECT id_service FROM services WHERE nom_service = 'Service test';"
        ).fetchone()[0]
        manager_role_id = conn.execute(
            "SELECT id_role FROM roles WHERE code_role = 'MANAGER';"
        ).fetchone()[0]
        agent_role_id = conn.execute(
            "SELECT id_role FROM roles WHERE code_role = 'AGENT';"
        ).fetchone()[0]

        conn.execute(
            """
            INSERT INTO agents (
                matricule, login_windows, nom, prenom, id_role, id_service
            ) VALUES ('TEST001', 'manager.test', 'MANAGER', 'Test', ?, ?);
            """,
            (manager_role_id, service_id),
        )
        manager_id = conn.execute(
            "SELECT id_agent FROM agents WHERE login_windows = 'manager.test';"
        ).fetchone()[0]
        conn.execute(
            """
            INSERT INTO agents (
                matricule, login_windows, nom, prenom, id_role, id_service,
                id_responsable_n1
            ) VALUES ('TEST002', 'agent.test', 'AGENT', 'Test', ?, ?, ?);
            """,
            (agent_role_id, service_id, manager_id),
        )
        self.agent_id = conn.execute(
            "SELECT id_agent FROM agents WHERE login_windows = 'agent.test';"
        ).fetchone()[0]
        self.manager_id = manager_id

        cursor = conn.execute(
            "INSERT INTO workflows (nom_workflow, description) VALUES (?, ?);",
            ("Workflow test", "Workflow de test transactionnel"),
        )
        workflow_id = cursor.lastrowid
        conn.execute(
            """
            INSERT INTO workflow_etapes (
                id_workflow, ordre_etape, type_valideur
            ) VALUES (?, 1, 'N+1');
            """,
            (workflow_id,),
        )
        conn.execute(
            """
            INSERT INTO types_positions (
                code_type, libelle, categorie, necessite_validation,
                id_workflow_defaut, actif
            ) VALUES (
                'ABS_EXCEPTIONNELLE', 'Absence exceptionnelle',
                'ABSENCE_EXCEPTIONNELLE', 1, ?, 1
            );
            """,
            (workflow_id,),
        )

    def _create_position(self, service):
        return service.create_position(
            agent={
                "id_agent": self.agent_id,
                "id_responsable_n1": self.manager_id,
            },
            code_type="ABS_EXCEPTIONNELLE",
            date_debut=date.today() + timedelta(days=20),
            date_fin=date.today() + timedelta(days=20),
            motif="Test transactionnel",
        )

    def _counts(self):
        with self.manager.connect() as conn:
            return {
                table: conn.execute(f"SELECT COUNT(*) FROM {table};").fetchone()[0]
                for table in (
                    "positions_administratives",
                    "validations_suivi",
                    "anomalies",
                    "historique_audit",
                )
            }

    def test_success_commits_position_validation_and_audit(self):
        with self.manager.connect() as conn:
            result = self._create_position(PositionService(conn))

        counts = self._counts()
        self.assertTrue(result["id_position"])
        self.assertEqual(counts["positions_administratives"], 1)
        self.assertEqual(counts["validations_suivi"], 1)
        self.assertEqual(counts["historique_audit"], 1)

    def test_exception_rolls_back_all_position_writes(self):
        with self.assertRaisesRegex(RuntimeError, "forced audit failure"):
            with self.manager.connect() as conn:
                service = PositionService(conn)
                with patch.object(
                    service, "_log_audit",
                    side_effect=RuntimeError("forced audit failure"),
                ):
                    self._create_position(service)

        counts = self._counts()
        self.assertEqual(counts["positions_administratives"], 0)
        self.assertEqual(counts["validations_suivi"], 0)
        self.assertEqual(counts["anomalies"], 0)
        self.assertEqual(counts["historique_audit"], 0)

    def test_begin_immediate_serializes_competing_writers(self):
        """A second writer must wait/fail while the first owns the write lock."""
        first = sqlite3.connect(self.db_path, timeout=1.0)
        second = sqlite3.connect(self.db_path, timeout=0.1)
        try:
            first.execute("BEGIN IMMEDIATE;")
            with self.assertRaisesRegex(sqlite3.OperationalError, "locked"):
                second.execute("BEGIN IMMEDIATE;")

            first.rollback()
            second.execute("BEGIN IMMEDIATE;")
            second.rollback()
        finally:
            first.close()
            second.close()


if __name__ == "__main__":
    unittest.main()
