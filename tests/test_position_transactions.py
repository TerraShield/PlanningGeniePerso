"""Tests for SQLite transaction guarantees around position creation.

Run from the repository root with:
    python -m unittest discover -s tests -v
"""

import ast
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
import tempfile
from contextlib import closing
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

from db.connection import DatabaseConnectionManager
from services.position_service import PositionService
from services.position_validation import _verifier_plafond_absence_exceptionnelle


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

    def test_manager_immediate_serializes_competing_writers(self):
        """The connection manager must reserve the write lock on entry."""
        first_manager = DatabaseConnectionManager(self.db_path)
        second_manager = DatabaseConnectionManager(self.db_path)
        first_manager.BUSY_TIMEOUT_MILLISECONDS = 100
        second_manager.BUSY_TIMEOUT_MILLISECONDS = 100

        with first_manager.connect(immediate=True):
            with self.assertRaisesRegex(sqlite3.OperationalError, "locked"):
                with second_manager.connect(immediate=True):
                    self.fail("The second writer unexpectedly acquired the lock")

        # Once the first transaction has ended, the second writer can proceed.
        with second_manager.connect(immediate=True) as conn:
            self.assertTrue(conn.in_transaction)

    def test_concurrent_position_requests_respect_daily_hour_limit(self):
        """Two simultaneous 1h15 requests cannot exceed the 2h daily limit."""
        request_date = date.today() + timedelta(days=20)
        start_barrier = Barrier(2)

        def submit_request():
            start_barrier.wait(timeout=5)
            try:
                with self.manager.connect(immediate=True) as conn:
                    _verifier_plafond_absence_exceptionnelle(
                        conn=conn,
                        id_agent=self.agent_id,
                        code_type="ABS_EXCEPTIONNELLE",
                        date_debut=request_date,
                        date_fin=request_date,
                        duree_heures=1.25,
                    )
                    PositionService(conn).create_position(
                        agent={
                            "id_agent": self.agent_id,
                            "id_responsable_n1": self.manager_id,
                        },
                        code_type="ABS_EXCEPTIONNELLE",
                        date_debut=request_date,
                        date_fin=request_date,
                        motif="[08:00-09:15] Demande concurrente",
                    )
                return "accepted"
            except ValueError:
                return "rejected"

        with ThreadPoolExecutor(max_workers=2) as executor:
            outcomes = list(executor.map(lambda _: submit_request(), range(2)))

        self.assertCountEqual(outcomes, ["accepted", "rejected"])
        counts = self._counts()
        self.assertEqual(counts["positions_administratives"], 1)
        self.assertEqual(counts["validations_suivi"], 1)
        self.assertEqual(counts["historique_audit"], 1)

    def test_position_endpoint_uses_immediate_before_business_checks(self):
        """The API must acquire the write lock before reading the plafond."""
        app_path = Path(__file__).resolve().parents[1] / "routers" / "agent_positions.py"
        module = ast.parse(app_path.read_text(encoding="utf-8"))
        endpoint = next(
            node for node in ast.walk(module)
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            and node.name == "create_position"
        )

        immediate_contexts = [
            node for node in ast.walk(endpoint)
            if isinstance(node, ast.With)
            and node.items
            and isinstance(node.items[0].context_expr, ast.Call)
            and isinstance(node.items[0].context_expr.func, ast.Attribute)
            and node.items[0].context_expr.func.attr == "connect"
            and any(
                keyword.arg == "immediate"
                and isinstance(keyword.value, ast.Constant)
                and keyword.value.value is True
                for keyword in node.items[0].context_expr.keywords
            )
        ]
        self.assertEqual(
            len(immediate_contexts), 1,
            "The position endpoint must use db_manager.connect(immediate=True).",
        )

        validator_calls = [
            node for node in ast.walk(immediate_contexts[0])
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "_verifier_plafond_absence_exceptionnelle"
        ]
        self.assertEqual(
            len(validator_calls), 1,
            "The plafond check must run inside the immediate transaction.",
        )

        validator_call = validator_calls[0]
        handled_by_http_400 = any(
            isinstance(node, ast.Try)
            and validator_call in list(ast.walk(node))
            and any(
                isinstance(handler.type, ast.Name)
                and handler.type.id == "ValueError"
                and any(
                    isinstance(call, ast.Call)
                    and isinstance(call.func, ast.Name)
                    and call.func.id == "HTTPException"
                    and any(
                        keyword.arg == "status_code"
                        and isinstance(keyword.value, ast.Constant)
                        and keyword.value.value == 400
                        for keyword in call.keywords
                    )
                    for call in ast.walk(handler)
                )
                for handler in node.handlers
            )
            for node in ast.walk(immediate_contexts[0])
        )
        self.assertTrue(
            handled_by_http_400,
            "Plafond validation errors must be caught and returned as HTTP 400.",
        )


if __name__ == "__main__":
    unittest.main()
