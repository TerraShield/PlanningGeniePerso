"""Admin route for directly forcing an administrative position."""

import sqlite3
from typing import Callable

from fastapi import APIRouter, Depends, HTTPException

from db.connection import DatabaseConnectionManager
from routers.admin_common import ForcePosition, _audit, _require_admin


def build_admin_positions_router(*, get_db_manager: Callable, get_current_agent: Callable) -> APIRouter:
    router = APIRouter()

    @router.post("/api/admin/positions/force", status_code=201)
    def force_position(payload: ForcePosition, agent: dict = Depends(get_current_agent),
                       db: DatabaseConnectionManager = Depends(get_db_manager)):
        if payload.date_fin < payload.date_debut:
            raise HTTPException(status_code=400, detail="La date de fin précède la date de début.")
        with db.connect(immediate=True) as conn:
            actor = _require_admin(conn, agent)
            conn.row_factory = sqlite3.Row
            target = conn.execute("SELECT id_agent FROM agents WHERE id_agent=? AND COALESCE(actif,1)=1", (payload.id_agent,)).fetchone()
            typ = conn.execute("SELECT id_type_position, code_type FROM types_positions WHERE id_type_position=? AND COALESCE(actif,1)=1", (payload.id_type_position,)).fetchone()
            if target is None or typ is None:
                raise HTTPException(status_code=404, detail="Agent ou type de position introuvable/inactif.")
            cur = conn.execute(
                """INSERT INTO positions_administratives
                   (id_agent,id_type_position,date_debut,date_fin,motif,statut_global,saisi_par)
                   VALUES (?,?,?,?,?,'VALIDE',?)""",
                (payload.id_agent,payload.id_type_position,payload.date_debut.isoformat(),
                 payload.date_fin.isoformat(),payload.motif or "Saisie / forçage Administrateur",actor))
            position_id = int(cur.lastrowid)
            _audit(conn, actor, "FORCAGE_POSITION_ADMIN", "positions_administratives", position_id,
                   None, {"id_agent":payload.id_agent,"id_type_position":payload.id_type_position,
                          "date_debut":payload.date_debut.isoformat(),"date_fin":payload.date_fin.isoformat(),
                          "statut_global":"VALIDE"}, "Position créée directement par l'administration.")
            return {"created": True, "id_position": position_id}

    return router
