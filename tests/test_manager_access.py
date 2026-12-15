"""Unit tests for database-backed Manager authorization and team scoping."""

import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import date
from pathlib import Path

from services.manager_access import (
    ManagerAccessError,
    agent_belongs_to_manager_scope,
    require_agent_in_manager_scope,
    require_position_in_manager_scope,
    require_manager_permission,
    resolve_manager_access,
    validate_manager_agent_ids,
)


class ManagerAccessTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "manager-access.sqlite"
        self.conn = sqlite3.connect(self.db_path)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON;")
        schema = Path(__file__).resolve().parents[1] / "SQL" / "BDD.sql"
        self.conn.executescript(schema.read_text(encoding="utf-8"))

        self.role_agent = self._role("AGENT", peut_valider=0)
        self.role_validator = self._role("VALIDATOR", peut_valider=1)
        self.role_manager = self._role("MANAGER", peut_valider=0)
        self.role_admin = self._role("ADMIN", acces_admin=1)

        self.manager = self._agent("manager.one", self.role_manager)
        self.other_manager = self._agent("manager.two", self.role_manager)
        self.agent_a = self._agent("agent.a", self.role_agent, self.manager)
        self.agent_b = self._agent("agent.b", self.role_agent, self.manager)
        self.agent_outside = self._agent("agent.outside", self.role_agent, self.other_manager)
        self.validator = self._agent("validator.one", self.role_validator)
        self.delegate = self._agent("delegate.one", self.role_agent)

        self.type_id = self.conn.execute(
            """
            INSERT INTO types_positions (code_type, libelle, categorie)
            VALUES ('PRESENT', 'Présent au poste', 'PRESENCE');
            """
        ).lastrowid
        self.position_in_scope = self._position(self.agent_a)
        self.position_outside = self._position(self.agent_outside)
        self.conn.commit()

    def tearDown(self):
        self.conn.close()
        self.temp_dir.cleanup()

    def _role(self, code, peut_valider=0, acces_admin=0):
        return self.conn.execute(
            """
            INSERT INTO roles (code_role, libelle, peut_valider, acces_admin)
            VALUES (?, ?, ?, ?);
            """,
            (code, code, peut_valider, acces_admin),
        ).lastrowid

    def _agent(self, login, role_id, manager_id=None, active=1):
        return self.conn.execute(
            """
            INSERT INTO agents (
                login_windows, nom, prenom, id_role, id_responsable_n1, actif
            ) VALUES (?, ?, 'Test', ?, ?, ?);
            """,
            (login, login, role_id, manager_id, active),
        ).lastrowid

    def _position(self, agent_id):
        return self.conn.execute(
            """
            INSERT INTO positions_administratives (
                id_agent, id_type_position, date_debut, date_fin,
                statut_global, saisi_par
            ) VALUES (?, ?, '2026-12-14', '2026-12-14', 'VALIDE', ?);
            """,
            (agent_id, self.type_id, self.manager),
        ).lastrowid

    def _delegation(self, *, titular, validation=0, planning=0):
        return self.conn.execute(
            """
            INSERT INTO suppleances (
                id_titulaire, id_suppleant, date_debut, date_fin,
                deleguer_validation, deleguer_planning, actif
            ) VALUES (?, ?, '2026-12-01', '2026-12-31', ?, ?, 1);
            """,
            (titular, self.delegate, validation, planning),
        ).lastrowid

    def test_manager_gets_direct_team_scope_and_both_rights(self):
        access = resolve_manager_access(self.conn, self.manager, date(2026, 12, 14))
        self.assertEqual(access["id_titulaire"], self.manager)
        self.assertTrue(access["can_validate"])
        self.assertTrue(access["can_edit_planning"])
        self.assertFalse(access["delegated"])

    def test_validation_only_role_cannot_edit_planning(self):
        access = resolve_manager_access(self.conn, self.validator, date(2026, 12, 14))
        self.assertTrue(access["can_validate"])
        self.assertFalse(access["can_edit_planning"])
        require_manager_permission(access, "can_validate")
        with self.assertRaises(ManagerAccessError):
            require_manager_permission(access, "can_edit_planning")

    def test_delegation_grants_only_its_explicit_rights(self):
        self._delegation(titular=self.manager, validation=1, planning=0)
        access = resolve_manager_access(self.conn, self.delegate, date(2026, 12, 14))
        self.assertEqual(access["id_titulaire"], self.manager)
        self.assertTrue(access["can_validate"])
        self.assertFalse(access["can_edit_planning"])

    def test_multiple_active_delegations_fail_closed(self):
        self._delegation(titular=self.manager, validation=1, planning=0)
        self._delegation(titular=self.other_manager, validation=0, planning=1)
        with self.assertRaises(ManagerAccessError) as caught:
            resolve_manager_access(self.conn, self.delegate, date(2026, 12, 14))
        self.assertEqual(caught.exception.status_code, 409)

    def test_agent_scope_rejects_another_team_and_inactive_agent(self):
        self.assertTrue(agent_belongs_to_manager_scope(self.conn, self.manager, self.agent_a))
        self.assertFalse(agent_belongs_to_manager_scope(self.conn, self.manager, self.agent_outside))
        with self.assertRaises(ManagerAccessError):
            require_agent_in_manager_scope(self.conn, self.manager, self.agent_outside)

        inactive = self._agent("agent.inactive", self.role_agent, self.manager, active=0)
        self.assertFalse(agent_belongs_to_manager_scope(self.conn, self.manager, inactive))

    def test_position_scope_rejects_position_from_another_team(self):
        position = require_position_in_manager_scope(
            self.conn, self.manager, self.position_in_scope
        )
        self.assertEqual(position["id_agent"], self.agent_a)
        with self.assertRaises(ManagerAccessError):
            require_position_in_manager_scope(
                self.conn, self.manager, self.position_outside
            )

    def test_bulk_agent_ids_must_all_be_active_and_in_scope(self):
        ids = validate_manager_agent_ids(
            self.conn, self.manager, [self.agent_a, self.agent_b]
        )
        self.assertEqual(ids, [self.agent_a, self.agent_b])
        with self.assertRaises(ManagerAccessError):
            validate_manager_agent_ids(
                self.conn, self.manager, [self.agent_a, self.agent_outside]
            )
        with self.assertRaises(ManagerAccessError):
            validate_manager_agent_ids(
                self.conn, self.manager, [self.agent_a, self.agent_a]
            )


if __name__ == "__main__":
    unittest.main()
