"""Manager planning position update and deletion endpoints."""

import json
import sqlite3
from datetime import date
from typing import Callable, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from db.connection import DatabaseConnectionManager
from services.manager_access import (
    ManagerAccessError,
    require_agent_in_manager_scope,
    require_manager_permission,
    require_position_in_manager_scope,
    resolve_manager_access,
)


class ManagerPositionUpdateRequest(BaseModel):
    id_position: int
    code_type: Optional[str] = None
    date_debut: Optional[date] = None
    date_fin: Optional[date] = None
    emplacement: Optional[str] = Field(default=None, max_length=120)
    motif: Optional[str] = Field(default=None, max_length=500)
    nouvel_agent_id: Optional[int] = None


def _raise_http_access_error(exc: ManagerAccessError) -> None:
    raise HTTPException(status_code=exc.status_code, detail=exc.detail)


def _write_audit(
    cur: sqlite3.Cursor,
    *,
    actor_id: int,
    action: str,
    table: str,
    target_id: Optional[int],
    old_values: Optional[dict],
    new_values: Optional[dict],
    details: str,
) -> None:
    cur.execute(
        """
        INSERT INTO historique_audit (
            id_auteur, type_action, cible_table, id_enregistrement_cible,
            anciennes_valeurs, nouvelles_valeurs, details
        ) VALUES (?, ?, ?, ?, ?, ?, ?);
        """,
        (
            actor_id, action, table, target_id,
            json.dumps(old_values, ensure_ascii=False) if old_values is not None else None,
            json.dumps(new_values, ensure_ascii=False) if new_values is not None else None,
            details,
        ),
    )


def build_manager_positions_router(
    *,
    get_db_manager: Callable,
    get_current_agent: Callable,
) -> APIRouter:
    router = APIRouter()

    @router.patch("/api/manager/planning/position")
    def update_manager_position(
        payload: ManagerPositionUpdateRequest,
        agent: dict = Depends(get_current_agent),
        db_manager: DatabaseConnectionManager = Depends(get_db_manager),
    ):
        try:
            with db_manager.connect(immediate=True) as conn:
                access = resolve_manager_access(conn, int(agent["id_agent"]))
                require_manager_permission(access, "can_edit_planning")
                row = require_position_in_manager_scope(
                    conn, access["id_titulaire"], payload.id_position
                )
                new_agent_id = payload.nouvel_agent_id or int(row["id_agent"])
                require_agent_in_manager_scope(conn, access["id_titulaire"], new_agent_id)
    
                start = payload.date_debut or date.fromisoformat(row["date_debut"])
                end = payload.date_fin or date.fromisoformat(row["date_fin"])
                if end < start:
                    raise HTTPException(status_code=400, detail="La date de fin doit être supérieure ou égale à la date de début.")
    
                type_id = int(row["id_type_position"])
                code_type = None
                if payload.code_type:
                    type_row = conn.execute(
                        """
                        SELECT id_type_position, code_type
                        FROM types_positions
                        WHERE UPPER(code_type) = UPPER(?) AND COALESCE(actif, 1) = 1;
                        """,
                        (payload.code_type.strip(),),
                    ).fetchone()
                    if type_row is None:
                        raise HTTPException(status_code=400, detail="Type de position inconnu ou inactif.")
                    type_id = int(type_row["id_type_position"])
                    code_type = str(type_row["code_type"]).strip().upper()
                else:
                    type_row = conn.execute(
                        "SELECT code_type FROM types_positions WHERE id_type_position = ?;",
                        (type_id,),
                    ).fetchone()
                    code_type = str(type_row["code_type"] if type_row else "").strip().upper()
    
                emplacement = row["emplacement"]
                if payload.emplacement is not None:
                    cleaned = " ".join(payload.emplacement.split())
                    if cleaned:
                        place = conn.execute(
                            """
                            SELECT libelle FROM lieux_autorises
                            WHERE COALESCE(actif, 1) = 1
                              AND LOWER(TRIM(libelle)) = LOWER(?);
                            """,
                            (cleaned,),
                        ).fetchone()
                        if place is None:
                            raise HTTPException(status_code=400, detail="Lieu non autorisé.")
                        emplacement = place["libelle"]
                    else:
                        emplacement = None
                elif code_type not in ("MISSION", "STAGE"):
                    emplacement = None
    
                new_motif = payload.motif if payload.motif is not None else row["motif"]
                cur = conn.cursor()
                cur.execute(
                    """
                    UPDATE positions_administratives
                    SET id_agent = ?, id_type_position = ?, date_debut = ?,
                        date_fin = ?, emplacement = ?, motif = ?, saisi_par = ?,
                        date_derniere_modif = CURRENT_TIMESTAMP, version = version + 1
                    WHERE id_position = ? AND version = ?;
                    """,
                    (
                        new_agent_id, type_id, start.isoformat(), end.isoformat(),
                        emplacement, new_motif, agent["id_agent"],
                        payload.id_position, row["version"],
                    ),
                )
                if cur.rowcount != 1:
                    raise HTTPException(status_code=409, detail="La position a été modifiée simultanément.")
                _write_audit(
                    cur,
                    actor_id=int(agent["id_agent"]),
                    action="MODIF_PLANNING",
                    table="positions_administratives",
                    target_id=payload.id_position,
                    old_values={
                        "id_agent": row["id_agent"],
                        "id_type_position": row["id_type_position"],
                        "date_debut": row["date_debut"],
                        "date_fin": row["date_fin"],
                        "emplacement": row["emplacement"],
                        "motif": row["motif"],
                    },
                    new_values={
                        "id_agent": new_agent_id,
                        "id_type_position": type_id,
                        "date_debut": start.isoformat(),
                        "date_fin": end.isoformat(),
                        "emplacement": emplacement,
                        "motif": new_motif,
                    },
                    details=f"Modification Manager par agent #{agent['id_agent']}.",
                )
            return {"updated": True, "id_position": payload.id_position}
        except ManagerAccessError as exc:
            _raise_http_access_error(exc)
    
    
    
        @router.delete("/api/manager/planning/position/{id_position}")
        def delete_manager_position(
            id_position: int,
            agent: dict = Depends(get_current_agent),
            db_manager: DatabaseConnectionManager = Depends(get_db_manager),
        ):
            try:
                with db_manager.connect(immediate=True) as conn:
                    access = resolve_manager_access(conn, int(agent["id_agent"]))
                    require_manager_permission(access, "can_edit_planning")
                    row = require_position_in_manager_scope(
                        conn, access["id_titulaire"], id_position
                    )
                    cur = conn.cursor()
                    cur.execute(
                        "DELETE FROM positions_administratives WHERE id_position = ? AND version = ?;",
                        (id_position, row["version"]),
                    )
                    if cur.rowcount != 1:
                        raise HTTPException(status_code=409, detail="La position a été modifiée simultanément.")
                    _write_audit(
                        cur,
                        actor_id=int(agent["id_agent"]),
                        action="MODIF_PLANNING",
                        table="positions_administratives",
                        target_id=id_position,
                        old_values=row,
                        new_values=None,
                        details="Suppression de position par Manager.",
                    )
                return {"deleted": True, "id_position": id_position}
            except ManagerAccessError as exc:
                _raise_http_access_error(exc)
        

    return router
