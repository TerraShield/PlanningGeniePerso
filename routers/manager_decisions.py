"""Manager request decision endpoint."""

import json
import sqlite3
from typing import Callable, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from db.connection import DatabaseConnectionManager
from services.manager_access import (
    ManagerAccessError,
    require_manager_permission,
    require_position_in_manager_scope,
    resolve_manager_access,
)


class ManagerDecisionRequest(BaseModel):
    action: str = Field(pattern=r"^(VALIDER|REFUSER)$")
    commentaire: Optional[str] = Field(default=None, max_length=500)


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
            actor_id,
            action,
            table,
            target_id,
            json.dumps(old_values, ensure_ascii=False) if old_values is not None else None,
            json.dumps(new_values, ensure_ascii=False) if new_values is not None else None,
            details,
        ),
    )


def build_manager_decisions_router(
    *,
    get_db_manager: Callable,
    get_current_agent: Callable,
) -> APIRouter:
    router = APIRouter()

    @router.post("/api/manager/requests/{id_position}/decision")
    def decide_manager_request(
        id_position: int,
        payload: ManagerDecisionRequest,
        agent: dict = Depends(get_current_agent),
        db_manager: DatabaseConnectionManager = Depends(get_db_manager),
    ):
        try:
            with db_manager.connect(immediate=True) as conn:
                access = resolve_manager_access(conn, int(agent["id_agent"]))
                require_manager_permission(access, "can_validate")
                position = require_position_in_manager_scope(
                    conn, access["id_titulaire"], id_position
                )
                if str(position.get("statut_global") or "").strip().upper() != "EN_ATTENTE":
                    raise HTTPException(status_code=409, detail="Cette demande n'est plus en attente.")
    
                new_status = "VALIDE" if payload.action == "VALIDER" else "REFUSE"
                cur = conn.cursor()
                cur.execute(
                    """
                    UPDATE positions_administratives
                    SET statut_global = ?, date_derniere_modif = CURRENT_TIMESTAMP,
                        version = version + 1
                    WHERE id_position = ? AND version = ?;
                    """,
                    (new_status, id_position, position["version"]),
                )
                if cur.rowcount != 1:
                    raise HTTPException(status_code=409, detail="La demande a été modifiée simultanément.")
    
                cur.execute(
                    """
                    UPDATE validations_suivi
                    SET statut_etape = ?, id_valideur_effectif = ?,
                        commentaire = ?, date_decision = CURRENT_TIMESTAMP
                    WHERE id_position = ?
                      AND ordre_etape = COALESCE(?, 1)
                      AND statut_etape = 'EN_ATTENTE';
                    """,
                    (
                        new_status,
                        agent["id_agent"],
                        payload.commentaire,
                        id_position,
                        position.get("etape_courante"),
                    ),
                )
                _write_audit(
                    cur,
                    actor_id=int(agent["id_agent"]),
                    action="VALIDATION_N1" if new_status == "VALIDE" else "REFUS",
                    table="positions_administratives",
                    target_id=id_position,
                    old_values={"statut_global": position["statut_global"]},
                    new_values={"statut_global": new_status},
                    details=f"Décision Manager par agent #{agent['id_agent']}.",
                )
            return {"updated": True, "id_position": id_position, "statut_global": new_status}
        except ManagerAccessError as exc:
            _raise_http_access_error(exc)
    
    
    
    return router
