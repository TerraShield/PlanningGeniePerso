"""Manager dashboard and reference-data read endpoints."""

import sqlite3
from datetime import date, timedelta
from typing import Callable, Optional

from fastapi import APIRouter, Depends, HTTPException, Query

from db.connection import DatabaseConnectionManager
from services.manager_rationnaire import _build_rationnaire_forecast
from services.manager_access import (
    ManagerAccessError,
    require_manager_permission,
    resolve_manager_access,
)


def _raise_http_access_error(exc: ManagerAccessError) -> None:
    raise HTTPException(status_code=exc.status_code, detail=exc.detail)


def build_manager_dashboard_router(
    *,
    get_db_manager: Callable,
    get_current_agent: Callable,
) -> APIRouter:
    router = APIRouter()

    @router.get("/api/manager/dashboard")
    def get_manager_dashboard(
        start_date: Optional[str] = Query(default=None, description="Format YYYY-MM-DD"),
        agent: dict = Depends(get_current_agent),
        db_manager: DatabaseConnectionManager = Depends(get_db_manager),
    ):
        try:
            access_day = date.today()
            access = None
            with db_manager.connect() as conn:
                access = resolve_manager_access(conn, int(agent["id_agent"]), access_day)
                reference_day = date.fromisoformat(start_date) if start_date else access_day
                monday = reference_day - timedelta(days=reference_day.weekday())
                days = [(monday + timedelta(days=offset)).isoformat() for offset in range(7)]
                conn.row_factory = sqlite3.Row
                team_rows = conn.execute(
                    """
                    SELECT a.id_agent, a.matricule, a.login_windows, a.nom, a.prenom,
                           a.id_service, a.id_responsable_n1,
                           COALESCE(r.code_role, 'AGENT') AS code_role
                    FROM agents a
                    LEFT JOIN roles r ON r.id_role = a.id_role
                    WHERE COALESCE(a.actif, 1) = 1
                      AND a.id_responsable_n1 = ?
                    ORDER BY a.nom, a.prenom;
                    """,
                    (access["id_titulaire"],),
                ).fetchall()
                members = [dict(row) for row in team_rows]
                team_ids = [int(member["id_agent"]) for member in members]

                types = [
                    dict(row) for row in conn.execute(
                        """
                        SELECT id_type_position, code_type, libelle, categorie, couleur_hex,
                               compte_rationnaire, necessite_validation
                        FROM types_positions
                        WHERE COALESCE(actif, 1) = 1
                        ORDER BY id_type_position;
                        """
                    ).fetchall()
                ]
                planning = []
                pending = []
                present_today_ids = set()
                if team_ids:
                    marks = ",".join("?" for _ in team_ids)
                    today_positions = conn.execute(
                        f"""
                        SELECT p.id_agent, p.id_position, p.date_debut, tp.code_type
                        FROM positions_administratives p
                        JOIN types_positions tp ON tp.id_type_position = p.id_type_position
                        WHERE p.id_agent IN ({marks})
                          AND p.date_debut <= ? AND p.date_fin >= ?
                          AND UPPER(TRIM(COALESCE(p.statut_global, ''))) NOT IN
                              ('REFUSE', 'REFUSÉ', 'REFUSEE', 'REFUSÉE', 'ANNULE', 'ANNULÉ')
                        ORDER BY p.date_debut, p.id_position;
                        """,
                        (*team_ids, access_day.isoformat(), access_day.isoformat()),
                    ).fetchall()
                    latest_position_by_agent = {
                        int(row["id_agent"]): row for row in today_positions
                    }
                    present_today_ids = {
                        agent_id
                        for agent_id, row in latest_position_by_agent.items()
                        if str(row["code_type"] or "").strip().upper() == "PRESENT"
                    }
                    marks = ",".join("?" for _ in team_ids)
                    planning = [
                        dict(row) for row in conn.execute(
                            f"""
                            SELECT p.id_position, p.id_agent, p.id_type_position,
                                   tp.code_type, tp.libelle AS type_libelle, tp.categorie,
                                   tp.couleur_hex, p.date_debut, p.date_fin, p.emplacement,
                                   p.motif, p.statut_global, p.version
                            FROM positions_administratives p
                            JOIN types_positions tp ON tp.id_type_position = p.id_type_position
                            WHERE p.id_agent IN ({marks})
                              AND p.date_debut <= ? AND p.date_fin >= ?
                              AND UPPER(TRIM(COALESCE(p.statut_global, ''))) NOT IN
                                  ('REFUSE', 'REFUSÉ', 'REFUSEE', 'REFUSÉE', 'ANNULE', 'ANNULÉ')
                            ORDER BY p.date_debut, p.id_position;
                            """,
                            (*team_ids, days[-1], days[0]),
                        ).fetchall()
                    ]
                    pending = [
                        dict(row) for row in conn.execute(
                            f"""
                            SELECT p.id_position, p.id_agent, a.nom, a.prenom,
                                   tp.code_type, tp.libelle AS type_libelle,
                                   p.date_debut, p.date_fin, p.emplacement,
                                   p.motif, p.statut_global
                            FROM positions_administratives p
                            JOIN agents a ON a.id_agent = p.id_agent
                            JOIN types_positions tp ON tp.id_type_position = p.id_type_position
                            WHERE p.id_agent IN ({marks})
                              AND UPPER(TRIM(COALESCE(p.statut_global, ''))) = 'EN_ATTENTE'
                            ORDER BY p.date_debut, p.id_position;
                            """,
                            tuple(team_ids),
                        ).fetchall()
                    ]
                rationnaire_s1 = _build_rationnaire_forecast(conn, team_ids, access_day)
                return {
                    "id_titulaire_effectif": access["id_titulaire"],
                    "suppleance_en_cours": access if access["delegated"] else None,
                    "permissions": {
                        "validation": access["can_validate"],
                        "planning": access["can_edit_planning"],
                    },
                    "days": days,
                    "team_members": members,
                    "types_positions": types,
                    "planning": planning,
                    "pending_requests": pending,
                    "rationnaire_s1": rationnaire_s1,
                    "kpis": {
                        "total_equipe": len(members),
                        "presents_aujourd_hui": len(present_today_ids),
                        "demandes_en_attente": len(pending),
                    },
                }
        except ManagerAccessError as exc:
            _raise_http_access_error(exc)
        except ValueError:
            raise HTTPException(status_code=400, detail="Date de début invalide. Format attendu : YYYY-MM-DD.")

    @router.get("/api/manager/places")
    def list_manager_places(
        agent: dict = Depends(get_current_agent),
        db_manager: DatabaseConnectionManager = Depends(get_db_manager),
    ):
        try:
            with db_manager.connect() as conn:
                access = resolve_manager_access(conn, int(agent["id_agent"]))
                require_manager_permission(access, "can_edit_planning")
                conn.row_factory = sqlite3.Row
                rows = conn.execute(
                    """
                    SELECT id_lieu, libelle
                    FROM lieux_autorises
                    WHERE COALESCE(actif, 1) = 1
                    ORDER BY libelle COLLATE NOCASE;
                    """
                ).fetchall()
                return {"places": [dict(row) for row in rows]}
        except ManagerAccessError as exc:
            _raise_http_access_error(exc)

    return router
