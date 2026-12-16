"""Admin and Manager endpoints for rationnaire CSV/XLSX exchange."""

import re
import sqlite3
from typing import Callable

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import Response

from db.connection import DatabaseConnectionManager
from routers.admin_common import _require_admin
from services.manager_access import (
    ManagerAccessError,
    require_manager_permission,
    resolve_manager_access,
)
from services.rationnaire_exchange import (
    apply_rationnaire_import,
    collect_rationnaire_export,
    parse_rationnaire_upload,
    stage_rationnaire_import,
)


def _scope_label(conn: sqlite3.Connection, agent_ids: list[int]) -> str:
    if not agent_ids:
        return "SANS-AGENT"
    marks = ",".join("?" for _ in agent_ids)
    rows = conn.execute(
        f"""SELECT DISTINCT COALESCE(NULLIF(TRIM(s.code_section),''),s.nom_service) AS label
            FROM agents a LEFT JOIN services s ON s.id_service=a.id_service
            WHERE a.id_agent IN ({marks}) AND COALESCE(a.actif,1)=1
              AND COALESCE(NULLIF(TRIM(s.code_section),''),s.nom_service,'')<>''
            ORDER BY label""",
        agent_ids,
    ).fetchall()
    labels = [str(row[0]).strip() for row in rows]
    return labels[0] if len(labels) == 1 else ("MULTI" if labels else "SANS-SECTION")


def _export_response(conn: sqlite3.Connection, agent_ids: list[int], fmt: str) -> Response:
    scope = _scope_label(conn, agent_ids)
    try:
        content, media_type, filename = collect_rationnaire_export(conn, agent_ids, scope, fmt)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    safe_filename = re.sub(r"[^a-zA-Z0-9_.-]+", "-", filename).strip(".-")
    return Response(
        content,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{safe_filename}"'},
    )


def build_admin_rationnaire_router(
    *, get_db_manager: Callable, get_current_agent: Callable
) -> APIRouter:
    router = APIRouter()

    @router.get("/api/admin/rationnaire/export")
    def export_admin_rationnaire(
        format: str = "xlsx",
        agent: dict = Depends(get_current_agent),
        db: DatabaseConnectionManager = Depends(get_db_manager),
    ):
        if format not in {"csv", "xlsx"}:
            raise HTTPException(status_code=400, detail="Format accepté : csv ou xlsx.")
        with db.connect() as conn:
            _require_admin(conn, agent)
            ids = [
                int(row[0])
                for row in conn.execute(
                    "SELECT id_agent FROM agents WHERE COALESCE(actif,1)=1 ORDER BY id_agent"
                ).fetchall()
            ]
            return _export_response(conn, ids, format)

    @router.post("/api/admin/rationnaire/import")
    async def import_admin_rationnaire(
        files: list[UploadFile] = File(..., alias="file"),
        agent: dict = Depends(get_current_agent),
        db: DatabaseConnectionManager = Depends(get_db_manager),
    ):
        max_files = 20
        max_file_size = 10 * 1024 * 1024
        max_total_size = 50 * 1024 * 1024
        if not files:
            raise HTTPException(status_code=400, detail="Veuillez sélectionner au moins un fichier rationnaire.")
        if len(files) > max_files:
            raise HTTPException(status_code=413, detail=f"Vous pouvez importer au maximum {max_files} fichiers à la fois.")

        rows = []
        filenames = []
        total_size = 0
        try:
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
                parsed = parse_rationnaire_upload(raw, filename)
                for row in parsed:
                    row["row"] = f"{filename}, ligne {row['row']}"
                rows.extend(parsed)
                filenames.append(filename)

            with db.connect(immediate=True) as conn:
                actor_id = _require_admin(conn, agent)
                staged = stage_rationnaire_import(conn, rows)
                result = apply_rationnaire_import(conn, staged, actor_id, ", ".join(filenames))
                result["files_processed"] = len(filenames)
                return result
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=f"Import rationnaire annulé : {exc}") from exc
        except sqlite3.IntegrityError as exc:
            raise HTTPException(status_code=409, detail=f"Import rationnaire annulé : conflit de données. {exc}") from exc

    return router


def build_manager_rationnaire_router(
    *, get_db_manager: Callable, get_current_agent: Callable
) -> APIRouter:
    router = APIRouter()

    @router.get("/api/manager/rationnaire/export")
    def export_manager_rationnaire(
        format: str = "xlsx",
        agent: dict = Depends(get_current_agent),
        db: DatabaseConnectionManager = Depends(get_db_manager),
    ):
        if format not in {"csv", "xlsx"}:
            raise HTTPException(status_code=400, detail="Format accepté : csv ou xlsx.")
        with db.connect() as conn:
            try:
                access = resolve_manager_access(conn, int(agent["id_agent"]))
                require_manager_permission(access, "can_edit_planning")
            except ManagerAccessError as exc:
                raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
            ids = [
                int(row[0])
                for row in conn.execute(
                    """SELECT id_agent FROM agents WHERE id_responsable_n1=?
                       AND COALESCE(actif,1)=1 ORDER BY id_agent""",
                    (access["id_titulaire"],),
                ).fetchall()
            ]
            return _export_response(conn, ids, format)

    return router
