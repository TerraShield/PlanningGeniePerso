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