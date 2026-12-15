"""Shared models and helpers for Admin HTTP routes."""

import json
import sqlite3
from datetime import date
from typing import Optional

from fastapi import HTTPException
from pydantic import BaseModel, Field


class PlaceCreate(BaseModel):
    libelle: str = Field(min_length=1, max_length=120)


class PlaceUpdate(BaseModel):
    libelle: Optional[str] = Field(default=None, min_length=1, max_length=120)
    actif: Optional[bool] = None
    update_positions: bool = False


class RoleUpdate(BaseModel):
    code_role: str = Field(min_length=1, max_length=80)


class ForcePosition(BaseModel):
    id_agent: int = Field(gt=0)
    id_type_position: int = Field(gt=0)
    date_debut: date
    date_fin: date
    motif: Optional[str] = Field(default=None, max_length=500)


def _require_admin(conn: sqlite3.Connection, agent: dict) -> int:
    row = conn.execute(
        """SELECT a.id_agent, r.code_role, COALESCE(r.acces_admin, 0) AS acces_admin
           FROM agents a LEFT JOIN roles r ON r.id_role = a.id_role
           WHERE a.id_agent = ? AND COALESCE(a.actif, 1) = 1""",
        (int(agent["id_agent"]),),
    ).fetchone()
    if row is None or (str(row["code_role"] or "").upper() != "ADMIN" and not row["acces_admin"]):
        raise HTTPException(status_code=403, detail="Accès administrateur requis.")
    return int(row["id_agent"])


def _audit(conn, actor_id: int, action: str, table: str, target_id: Optional[int],
           old: Optional[dict], new: Optional[dict], details: str) -> None:
    conn.execute(
        """INSERT INTO historique_audit
           (id_auteur, type_action, cible_table, id_enregistrement_cible,
            anciennes_valeurs, nouvelles_valeurs, details)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (actor_id, action, table, target_id,
         json.dumps(old, ensure_ascii=False) if old is not None else None,
         json.dumps(new, ensure_ascii=False) if new is not None else None,
         details),
    )


