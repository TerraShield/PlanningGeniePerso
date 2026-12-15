"""Manager API routes with server-enforced team and permission boundaries.

This module receives application dependencies from create_app(); it does not
create global database or identity-provider instances.
"""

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
    validate_manager_agent_ids,
)
from routers.manager_dashboard import build_manager_dashboard_router
from routers.manager_decisions import (
    ManagerDecisionRequest,
    build_manager_decisions_router,
)
from routers.manager_positions import (
    ManagerPositionUpdateRequest,
    build_manager_positions_router,
)


class ManagerBulkPlanningRequest(BaseModel):
    id_agents: list[int] = Field(default_factory=list, max_length=500)
    date_debut: Optional[date] = None
    date_fin: Optional[date] = None
    code_type: str = Field(min_length=1, max_length=80)
    emplacement: Optional[str] = Field(default=None, max_length=120)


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



def build_manager_router(
    *,
    get_db_manager: Callable,
    get_current_agent: Callable,
) -> APIRouter:
    router = APIRouter()
    router.include_router(
        build_manager_dashboard_router(
            get_db_manager=get_db_manager,
            get_current_agent=get_current_agent,
        )
    )
    router.include_router(
        build_manager_decisions_router(
            get_db_manager=get_db_manager,
            get_current_agent=get_current_agent,
        )
    )
    router.include_router(
        build_manager_positions_router(
            get_db_manager=get_db_manager,
            get_current_agent=get_current_agent,
        )
    )

    @router.post("/api/manager/planning/bulk")
    def apply_manager_bulk_planning(
        payload: ManagerBulkPlanningRequest,
        agent: dict = Depends(get_current_agent),
        db_manager: DatabaseConnectionManager = Depends(get_db_manager),
    ):
        chosen_code = payload.code_type.strip().upper()
        if chosen_code not in ("PRESENT", "MISSION", "STAGE"):
            raise HTTPException(
                status_code=400,
                detail="Seules les positions PRESENT, MISSION et STAGE sont autorisées.",
            )
        start = payload.date_debut or date.today()
        end = payload.date_fin or start
        if end < start:
            raise HTTPException(status_code=400, detail="La date de fin doit être supérieure ou égale à la date de début.")

        try:
            with db_manager.connect(immediate=True) as conn:
                access = resolve_manager_access(conn, int(agent["id_agent"]))
                require_manager_permission(access, "can_edit_planning")
                requested_ids = payload.id_agents
                if not requested_ids:
                    requested_ids = [
                        int(row["id_agent"]) for row in conn.execute(
                            """
                            SELECT id_agent FROM agents
                            WHERE COALESCE(actif, 1) = 1 AND id_responsable_n1 = ?
                            ORDER BY id_agent;
                            """,
                            (access["id_titulaire"],),
                        ).fetchall()
                    ]
                agent_ids = validate_manager_agent_ids(
                    conn, access["id_titulaire"], requested_ids
                )

                emplacement = None
                if chosen_code in ("MISSION", "STAGE") and payload.emplacement:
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

                type_row = conn.execute(
                    """
                    SELECT id_type_position FROM types_positions
                    WHERE UPPER(code_type) = ? AND COALESCE(actif, 1) = 1;
                    """,
                    (chosen_code,),
                ).fetchone()
                if type_row is None:
                    raise HTTPException(status_code=404, detail="Type de position introuvable.")
                type_id = int(type_row["id_type_position"])

                # Do not silently destroy or truncate existing approved positions.
                # A later planning workflow can add an explicit conflict-resolution UI.
                for target_id in agent_ids:
                    conflict = conn.execute(
                        """
                        SELECT id_position FROM positions_administratives
                        WHERE id_agent = ?
                          AND UPPER(TRIM(COALESCE(statut_global, ''))) = 'VALIDE'
                          AND date_debut <= ? AND date_fin >= ?
                        LIMIT 1;
                        """,
                        (target_id, end.isoformat(), start.isoformat()),
                    ).fetchone()
                    if conflict:
                        raise HTTPException(
                            status_code=409,
                            detail=f"Une position validée chevauche la période pour l'agent #{target_id}.",
                        )

                cur = conn.cursor()
                created_ids = []
                for target_id in agent_ids:
                    cur.execute(
                        """
                        INSERT INTO positions_administratives (
                            id_agent, id_type_position, date_debut, demi_journee_debut,
                            date_fin, demi_journee_fin, emplacement, motif,
                            statut_global, etape_courante, saisi_par
                        ) VALUES (?, ?, ?, 'MATIN', ?, 'APRES_MIDI', ?,
                                  'Mise à jour rapide Manager', 'VALIDE', 1, ?);
                        """,
                        (
                            target_id, type_id, start.isoformat(), end.isoformat(),
                            emplacement, agent["id_agent"],
                        ),
                    )
                    created_ids.append(int(cur.lastrowid))
                _write_audit(
                    cur,
                    actor_id=int(agent["id_agent"]),
                    action="MODIF_PLANNING",
                    table="positions_administratives",
                    target_id=None,
                    old_values=None,
                    new_values={
                        "id_type_position": type_id,
                        "date_debut": start.isoformat(),
                        "date_fin": end.isoformat(),
                        "agents": agent_ids,
                        "positions_creees": created_ids,
                    },
                    details=f"Création groupée de {len(created_ids)} positions Manager.",
                )
            return {"updated": True, "count": len(created_ids), "ids": created_ids}
        except ManagerAccessError as exc:
            _raise_http_access_error(exc)

    return router
