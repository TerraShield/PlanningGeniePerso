"""Agent position-color preference endpoints."""

import sqlite3
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from auth.dependencies import get_current_agent, get_db_manager
from db.connection import DatabaseConnectionManager


class PositionColorUpdateRequest(BaseModel):
    id_type_position: int
    couleur_hex: str = Field(pattern=r"^#[0-9A-Fa-f]{6}$")


def build_agent_preferences_router() -> APIRouter:
    router = APIRouter()

    @router.patch("/api/agent/settings/colors")
    def update_position_colors(
        payload: PositionColorUpdateRequest,
        agent: dict = Depends(get_current_agent),
        db_manager: DatabaseConnectionManager = Depends(get_db_manager),
    ):
        with db_manager.connect() as conn:
            cur = conn.cursor()
            row = cur.execute(
                "SELECT id_type_position FROM types_positions WHERE id_type_position = ? AND actif = 1;",
                (payload.id_type_position,),
            ).fetchone()
            if not row:
                raise HTTPException(status_code=404, detail="Type de position introuvable.")
    
            cur.execute(
                """
                INSERT INTO preferences_couleurs_agent (id_agent, id_type_position, couleur_hex)
                VALUES (?, ?, ?)
                ON CONFLICT(id_agent, id_type_position)
                DO UPDATE SET couleur_hex = excluded.couleur_hex;
                """,
                (agent["id_agent"], payload.id_type_position, payload.couleur_hex.upper()),
            )
            return {
                "updated": True,
                "couleur_hex": payload.couleur_hex.upper(),
                "couleur_personnalisee": True,
            }

    @router.delete("/api/agent/settings/colors/{id_type_position}")
    def reset_position_color(
        id_type_position: int,
        agent: dict = Depends(get_current_agent),
        db_manager: DatabaseConnectionManager = Depends(get_db_manager),
    ):
        with db_manager.connect() as conn:
            cur = conn.cursor()
            row = cur.execute(
                """
                SELECT couleur_hex
                FROM types_positions
                WHERE id_type_position = ? AND actif = 1;
                """,
                (id_type_position,),
            ).fetchone()
            if not row:
                raise HTTPException(status_code=404, detail="Type de position introuvable.")
    
            cur.execute(
                """
                DELETE FROM preferences_couleurs_agent
                WHERE id_agent = ? AND id_type_position = ?;
                """,
                (agent["id_agent"], id_type_position),
            )
            return {
                "updated": True,
                "couleur_hex": row["couleur_hex"],
                "couleur_personnalisee": False,
            }

    return router
