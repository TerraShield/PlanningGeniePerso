"""Manager planning position creation, update, and cancellation endpoints."""

import json
import sqlite3
from datetime import date
from typing import Callable, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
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
    version: int = Field(..., ge=1)
    code_type: Optional[str] = None
    date_debut: Optional[date] = None
    date_fin: Optional[date] = None
    emplacement: Optional[str] = Field(default=None, max_length=120)
    motif: Optional[str] = Field(default=None, max_length=500)
    nouvel_agent_id: Optional[int] = None


class ManagerPositionCreateRequest(BaseModel):
    id_agent: int
    code_type: str = Field(min_length=1, max_length=80)
    date_debut: date
    date_fin: date
    emplacement: Optional[str] = Field(default=None, max_length=120)
    motif: Optional[str] = Field(default=None, max_length=500)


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

    @router.post("/api/manager/planning/position", status_code=201)
    def create_manager_position(
        payload: ManagerPositionCreateRequest,
        agent: dict = Depends(get_current_agent),
        db_manager: DatabaseConnectionManager = Depends(get_db_manager),
    ):
        chosen_code = payload.code_type.strip().upper()
        if chosen_code not in ("PRESENT", "MISSION", "STAGE"):
            raise HTTPException(
                status_code=400,
                detail="Seules les positions PRESENT, MISSION et STAGE sont autorisées.",
            )
        if payload.date_fin < payload.date_debut:
            raise HTTPException(
                status_code=400,
                detail="La date de fin doit être supérieure ou égale à la date de début.",
            )

        try:
            with db_manager.connect(immediate=True) as conn:
                access = resolve_manager_access(conn, int(agent["id_agent"]))
                require_manager_permission(access, "can_edit_planning")
                require_agent_in_manager_scope(
                    conn, access["id_titulaire"], payload.id_agent
                )
                type_row = conn.execute(
                    """
                    SELECT id_type_position FROM types_positions
                    WHERE UPPER(TRIM(code_type)) = ? AND COALESCE(actif, 1) = 1;
                    """,
                    (chosen_code,),
                ).fetchone()
                if type_row is None:
                    raise HTTPException(status_code=400, detail="Type de position inconnu ou inactif.")

                emplacement = None
                if chosen_code in ("MISSION", "STAGE") and not payload.emplacement:
                    raise HTTPException(status_code=400, detail="Un lieu autorisé est obligatoire pour ce type de position.")
                if payload.emplacement and chosen_code in ("MISSION", "STAGE"):
                    cleaned = " ".join(payload.emplacement.split())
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

                start = payload.date_debut.isoformat()
                end = payload.date_fin.isoformat()
                conflict = conn.execute(
                    """
                    SELECT id_position FROM positions_administratives
                    WHERE id_agent = ?
                      AND UPPER(TRIM(COALESCE(statut_global, ''))) NOT IN
                          ('REFUSE', 'REFUSÉ', 'REFUSEE', 'REFUSÉE',
                           'ANNULE', 'ANNULÉ', 'ANNULEE', 'ANNULÉE')
                      AND date_debut <= ? AND date_fin >= ?
                    LIMIT 1;
                    """,
                    (payload.id_agent, end, start),
                ).fetchone()
                if conflict:
                    raise HTTPException(
                        status_code=409,
                        detail="Une autre position couvre déjà une partie de cette période.",
                    )

                cur = conn.execute(
                    """
                    INSERT INTO positions_administratives (
                        id_agent, id_type_position, date_debut, date_fin,
                        emplacement, motif, statut_global, etape_courante, saisi_par
                    ) VALUES (?, ?, ?, ?, ?, ?, 'VALIDE', 0, ?);
                    """,
                    (
                        payload.id_agent, int(type_row["id_type_position"]),
                        start, end, emplacement,
                        " ".join((payload.motif or "").split()) or None,
                        int(agent["id_agent"]),
                    ),
                )
                position_id = int(cur.lastrowid)
                _write_audit(
                    conn.cursor(),
                    actor_id=int(agent["id_agent"]),
                    action="MODIF_PLANNING",
                    table="positions_administratives",
                    target_id=position_id,
                    old_values=None,
                    new_values={
                        "id_agent": payload.id_agent,
                        "id_type_position": int(type_row["id_type_position"]),
                        "code_type": chosen_code,
                        "date_debut": start,
                        "date_fin": end,
                        "emplacement": emplacement,
                        "motif": " ".join((payload.motif or "").split()) or None,
                        "statut_global": "VALIDE",
                    },
                    details=f"Création d'une position Manager pour l'agent #{payload.id_agent}.",
                )
            return {"created": True, "id_position": position_id, "version": 1}
        except ManagerAccessError as exc:
            _raise_http_access_error(exc)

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
                        payload.id_position, payload.version,
                    ),
                )
                if cur.rowcount != 1:
                    raise HTTPException(status_code=409, detail="La position a été modifiée simultanément. Rechargez le planning.")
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
    def cancel_manager_position(
        id_position: int,
        version: int = Query(..., ge=1),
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
                status = str(row.get("statut_global") or "").strip().upper()
                if status in {"ANNULE", "ANNULEE", "ANNULÉ", "ANNULÉE"}:
                    raise HTTPException(status_code=400, detail="Cette position est déjà annulée.")
                if status in {"REFUSE", "REFUSÉ", "REFUSEE", "REFUSÉE"}:
                    raise HTTPException(status_code=400, detail="Une position refusée ne peut pas être annulée.")
                if status not in {"EN_ATTENTE", "VALIDE", "VALIDEE", "VALIDÉ", "VALIDÉE"}:
                    raise HTTPException(status_code=400, detail="Le statut actuel ne permet pas l'annulation.")

                cur = conn.execute(
                    """
                    UPDATE positions_administratives
                    SET statut_global = 'ANNULE', etape_courante = 0,
                        saisi_par = ?, date_derniere_modif = CURRENT_TIMESTAMP,
                        version = version + 1
                    WHERE id_position = ? AND version = ?;
                    """,
                    (int(agent["id_agent"]), id_position, version),
                )
                if cur.rowcount != 1:
                    raise HTTPException(
                        status_code=409,
                        detail="La position a été modifiée simultanément. Rechargez le planning.",
                    )
                conn.execute(
                    """
                    UPDATE validations_suivi
                    SET statut_etape = 'A_REVOIR',
                        commentaire = CASE
                            WHEN commentaire IS NULL OR TRIM(commentaire) = ''
                            THEN 'Étape invalidée par l’annulation de la position.'
                            ELSE commentaire || char(10) || 'Étape invalidée par l’annulation de la position.'
                        END,
                        date_decision = CURRENT_TIMESTAMP
                    WHERE id_position = ? AND statut_etape = 'EN_ATTENTE';
                    """,
                    (id_position,),
                )
                _write_audit(
                    conn.cursor(),
                    actor_id=int(agent["id_agent"]),
                    action="ANNULATION_POSITION",
                    table="positions_administratives",
                    target_id=id_position,
                    old_values=row,
                    new_values={"statut_global": "ANNULE", "version": version + 1},
                    details=f"Annulation de la position #{id_position} par un Manager.",
                )
            return {"cancelled": True, "id_position": id_position, "version": version + 1}
        except ManagerAccessError as exc:
            _raise_http_access_error(exc)

    return router
