"""Manager bulk planning creation endpoint."""

from datetime import date
import json
from typing import Callable, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from db.connection import DatabaseConnectionManager
from services.manager_access import (
    ManagerAccessError,
    require_manager_permission,
    resolve_manager_access,
    validate_manager_agent_ids,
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
    cur,
    *,
    actor_id: int,
    action: str,
    table: str,
    target_id,
    old_values,
    new_values,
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


def build_manager_bulk_planning_router(
    *,
    get_db_manager: Callable,
    get_current_agent: Callable,
) -> APIRouter:
    router = APIRouter()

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
    
                # Replace active overlapping positions logically so their rows,
                # validation decisions and audit trail remain available.
                positions_to_cancel = []
                for target_id in agent_ids:
                    conflicts = conn.execute(
                        """
                        SELECT id_position, statut_global, version
                        FROM positions_administratives
                        WHERE id_agent = ?
                          AND UPPER(TRIM(COALESCE(statut_global, ''))) IN
                              ('VALIDE', 'VALIDEE', 'VALIDÉ', 'VALIDÉE', 'EN_ATTENTE')
                          AND date_debut <= ? AND date_fin >= ?
                        ORDER BY id_position;
                        """,
                        (target_id, end.isoformat(), start.isoformat()),
                    ).fetchall()
                    positions_to_cancel.extend(
                        (target_id, row["id_position"], row["statut_global"], row["version"])
                        for row in conflicts
                    )

                cancelled_ids = []
                cur = conn.cursor()
                for target_id, position_id, old_status, version in positions_to_cancel:
                    cur.execute(
                        """
                        UPDATE positions_administratives
                        SET statut_global = 'ANNULE', etape_courante = 0,
                            saisi_par = ?, date_derniere_modif = CURRENT_TIMESTAMP,
                            version = version + 1
                        WHERE id_position = ? AND version = ?;
                        """,
                        (int(agent["id_agent"]), position_id, version),
                    )
                    if cur.rowcount != 1:
                        raise HTTPException(
                            status_code=409,
                            detail="Une position a été modifiée simultanément. Rechargez le planning.",
                        )
                    cur.execute(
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
                        (position_id,),
                    )
                    _write_audit(
                        cur,
                        actor_id=int(agent["id_agent"]),
                        action="ANNULATION_POSITION",
                        table="positions_administratives",
                        target_id=position_id,
                        old_values={"statut_global": old_status, "version": version},
                        new_values={"statut_global": "ANNULE", "version": version + 1},
                        details=f"Annulation de la position #{position_id} par une création groupée Manager.",
                    )
                    cancelled_ids.append(position_id)
    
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
                        "positions_annulees": cancelled_ids,
                        "positions_creees": created_ids,
                    },
                    details=f"Création groupée de {len(created_ids)} positions Manager.",
                )
            return {
                "updated": True,
                "count": len(created_ids),
                "ids": created_ids,
                "cancelled_count": len(cancelled_ids),
                "cancelled_ids": cancelled_ids,
            }
        except ManagerAccessError as exc:
            _raise_http_access_error(exc)
    
    
    return router
