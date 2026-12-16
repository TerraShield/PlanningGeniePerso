"""Admin and Manager endpoints for the SPA exchange files."""

import sqlite3
from typing import Callable

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel

from db.connection import DatabaseConnectionManager
from routers.admin_common import _require_admin
from services.manager_access import (
    ManagerAccessError,
    require_manager_permission,
    resolve_manager_access,
)
from services.spa_exchange import (
    collect_spa_export,
    get_grade_map,
    parse_spa_upload,
    save_grade_map,
    stage_spa_import,
    apply_spa_import,
)


class SpaGradeMapUpdate(BaseModel):
    grade_map: dict[str, str]


def _scope_label(conn: sqlite3.Connection, ids: list[int]) -> str:
    if not ids:
        return "SANS-AGENT"
    marks = ",".join("?" for _ in ids)
    codes = [str(row[0]).strip() for row in conn.execute(
        f"""SELECT DISTINCT s.code_section FROM agents a
            LEFT JOIN services s ON s.id_service=a.id_service
            WHERE a.id_agent IN ({marks}) AND COALESCE(a.actif,1)=1
              AND COALESCE(s.code_section,'')<>'' ORDER BY s.code_section""", ids
    ).fetchall()]
    if not codes:
        return "SANS-SECTION"
    return codes[0] if len(codes) == 1 else "MULTI"


def _export_response(conn, ids: list[int], fmt: str) -> Response:
    try:
        content, media_type, filename = collect_spa_export(conn, ids, _scope_label(conn, ids), fmt)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    return Response(content, media_type=media_type,
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})


def build_admin_spa_router(*, get_db_manager: Callable, get_current_agent: Callable) -> APIRouter:
    router = APIRouter()

    @router.get("/api/admin/spa/export")
    def export_admin_spa(format: str = "xlsx", agent: dict = Depends(get_current_agent),
                         db: DatabaseConnectionManager = Depends(get_db_manager)):
        if format not in {"xlsx", "csv"}:
            raise HTTPException(status_code=400, detail="Format accepté : xlsx ou csv.")
        with db.connect() as conn:
            _require_admin(conn, agent)
            ids = [int(row[0]) for row in conn.execute(
                "SELECT id_agent FROM agents WHERE COALESCE(actif,1)=1 ORDER BY id_agent"
            ).fetchall()]
            return _export_response(conn, ids, format)

    @router.get("/api/admin/spa/grade-map")
    def read_spa_grade_map(agent: dict = Depends(get_current_agent),
                           db: DatabaseConnectionManager = Depends(get_db_manager)):
        with db.connect() as conn:
            _require_admin(conn, agent)
            return {"grade_map": get_grade_map(conn)}

    @router.put("/api/admin/spa/grade-map")
    def update_spa_grade_map(payload: SpaGradeMapUpdate,
                             agent: dict = Depends(get_current_agent),
                             db: DatabaseConnectionManager = Depends(get_db_manager)):
        with db.connect(immediate=True) as conn:
            actor_id = _require_admin(conn, agent)
            try:
                return {"grade_map": save_grade_map(conn, payload.grade_map, actor_id)}
            except ValueError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc

    @router.post("/api/admin/spa/import")
    async def import_admin_spa(files: list[UploadFile] = File(..., alias="file"),
                               agent: dict = Depends(get_current_agent),
                               db: DatabaseConnectionManager = Depends(get_db_manager)):
        max_files = 20
        max_file_size = 10 * 1024 * 1024
        max_total_size = 50 * 1024 * 1024
        if not files:
            raise HTTPException(status_code=400, detail="Veuillez sélectionner au moins un fichier SPA.")
        if len(files) > max_files:
            raise HTTPException(status_code=413, detail=f"Vous pouvez importer au maximum {max_files} fichiers à la fois.")

        rows = []
        filenames = []
        total_size = 0
        for file in files:
            filename = file.filename or ""
            if not filename.lower().endswith((".csv", ".xlsx")):
                raise HTTPException(status_code=400, detail=f"{filename or 'Fichier sans nom'} : formats acceptés .csv ou .xlsx.")
            raw = await file.read(max_file_size + 1)
            if len(raw) > max_file_size:
                raise HTTPException(status_code=413, detail=f"{filename} dépasse la limite de 10 Mo.")
            total_size += len(raw)
            if total_size > max_total_size:
                raise HTTPException(status_code=413, detail="La taille cumulée des fichiers dépasse 50 Mo.")
            if not raw:
                raise HTTPException(status_code=400, detail=f"{filename} est vide.")
            try:
                parsed = parse_spa_upload(raw, filename)
            except ValueError as exc:
                raise HTTPException(status_code=422, detail=f"{filename} : {exc}") from exc
            if not parsed:
                raise HTTPException(status_code=422, detail=f"{filename} : aucune ligne agent exploitable dans ce fichier SPA.")
            for row in parsed:
                row["row"] = f"{filename}, ligne {row['row']}"
            rows.extend(parsed)
            filenames.append(filename)

        try:
            with db.connect(immediate=True) as conn:
                actor_id = _require_admin(conn, agent)
                staged = stage_spa_import(conn, rows)
                result = apply_spa_import(conn, staged, actor_id, ", ".join(filenames))
                result["files_processed"] = len(filenames)
                return result
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=f"Import SPA annulé : {exc}") from exc
        except sqlite3.IntegrityError as exc:
            raise HTTPException(status_code=409, detail=f"Import SPA annulé : conflit de données. {exc}") from exc

    return router


def build_manager_spa_router(*, get_db_manager: Callable, get_current_agent: Callable) -> APIRouter:
    router = APIRouter()

    @router.get("/api/manager/spa/export")
    def export_manager_spa(format: str = "xlsx", agent: dict = Depends(get_current_agent),
                           db: DatabaseConnectionManager = Depends(get_db_manager)):
        if format not in {"xlsx", "csv"}:
            raise HTTPException(status_code=400, detail="Format accepté : xlsx ou csv.")
        with db.connect() as conn:
            try:
                access = resolve_manager_access(conn, int(agent["id_agent"]))
                require_manager_permission(access, "can_edit_planning")
            except ManagerAccessError as exc:
                raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
            ids = [int(row[0]) for row in conn.execute(
                "SELECT id_agent FROM agents WHERE id_responsable_n1=? AND COALESCE(actif,1)=1 ORDER BY id_agent",
                (access["id_titulaire"],),
            ).fetchall()]
            return _export_response(conn, ids, format)

    return router
