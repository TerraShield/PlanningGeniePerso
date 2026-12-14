"""Manager delegation lifecycle routes.

Suppléances are kept as history: creation never silently deactivates another
record. Overlapping effective delegations are rejected transactionally.
"""
import json
import sqlite3
from datetime import date
from typing import Callable

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from db.connection import DatabaseConnectionManager
from services.manager_access import (
    ManagerAccessError,
    require_manager_permission,
    resolve_manager_access,
)


class ManagerDelegationRequest(BaseModel):
    id_suppleant: int = Field(gt=0)
    date_debut: date
    date_fin: date
    deleguer_validation: bool = True
    deleguer_planning: bool = True


def build_manager_delegations_router(
    *, get_db_manager: Callable, get_current_agent: Callable
) -> APIRouter:
    router = APIRouter()

    def authorize_owner(conn, agent):
        access = resolve_manager_access(conn, int(agent["id_agent"]))
        if access["delegated"]:
            raise HTTPException(
                status_code=403,
                detail="Un suppléant ne peut pas créer, modifier ou annuler une suppléance.",
            )
        require_manager_permission(access, "can_edit_planning")
        return int(access["id_titulaire"])

    @router.get("/api/manager/delegations")
    def list_delegations(
        agent: dict = Depends(get_current_agent),
        db: DatabaseConnectionManager = Depends(get_db_manager),
    ):
        try:
            with db.connect() as conn:
                titular_id = authorize_owner(conn, agent)
                conn.row_factory = sqlite3.Row
                rows = conn.execute(
                    """
                    SELECT s.id_suppleance, s.id_titulaire, s.id_suppleant,
                           s.date_debut, s.date_fin,
                           COALESCE(s.deleguer_validation, 1) AS deleguer_validation,
                           COALESCE(s.deleguer_planning, 1) AS deleguer_planning,
                           COALESCE(s.actif, 1) AS actif,
                           a.nom AS suppleant_nom, a.prenom AS suppleant_prenom
                    FROM suppleances s
                    JOIN agents a ON a.id_agent = s.id_suppleant
                    WHERE s.id_titulaire = ?
                    ORDER BY s.date_debut DESC, s.id_suppleance DESC;
                    """,
                    (titular_id,),
                ).fetchall()
                return {"delegations": [dict(row) for row in rows]}
        except ManagerAccessError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.detail)

    @router.get("/api/manager/delegation-candidates")
    def list_delegation_candidates(
        agent: dict = Depends(get_current_agent),
        db: DatabaseConnectionManager = Depends(get_db_manager),
    ):
        try:
            with db.connect() as conn:
                titular_id = authorize_owner(conn, agent)
                conn.row_factory = sqlite3.Row
                rows = conn.execute(
                    """
                    SELECT a.id_agent, a.nom, a.prenom,
                           COALESCE(r.code_role, 'AGENT') AS code_role
                    FROM agents a
                    LEFT JOIN roles r ON r.id_role = a.id_role
                    WHERE COALESCE(a.actif, 1) = 1
                      AND a.id_agent <> ?
                    ORDER BY a.nom, a.prenom;
                    """,
                    (titular_id,),
                ).fetchall()
                return {"candidates": [dict(row) for row in rows]}
        except ManagerAccessError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.detail)

    @router.post("/api/manager/delegations", status_code=201)
    def create_delegation(
        payload: ManagerDelegationRequest,
        agent: dict = Depends(get_current_agent),
        db: DatabaseConnectionManager = Depends(get_db_manager),
    ):
        if payload.date_fin < payload.date_debut:
            raise HTTPException(status_code=400, detail="La date de fin doit être supérieure ou égale à la date de début.")
        if not payload.deleguer_validation and not payload.deleguer_planning:
            raise HTTPException(status_code=400, detail="Une suppléance doit déléguer au moins un droit.")
        try:
            with db.connect(immediate=True) as conn:
                titular_id = authorize_owner(conn, agent)
                conn.row_factory = sqlite3.Row
                substitute = conn.execute(
                    "SELECT id_agent, nom, prenom FROM agents WHERE id_agent = ? AND COALESCE(actif, 1) = 1;",
                    (payload.id_suppleant,),
                ).fetchone()
                if substitute is None:
                    raise HTTPException(status_code=404, detail="Suppléant introuvable ou inactif.")
                if payload.id_suppleant == titular_id:
                    raise HTTPException(status_code=400, detail="Le titulaire ne peut pas être son propre suppléant.")

                conflict = conn.execute(
                    """
                    SELECT s.id_suppleance, s.id_titulaire, s.id_suppleant
                    FROM suppleances s
                    JOIN agents titular ON titular.id_agent = s.id_titulaire
                    JOIN agents substitute ON substitute.id_agent = s.id_suppleant
                    WHERE COALESCE(s.actif, 1) = 1
                      AND COALESCE(titular.actif, 1) = 1
                      AND COALESCE(substitute.actif, 1) = 1
                      AND s.date_debut <= ? AND s.date_fin >= ?
                      AND (COALESCE(s.deleguer_validation, 1) = 1
                           OR COALESCE(s.deleguer_planning, 1) = 1)
                      AND (s.id_suppleant = ? OR s.id_titulaire = ?)
                    LIMIT 1;
                    """,
                    (payload.date_fin.isoformat(), payload.date_debut.isoformat(),
                     payload.id_suppleant, titular_id),
                ).fetchone()
                if conflict:
                    raise HTTPException(
                        status_code=409,
                        detail="Un chevauchement existe déjà pour ce suppléant ou ce titulaire. Modifiez les dates ou clôturez l'ancienne suppléance.",
                    )

                cur = conn.execute(
                    """
                    INSERT INTO suppleances (
                        id_titulaire, id_suppleant, date_debut, date_fin,
                        deleguer_validation, deleguer_planning, actif
                    ) VALUES (?, ?, ?, ?, ?, ?, 1);
                    """,
                    (titular_id, payload.id_suppleant, payload.date_debut.isoformat(),
                     payload.date_fin.isoformat(), int(payload.deleguer_validation),
                     int(payload.deleguer_planning)),
                )
                delegation_id = int(cur.lastrowid)
                conn.execute(
                    """
                    INSERT INTO historique_audit (
                        id_auteur, type_action, cible_table, id_enregistrement_cible,
                        anciennes_valeurs, nouvelles_valeurs, details
                    ) VALUES (?, 'CREATION_SUPPLEANCE', 'suppleances', ?, NULL, ?, ?);
                    """,
                    (agent["id_agent"], delegation_id,
                     json.dumps({"id_titulaire": titular_id, "id_suppleant": payload.id_suppleant,
                                 "date_debut": payload.date_debut.isoformat(),
                                 "date_fin": payload.date_fin.isoformat(),
                                 "deleguer_validation": payload.deleguer_validation,
                                 "deleguer_planning": payload.deleguer_planning}, ensure_ascii=False),
                     "Création d'une suppléance."),
                )
                return {"created": True, "id_suppleance": delegation_id}
        except ManagerAccessError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.detail)

    @router.delete("/api/manager/delegations/{id_suppleance}")
    def cancel_delegation(
        id_suppleance: int,
        agent: dict = Depends(get_current_agent),
        db: DatabaseConnectionManager = Depends(get_db_manager),
    ):
        try:
            with db.connect(immediate=True) as conn:
                titular_id = authorize_owner(conn, agent)
                conn.row_factory = sqlite3.Row
                row = conn.execute(
                    "SELECT * FROM suppleances WHERE id_suppleance = ? AND id_titulaire = ?;",
                    (id_suppleance, titular_id),
                ).fetchone()
                if row is None:
                    raise HTTPException(status_code=404, detail="Suppléance introuvable.")
                if not row["actif"]:
                    raise HTTPException(status_code=409, detail="Cette suppléance est déjà clôturée.")
                conn.execute("UPDATE suppleances SET actif = 0 WHERE id_suppleance = ?;", (id_suppleance,))
                conn.execute(
                    """
                    INSERT INTO historique_audit (
                        id_auteur, type_action, cible_table, id_enregistrement_cible,
                        anciennes_valeurs, nouvelles_valeurs, details
                    ) VALUES (?, 'ANNULATION_SUPPLEANCE', 'suppleances', ?, ?, ?, ?);
                    """,
                    (agent["id_agent"], id_suppleance,
                     json.dumps(dict(row), ensure_ascii=False),
                     json.dumps({"actif": 0}),
                     "Clôture d'une suppléance par son titulaire."),
                )
                return {"cancelled": True, "id_suppleance": id_suppleance}
        except ManagerAccessError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.detail)

    return router
