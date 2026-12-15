# repositories/agent_repository.py
import sqlite3
from typing import Optional


class AgentRepository:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn

    def find_active_by_login(self, login_windows: str) -> Optional[dict]:
        self.conn.row_factory = sqlite3.Row
        row = self.conn.execute(
            """
            SELECT a.*,
                   g.code_grade, g.libelle AS libelle_grade,
                   g.categorie AS categorie_grade, g.ordre_hierarchique AS ordre_grade,
                   s.nom_service,
                   s.code_section,
                   r.id_role,
                   r.code_role,
                   r.libelle AS libelle_role,
                   r.peut_valider,
                   r.vue_globale,
                   r.acces_admin,
                   n1.nom    AS n1_nom,
                   n1.prenom AS n1_prenom
            FROM agents a
                     LEFT JOIN grades g ON a.id_grade = g.id_grade
                     LEFT JOIN services s ON a.id_service = s.id_service
                     LEFT JOIN roles r ON a.id_role = r.id_role
                     LEFT JOIN agents n1 ON a.id_responsable_n1 = n1.id_agent
            WHERE LOWER(a.login_windows) = LOWER(?)
              AND COALESCE(a.actif, 1) = 1
            LIMIT 1;
            """,
            (login_windows,),
        ).fetchone()
        return dict(row) if row else None
    def get_n2_id(self, id_responsable_n1: Optional[int]) -> Optional[int]:
        if not id_responsable_n1:
            return None
        row = self.conn.execute(
            "SELECT id_responsable_n1 FROM agents WHERE id_agent = ?;",
            (id_responsable_n1,),
        ).fetchone()
        return row["id_responsable_n1"] if row else None

    def find_first_active_by_role(self, id_role: int) -> Optional[int]:
        row = self.conn.execute(
            "SELECT id_agent FROM agents WHERE id_role = ? AND actif = 1 LIMIT 1;",
            (id_role,),
        ).fetchone()
        return row["id_agent"] if row else None
    def find_active_by_id(self, id_agent: int) -> Optional[dict]:
        self.conn.row_factory = sqlite3.Row
        row = self.conn.execute(
            """
            SELECT a.*,
                   g.code_grade, g.libelle AS libelle_grade,
                   g.categorie AS categorie_grade, g.ordre_hierarchique AS ordre_grade,
                   s.nom_service,
                   s.code_section,
                   r.id_role,
                   r.code_role,
                   r.libelle AS libelle_role,
                   r.peut_valider,
                   r.vue_globale,
                   r.acces_admin,
                   n1.nom AS n1_nom,
                   n1.prenom AS n1_prenom
            FROM agents a
            LEFT JOIN grades g ON a.id_grade = g.id_grade
            LEFT JOIN services s ON a.id_service = s.id_service
            LEFT JOIN roles r ON a.id_role = r.id_role
            LEFT JOIN agents n1 ON a.id_responsable_n1 = n1.id_agent
            WHERE a.id_agent = ?
              AND COALESCE(a.actif, 1) = 1
            LIMIT 1;
            """,
            (id_agent,),
        ).fetchone()
        return dict(row) if row else None
