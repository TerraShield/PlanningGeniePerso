"""Administration API adapted to the application's session and database architecture."""
import sqlite3
from typing import Callable

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile

from routers.admin_common import (ForcePosition, PlaceCreate, PlaceUpdate, RoleUpdate, _require_admin)
from routers.admin_places import build_admin_places_router
from routers.admin_agents import build_admin_agents_router
from routers.admin_positions import build_admin_positions_router
from routers.spa_exchange import build_admin_spa_router
from routers.rationnaire_exchange import build_admin_rationnaire_router
from routers.admin_notifications import build_admin_notifications_router

from db.connection import DatabaseConnectionManager
from services.admin_csv import apply_agent_import, parse_agent_csv, stage_agent_import
from services.admin_dashboard import build_admin_dashboard


def build_admin_router(*, get_db_manager: Callable, get_current_agent: Callable) -> APIRouter:
    router = APIRouter()
    router.include_router(build_admin_places_router(
        get_db_manager=get_db_manager, get_current_agent=get_current_agent
    ))
    router.include_router(build_admin_agents_router(
        get_db_manager=get_db_manager, get_current_agent=get_current_agent
    ))
    router.include_router(build_admin_positions_router(
        get_db_manager=get_db_manager, get_current_agent=get_current_agent
    ))
    router.include_router(build_admin_spa_router(
        get_db_manager=get_db_manager, get_current_agent=get_current_agent
    ))
    router.include_router(build_admin_rationnaire_router(
        get_db_manager=get_db_manager, get_current_agent=get_current_agent
    ))
    router.include_router(build_admin_notifications_router(
        get_db_manager=get_db_manager, get_current_agent=get_current_agent
    ))

    @router.get("/api/admin/dashboard")
    def admin_dashboard(agent: dict = Depends(get_current_agent),
                        db: DatabaseConnectionManager = Depends(get_db_manager)):
        with db.connect() as conn:
            _require_admin(conn, agent)
            conn.row_factory = sqlite3.Row
            return build_admin_dashboard(conn)

    @router.post("/api/admin/agents/import-csv")
    async def import_agents_csv(file: UploadFile = File(...),
                                agent: dict = Depends(get_current_agent),
                                db: DatabaseConnectionManager = Depends(get_db_manager)):
        if not file.filename or not file.filename.lower().endswith(".csv"):
            raise HTTPException(status_code=400, detail="Veuillez sélectionner un fichier .csv.")
        raw = await file.read(5 * 1024 * 1024 + 1)
        if len(raw) > 5 * 1024 * 1024:
            raise HTTPException(status_code=413, detail="Le fichier CSV dépasse la limite de 5 Mo.")
        if not raw:
            raise HTTPException(status_code=400, detail="Le fichier CSV est vide.")
        try:
            rows = parse_agent_csv(raw)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))

        with db.connect(immediate=True) as conn:
            actor = _require_admin(conn, agent)
            conn.row_factory = sqlite3.Row
            staged, errors = stage_agent_import(rows, conn)
            if errors:
                raise HTTPException(status_code=422, detail={"message": "Import annulé : corrigez les lignes signalées.", "errors": errors[:100]})
            if not staged:
                raise HTTPException(status_code=400, detail="Aucune ligne exploitable dans le fichier CSV.")

            try:
                created, updated = apply_agent_import(conn, staged, actor, file.filename)
            except sqlite3.IntegrityError as exc:
                raise HTTPException(status_code=409, detail=f"Import annulé : conflit de données (login ou matricule unique). {exc}")
            return {"status": "ok", "created": created, "updated": updated,
                    "created_sections": [], "created_roles": [], "errors": []}

    return router
