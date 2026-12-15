"""Admin routes for agent account administration."""

import sqlite3
from typing import Callable

from fastapi import APIRouter, Depends, HTTPException, Response

from db.connection import DatabaseConnectionManager
from routers.admin_common import RoleUpdate, _audit, _require_admin
from services.admin_csv import build_agent_csv


def build_admin_agents_router(*, get_db_manager: Callable, get_current_agent: Callable) -> APIRouter:
    router = APIRouter()

    @router.get("/api/admin/agents/export-csv")
    def export_agents_csv(agent: dict = Depends(get_current_agent),
                          db: DatabaseConnectionManager = Depends(get_db_manager)):
        with db.connect() as conn:
            _require_admin(conn, agent)
            return Response(
                content=build_agent_csv(conn),
                media_type="text/csv; charset=utf-8",
                headers={"Content-Disposition": 'attachment; filename="agents-planninggenie.csv"'},
            )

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

    return router
