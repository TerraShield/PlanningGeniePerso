"""Read-only Secretariat dashboard HTTP endpoint."""

from typing import Callable, Optional

from fastapi import APIRouter, Depends, HTTPException, Query

from db.connection import DatabaseConnectionManager
from services.secretariat_dashboard import build_secretariat_dashboard


def build_secretariat_dashboard_router(
    *, get_db_manager: Callable, get_current_agent: Callable
) -> APIRouter:
    router = APIRouter()

    @router.get("/api/secretariat/overview")
    def get_secretariat_overview(
        month: Optional[str] = Query(default=None, max_length=7),
        service_id: Optional[int] = Query(default=None, ge=1),
        search: Optional[str] = Query(default=None, max_length=100),
        agent: dict = Depends(get_current_agent),
        db_manager: DatabaseConnectionManager = Depends(get_db_manager),
    ):
        role = str(agent.get("code_role") or "").strip().upper()
        if (
            role not in {"SECRETARIAT", "ADMIN"}
            and not bool(agent.get("vue_globale"))
            and not bool(agent.get("acces_admin"))
        ):
            raise HTTPException(
                status_code=403,
                detail="Accès réservé au secrétariat, à la vision globale ou à l'administration.",
            )
        try:
            with db_manager.connect() as conn:
                return build_secretariat_dashboard(
                    conn,
                    agent=agent,
                    month=month,
                    service_id=service_id,
                    search=search,
                )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    return router
