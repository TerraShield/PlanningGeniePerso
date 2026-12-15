"""Application-scoped authentication and database dependencies."""

import sqlite3
from typing import Callable, Optional

from fastapi import Depends, HTTPException, Request

from auth.http_security import SESSION_COOKIE_NAME
from auth.identity_provider import IdentityProvider
from auth.session_service import SessionService
from db.connection import DatabaseConnectionManager
from repositories.agent_repository import AgentRepository
from repositories.session_repository import SessionRepository


def build_session_service(conn: sqlite3.Connection) -> SessionService:
    """Build a session service bound to the caller's SQLite connection."""
    return SessionService(SessionRepository(conn))


def get_db_manager(request: Request) -> DatabaseConnectionManager:
    return request.app.state.db_manager


def get_identity_provider(request: Request) -> Optional[IdentityProvider]:
    return request.app.state.identity_provider


def get_session_service_factory(request: Request) -> Callable[[sqlite3.Connection], SessionService]:
    return request.app.state.session_service_factory


router = APIRouter()

def get_current_agent(
    request: Request,
    db_manager: DatabaseConnectionManager = Depends(get_db_manager),
    session_service_factory: Callable[[sqlite3.Connection], SessionService] = Depends(get_session_service_factory),
) -> dict:
    session_token = request.cookies.get(SESSION_COOKIE_NAME)
    if not session_token:
        raise HTTPException(status_code=401, detail="Session applicative absente.")

    with db_manager.connect(immediate=True) as conn:
        session = session_service_factory(conn).validate_session(session_token)
        agent = (
            AgentRepository(conn).find_active_by_id(session["id_agent"])
            if session else None
        )

    # Raise after leaving the transaction so an expired session's revocation
    # is committed rather than rolled back with the HTTP error.
    if not session:
        raise HTTPException(status_code=401, detail="Session applicative invalide ou expirée.")
    if not agent:
        raise HTTPException(status_code=403, detail="Compte agent inconnu ou inactif.")
    return agent
