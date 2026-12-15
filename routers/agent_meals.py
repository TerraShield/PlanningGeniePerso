"""Agent meal-exclusion endpoints."""

import json
import sqlite3
from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from auth.dependencies import get_current_agent, get_db_manager
from db.connection import DatabaseConnectionManager


class MealExclusionRequest(BaseModel):
    date_jour: date
    non_mangeant: bool = True
    motif: Optional[str] = Field(default=None, max_length=250)


def build_agent_meals_router() -> APIRouter:
    router = APIRouter()

    @router.get("/api/agent/repas")
    def get_agent_meal_exclusions(
        month: Optional[str] = Query(default=None, description="Format YYYY-MM"),
        agent: dict = Depends(get_current_agent),
        db_manager: DatabaseConnectionManager = Depends(get_db_manager),
    ):
        if month is None:
            today = date.today()
            year, month_number = today.year, today.month
        else:
            try:
                if len(month) != 7 or month[4] != "-":
                    raise ValueError
                year, month_number = (int(part) for part in month.split("-"))
                date(year, month_number, 1)
            except (TypeError, ValueError):
                raise HTTPException(status_code=400, detail="Mois invalide. Format attendu : YYYY-MM.")
    
        month_start = date(year, month_number, 1)
        month_end = (
            date(year + 1, 1, 1)
            if month_number == 12
            else date(year, month_number + 1, 1)
        )
    
        with db_manager.connect() as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                """
                SELECT date_jour, motif, date_maj
                FROM repas_exclusions
                WHERE id_agent = ?
                  AND date_jour >= ?
                  AND date_jour < ?
                ORDER BY date_jour;
                """,
                (agent["id_agent"], month_start.isoformat(), month_end.isoformat()),
            ).fetchall()
    
        return {
            "month": f"{year:04d}-{month_number:02d}",
            "exclusions": [dict(row) for row in rows],
        }
    
    
    @router.post("/api/agent/repas/non-mangeant")
    def set_agent_meal_exclusion(
        payload: MealExclusionRequest,
        agent: dict = Depends(get_current_agent),
        db_manager: DatabaseConnectionManager = Depends(get_db_manager),
    ):
        date_jour = payload.date_jour.isoformat()
        motif = (payload.motif or "").strip() or None
        if motif and len(motif) > 250:
            raise HTTPException(status_code=422, detail="Le motif ne peut pas dépasser 250 caractères.")
    
        with db_manager.connect(immediate=True) as conn:
            conn.row_factory = sqlite3.Row
            cur = conn.cursor()
            previous = cur.execute(
                """
                SELECT id_exclusion, date_jour, motif
                FROM repas_exclusions
                WHERE id_agent = ? AND date_jour = ?;
                """,
                (agent["id_agent"], date_jour),
            ).fetchone()
    
            if payload.non_mangeant:
                cur.execute(
                    """
                    INSERT INTO repas_exclusions (id_agent, date_jour, motif)
                    VALUES (?, ?, ?)
                    ON CONFLICT(id_agent, date_jour)
                    DO UPDATE SET
                        motif = excluded.motif,
                        date_maj = CURRENT_TIMESTAMP;
                    """,
                    (agent["id_agent"], date_jour, motif),
                )
                current = cur.execute(
                    """
                    SELECT id_exclusion, date_jour, motif
                    FROM repas_exclusions
                    WHERE id_agent = ? AND date_jour = ?;
                    """,
                    (agent["id_agent"], date_jour),
                ).fetchone()
                cur.execute(
                    """
                    INSERT INTO historique_audit (
                        id_auteur, type_action, cible_table, id_enregistrement_cible,
                        anciennes_valeurs, nouvelles_valeurs, details
                    )
                    VALUES (?, 'DECLARATION_NON_MANGEANT', 'repas_exclusions', ?, ?, ?, ?);
                    """,
                    (
                        agent["id_agent"],
                        current["id_exclusion"],
                        json.dumps(dict(previous), ensure_ascii=False) if previous else None,
                        json.dumps(dict(current), ensure_ascii=False),
                        f"Déclaration non mangeant pour le {date_jour}.",
                    ),
                )
                return {
                    "saved": True,
                    "date_jour": date_jour,
                    "motif": motif,
                }
    
            cur.execute(
                "DELETE FROM repas_exclusions WHERE id_agent = ? AND date_jour = ?;",
                (agent["id_agent"], date_jour),
            )
            deleted = cur.rowcount > 0
            if deleted:
                cur.execute(
                    """
                    INSERT INTO historique_audit (
                        id_auteur, type_action, cible_table, id_enregistrement_cible,
                        anciennes_valeurs, details
                    )
                    VALUES (?, 'RETRAIT_NON_MANGEANT', 'repas_exclusions', ?, ?, ?);
                    """,
                    (
                        agent["id_agent"],
                        previous["id_exclusion"],
                        json.dumps(dict(previous), ensure_ascii=False),
                        f"Retrait de la déclaration non mangeant pour le {date_jour}.",
                    ),
                )
    
        return {"deleted": deleted, "date_jour": date_jour}

    return router
