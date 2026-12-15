# repositories/position_repository.py
import sqlite3
from typing import Optional


class PositionRepository:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn

    def get_active_type_by_code(self, code_type: str) -> Optional[dict]:
        row = self.conn.execute(
            "SELECT * FROM types_positions WHERE code_type = ? AND actif = 1;",
            (code_type.upper(),),
        ).fetchone()
        return dict(row) if row else None

    def create(
        self,
        id_agent: int,
        id_type_position: int,
        date_debut: str,
        demi_journee_debut: str,
        date_fin: str,
        demi_journee_fin: str,
        motif: Optional[str],
        statut_global: str,
        etape_courante: int,
        saisi_par: int,
    ) -> int:
        cur = self.conn.execute(
            """
            INSERT INTO positions_administratives (
                id_agent, id_type_position, date_debut, demi_journee_debut,
                date_fin, demi_journee_fin, motif, statut_global,
                etape_courante, saisi_par
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
            """,
            (
                id_agent,
                id_type_position,
                date_debut,
                demi_journee_debut,
                date_fin,
                demi_journee_fin,
                motif,
                statut_global,
                etape_courante,
                saisi_par,
            ),
        )
        return cur.lastrowid

    def find_overlapping_ids(
        self, id_agent: int, id_position: int, date_debut: str, date_fin: str
    ) -> list[int]:
        rows = self.conn.execute(
            """
            SELECT id_position
            FROM positions_administratives
            WHERE id_agent = ?
              AND id_position != ?
              AND statut_global NOT IN ('REFUSE', 'ANNULE')
              AND date_debut <= ?
              AND date_fin >= ?;
            """,
            (id_agent, id_position, date_fin, date_debut),
        ).fetchall()
        return [r["id_position"] for r in rows]

    def find_owned(self, id_position: int, id_agent: int) -> Optional[dict]:
        row = self.conn.execute(
            """
            SELECT p.*, tp.code_type, tp.libelle AS type_libelle,
                   tp.necessite_validation, tp.id_workflow_defaut
            FROM positions_administratives p
            JOIN types_positions tp ON tp.id_type_position = p.id_type_position
            WHERE p.id_position = ? AND p.id_agent = ?;
            """,
            (id_position, id_agent),
        ).fetchone()
        return dict(row) if row else None

    def update_agent_position(
        self,
        *,
        id_position: int,
        expected_version: int,
        id_type_position: int,
        date_debut: str,
        demi_journee_debut: str,
        date_fin: str,
        demi_journee_fin: str,
        motif: Optional[str],
        emplacement: Optional[str],
        statut_global: str,
        etape_courante: int,
        saisi_par: int,
    ) -> bool:
        cur = self.conn.execute(
            """
            UPDATE positions_administratives
            SET id_type_position = ?, date_debut = ?, demi_journee_debut = ?,
                date_fin = ?, demi_journee_fin = ?, motif = ?, emplacement = ?,
                statut_global = ?, etape_courante = ?, saisi_par = ?,
                date_derniere_modif = CURRENT_TIMESTAMP, version = version + 1
            WHERE id_position = ? AND version = ?;
            """,
            (
                id_type_position, date_debut, demi_journee_debut,
                date_fin, demi_journee_fin, motif, emplacement,
                statut_global, etape_courante, saisi_par,
                id_position, expected_version,
            ),
        )
        return cur.rowcount == 1

    def cancel_agent_position(
        self, *, id_position: int, expected_version: int, saisi_par: int
    ) -> bool:
        cur = self.conn.execute(
            """
            UPDATE positions_administratives
            SET statut_global = 'ANNULE', etape_courante = 0,
                saisi_par = ?, date_derniere_modif = CURRENT_TIMESTAMP,
                version = version + 1
            WHERE id_position = ? AND version = ?
              AND UPPER(TRIM(COALESCE(statut_global, ''))) NOT IN
                  ('ANNULE', 'ANNULÉ', 'ANNULÉE', 'ANNULEE');
            """,
            (saisi_par, id_position, expected_version),
        )
        return cur.rowcount == 1
