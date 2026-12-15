"""Manager API routes with server-enforced team and permission boundaries.

This module receives application dependencies from create_app(); it does not
create global database or identity-provider instances.
"""

import json
import sqlite3
from datetime import date
from typing import Callable, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from db.connection import DatabaseConnectionManager
from services.manager_access import (
    ManagerAccessError,
    require_agent_in_manager_scope,
    require_manager_permission,
    require_position_in_manager_scope,
    resolve_manager_access,
    validate_manager_agent_ids,
)
from routers.manager_dashboard import build_manager_dashboard_router
from routers.manager_decisions import (
    ManagerDecisionRequest,
    build_manager_decisions_router,
)
from routers.manager_positions import (
    ManagerPositionUpdateRequest,
    build_manager_positions_router,
)
from routers.manager_bulk_planning import (
    ManagerBulkPlanningRequest,
    build_manager_bulk_planning_router,
)




def _raise_http_access_error(exc: ManagerAccessError) -> None:
    raise HTTPException(status_code=exc.status_code, detail=exc.detail)


def _write_audit(
    cur: sqlite3.Cursor,
    *,
    actor_id: int,
    action: str,
    table: str,
    target_id: Optional[int],
    old_values: Optional[dict],
    new_values: Optional[dict],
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
            actor_id,
            action,
            table,
            target_id,
            json.dumps(old_values, ensure_ascii=False) if old_values is not None else None,
            json.dumps(new_values, ensure_ascii=False) if new_values is not None else None,
            details,
        ),
    )



def build_manager_router(
    *,
    get_db_manager: Callable,
    get_current_agent: Callable,
) -> APIRouter:
    router = APIRouter()
    router.include_router(
        build_manager_dashboard_router(
            get_db_manager=get_db_manager,
            get_current_agent=get_current_agent,
        )
    )
    router.include_router(
        build_manager_decisions_router(
            get_db_manager=get_db_manager,
            get_current_agent=get_current_agent,
        )
    )
    router.include_router(
        build_manager_positions_router(
            get_db_manager=get_db_manager,
            get_current_agent=get_current_agent,
        )
    )
    router.include_router(
        build_manager_bulk_planning_router(
            get_db_manager=get_db_manager,
            get_current_agent=get_current_agent,
        )
    )


    return router
