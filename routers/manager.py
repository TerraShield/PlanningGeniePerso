"""Manager API router composition.

Public request models are re-exported here for backwards compatibility.
"""

from typing import Callable

from fastapi import APIRouter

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
from routers.spa_exchange import build_manager_spa_router
from routers.rationnaire_exchange import build_manager_rationnaire_router


def build_manager_router(
    *,
    get_db_manager: Callable,
    get_current_agent: Callable,
) -> APIRouter:
    """Compose the Manager API from focused domain routers."""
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
    router.include_router(
        build_manager_spa_router(
            get_db_manager=get_db_manager,
            get_current_agent=get_current_agent,
        )
    )
    router.include_router(
        build_manager_rationnaire_router(
            get_db_manager=get_db_manager,
            get_current_agent=get_current_agent,
        )
    )

    return router
