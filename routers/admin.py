"""Administration API adapted to the application's session and database architecture."""
import json
import sqlite3
from datetime import date
from typing import Callable, Optional

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel, Field

from routers.admin_common import ForcePosition, RoleUpdate, _require_admin
from routers.admin_places import build_admin_places_router

from db.connection import DatabaseConnectionManager
from services.admin_csv import apply_agent_import, parse_agent_csv, stage_agent_import
from services.admin_dashboard import build_admin_dashboard


class RoleUpdate(BaseModel):
    code_role: str = Field(min_length=1, max_length=80)


class ForcePosition(BaseModel):
    id_agent: int = Field(gt=0)
    id_type_position: int = Field(gt=0)
    date_debut: date
    date_fin: date
    motif: Optional[str] = Field(default=None, max_length=500)


def build_admin_router(*, get_db_manager: Callable, get_current_agent: Callable) -> APIRouter:
    router = APIRouter()
    router.include_router(build_admin_places_router(
        get_db_manager=get_db_manager, get_current_agent=get_current_agent
    ))

    @router.get("/api/admin/dashboard")
    def admin_dashboard(agent: dict = Depends(get_current_agent),
                        db: DatabaseConnectionManager = Depends(get_db_manager)):
        with db.connect() as conn:
            _require_admin(conn, agent)
            conn.row_factory = sqlite3.Row
            return build_admin_dashboard(conn)

    @router.patch("/api/admin/agents/{id_agent}/role")
    def update_agent_role(id_agent: int, payload: RoleUpdate,
                          agent: dict = Depends(get_current_agent),
                          db: DatabaseConnectionManager = Depends(get_db_manager)):
        with db.connect(immediate=True) as conn:
            actor = _require_admin(conn, agent)
            conn.row_factory = sqlite3.Row
            target = conn.execute(
                "SELECT id_agent, id_role, login_windows FROM agents WHERE id_agent=? AND COALESCE(actif,1)=1",
                (id_agent,)).fetchone()
            role = conn.execute("SELECT id_role, code_role FROM roles WHERE UPPER(code_role)=UPPER(?)", (payload.code_role.strip(),)).fetchone()
            if target is None or role is None:
                raise HTTPException(status_code=404, detail="Agent actif ou rôle introuvable.")
            old = dict(target)
            conn.execute("UPDATE agents SET id_role=? WHERE id_agent=?", (role["id_role"], id_agent))
            _audit(conn, actor, "MODIFICATION_ROLE_AGENT", "agents", id_agent, old,
                   {"id_agent": id_agent, "id_role": role["id_role"], "code_role": role["code_role"]},
                   "Modification du rôle d'un agent.")
            return {"updated": True, "id_agent": id_agent, "code_role": role["code_role"]}

    @router.post("/api/admin/positions/force", status_code=201)
    def force_position(payload: ForcePosition, agent: dict = Depends(get_current_agent),
                       db: DatabaseConnectionManager = Depends(get_db_manager)):
        if payload.date_fin < payload.date_debut:
            raise HTTPException(status_code=400, detail="La date de fin précède la date de début.")
        with db.connect(immediate=True) as conn:
            actor = _require_admin(conn, agent)
            conn.row_factory = sqlite3.Row
            target = conn.execute("SELECT id_agent FROM agents WHERE id_agent=? AND COALESCE(actif,1)=1", (payload.id_agent,)).fetchone()
            typ = conn.execute("SELECT id_type_position, code_type FROM types_positions WHERE id_type_position=? AND COALESCE(actif,1)=1", (payload.id_type_position,)).fetchone()
            if target is None or typ is None:
                raise HTTPException(status_code=404, detail="Agent ou type de position introuvable/inactif.")
            cur = conn.execute(
                """INSERT INTO positions_administratives
                   (id_agent,id_type_position,date_debut,date_fin,motif,statut_global,saisi_par)
                   VALUES (?,?,?,?,?,'VALIDE',?)""",
                (payload.id_agent,payload.id_type_position,payload.date_debut.isoformat(),
                 payload.date_fin.isoformat(),payload.motif or "Saisie / forçage Administrateur",actor))
            position_id = int(cur.lastrowid)
            _audit(conn, actor, "FORCAGE_POSITION_ADMIN", "positions_administratives", position_id,
                   None, {"id_agent":payload.id_agent,"id_type_position":payload.id_type_position,
                          "date_debut":payload.date_debut.isoformat(),"date_fin":payload.date_fin.isoformat(),
                          "statut_global":"VALIDE"}, "Position créée directement par l'administration.")
            return {"created": True, "id_position": position_id}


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
