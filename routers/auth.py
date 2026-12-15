"""Authentication HTTP routes.

Dependencies are supplied by the application composition root. This module
contains no global database, identity-provider, or session-service instances.
"""

import secrets
import sqlite3
from typing import Callable, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse

from auth.development_identity_provider import DEVELOPMENT_TEST_USERS
from auth.http_security import (
    SESSION_COOKIE_NAME,
    _clear_auth_cookies,
    _is_loopback_hostname,
    _profile_payload,
    _set_auth_cookies,
)
from auth.identity_provider import IdentityProvider
from auth.session_service import SessionService
from db.connection import DatabaseConnectionManager
from repositories.agent_repository import AgentRepository


def build_auth_router(
    *,
    get_db_manager: Callable,
    get_current_agent: Callable,
    get_identity_provider: Callable,
    get_session_service_factory: Callable,
) -> APIRouter:
    """Build authentication routes using the application's injected dependencies."""
    router = APIRouter()

    @router.get("/api/auth/dev-users")
    def get_development_test_users(
        request: Request,
        db_manager: DatabaseConnectionManager = Depends(get_db_manager),
    ):
        if (
            not request.app.state.dev_test_login_enabled
            or not request.client
            or not _is_loopback_hostname(request.client.host)
        ):
            raise HTTPException(status_code=404, detail="Mode de test local désactivé.")
    
        users = []
        with db_manager.connect() as conn:
            repository = AgentRepository(conn)
            for preset in DEVELOPMENT_TEST_USERS:
                agent = repository.find_active_by_login(preset["login_windows"])
                if agent:
                    users.append({
                        "login_windows": agent["login_windows"],
                        "prenom": agent["prenom"],
                        "nom": agent["nom"],
                        "role": agent["libelle_role"],
                    })
        return {"enabled": True, "users": users}
    
    @router.post("/api/auth/login")
    def login(
        request: Request,
        db_manager: DatabaseConnectionManager = Depends(get_db_manager),
        identity_provider: Optional[IdentityProvider] = Depends(get_identity_provider),
        session_service_factory: Callable[[sqlite3.Connection], SessionService] = Depends(get_session_service_factory),
    ):
        if identity_provider is None:
            raise HTTPException(status_code=503, detail="Fournisseur d'identité Windows non configuré.")
    
        login_windows = identity_provider.get_authenticated_login(request)
        if not login_windows or not login_windows.strip():
            raise HTTPException(status_code=401, detail="Authentification Windows absente.")
    
        with db_manager.connect(immediate=True) as conn:
            agent = AgentRepository(conn).find_active_by_login(login_windows.strip())
            if not agent:
                raise HTTPException(status_code=403, detail="Compte Windows inconnu ou inactif.")
            session_data = session_service_factory(conn).create_session(agent["id_agent"])
    
        csrf_token = secrets.token_urlsafe(32)
        response = JSONResponse({"authenticated": True})
        _set_auth_cookies(
            response,
            session_data["token"],
            csrf_token,
            secure=request.app.state.secure_cookies,
        )
        return response
    
    
    @router.get("/api/auth/session")
    def get_session_and_profile(agent: dict = Depends(get_current_agent)):
        return _profile_payload(agent)
    
    
    @router.post("/api/auth/logout")
    def logout(
        request: Request,
        db_manager: DatabaseConnectionManager = Depends(get_db_manager),
        session_service_factory: Callable[[sqlite3.Connection], SessionService] = Depends(get_session_service_factory),
    ):
        session_token = request.cookies.get(SESSION_COOKIE_NAME)
        if session_token:
            with db_manager.connect(immediate=True) as conn:
                session_service_factory(conn).revoke_session(session_token)
    
        response = JSONResponse({"authenticated": False})
        _clear_auth_cookies(response, secure=request.app.state.secure_cookies)
        return response

    return router
