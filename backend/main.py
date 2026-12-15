import os
import sqlite3
from contextlib import asynccontextmanager
from typing import Callable, Optional
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from auth.development_identity_provider import (
    DEVELOPMENT_TEST_USERS,
    DevelopmentIdentityProvider,
)
from auth.identity_provider import IdentityProvider
from auth.session_service import SessionService
from auth.windows_session import WindowsSessionResolver
from db.connection import DatabaseConnectionManager
from repositories.agent_repository import AgentRepository
from .core import (
    HTML_DIR,
    SESSION_COOKIE_NAME,
    build_session_service,
    clear_auth_cookies,
    db_manager as default_db_manager,
    enrichir_agent_avec_grade,
    ensure_lieux_schema,
    generate_csrf_token,
    is_loopback_hostname,
    normalize_origin,
    session_resolver as default_session_resolver,
    set_auth_cookies,
    validate_mutation_security,
)
from .routes_admin import router as admin_router
from .routes_agent import router as agent_router
from .routes_manager import router as manager_router
from .routes_secretariat import router as secretariat_router


def _is_dev_env() -> bool:
    return os.environ.get("APP_ENV", "").strip().lower() == "development"


def _is_env_flag_true(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() == "true"


def create_app(
    *,
    db_manager_override: Optional[DatabaseConnectionManager] = None,
    identity_provider: Optional[IdentityProvider] = None,
    session_service_factory: Optional[Callable[[sqlite3.Connection], SessionService]] = None,
    session_resolver_override: Optional[WindowsSessionResolver] = None,
    public_origin_override: Optional[str] = None,
) -> FastAPI:
    """Create the modular application while preserving explicit dev mode options."""
    dev_env = _is_dev_env()
    local_http_enabled = dev_env and _is_env_flag_true("APP_ALLOW_LOCAL_HTTP")

    configured_origin = (
        public_origin_override
        if public_origin_override is not None
        else os.environ.get("APP_PUBLIC_ORIGIN")
    )
    normalized_origin = normalize_origin(
        configured_origin, allow_local_http=local_http_enabled
    )
    if configured_origin and normalized_origin is None:
        raise ValueError(
            "APP_PUBLIC_ORIGIN doit être une origine HTTPS sans chemin. "
            "HTTP est autorisé uniquement en développement avec "
            "APP_ENV=development, APP_ALLOW_LOCAL_HTTP=true et une adresse locale."
        )

    dev_test_login_enabled = (
        dev_env
        and _is_env_flag_true("APP_ENABLE_TEST_LOGIN")
        and is_loopback_hostname(urlsplit(configured_origin or "").hostname)
    )

    resolved_identity_provider = identity_provider
    if resolved_identity_provider is None and dev_test_login_enabled:
        resolved_identity_provider = DevelopmentIdentityProvider()

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        with application.state.db_manager.connect() as conn:
            conn.row_factory = sqlite3.Row
            ensure_lieux_schema(conn)
        yield

    application = FastAPI(
        title="Gestion des Positions Administratives - API",
        lifespan=lifespan,
    )

    application.state.db_manager = db_manager_override or default_db_manager
    application.state.dev_mode = dev_env
    application.state.allow_local_http = local_http_enabled
    application.state.dev_test_login_enabled = dev_test_login_enabled
    application.state.public_origin = normalized_origin
    application.state.identity_provider = resolved_identity_provider
    application.state.session_service_factory = (
        session_service_factory or build_session_service
    )
    application.state.session_resolver = (
        session_resolver_override or default_session_resolver
    )
    application.state.secure_cookies = not (
        local_http_enabled
        and urlsplit(configured_origin or "").scheme.lower() == "http"
    )

    # CORS explicite : uniquement l'origine publique configurée (jamais "*" avec credentials)
    allowed_origins = [normalized_origin] if normalized_origin else []
    if allowed_origins:
        application.add_middleware(
            CORSMiddleware,
            allow_origins=allowed_origins,
            allow_credentials=True,
            allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
            allow_headers=["Content-Type", "X-CSRF-Token"],
        )

    @application.middleware("http")
    async def enforce_origin_and_csrf(request: Request, call_next):
        rejection = validate_mutation_security(
            request,
            public_origin=request.app.state.public_origin,
            allow_local_http=request.app.state.allow_local_http,
            require_csrf_when_session=True,
        )
        if rejection is not None:
            return rejection
        return await call_next(request)

    @application.get("/api/auth/dev-users")
    def get_development_test_users(request: Request):
        if (
            not request.app.state.dev_test_login_enabled
            or not request.client
            or not is_loopback_hostname(request.client.host)
        ):
            raise HTTPException(status_code=404, detail="Mode de test local désactivé.")

        users = []
        with request.app.state.db_manager.connect() as conn:
            repository = AgentRepository(conn)
            for preset in DEVELOPMENT_TEST_USERS:
                agent = repository.find_active_by_login(preset["login_windows"])
                if agent:
                    enrichir_agent_avec_grade(conn, agent)
                    users.append(
                        {
                            "login_windows": agent["login_windows"],
                            "prenom": agent["prenom"],
                            "nom": agent["nom"],
                            "role": agent["libelle_role"],
                            "id_grade": agent.get("id_grade"),
                            "code_grade": agent.get("code_grade"),
                            "grade": agent.get("libelle_grade"),
                        }
                    )
        return {"enabled": True, "users": users}

    @application.post("/api/auth/login")
    def login(request: Request):
        provider: Optional[IdentityProvider] = request.app.state.identity_provider
        login_windows: Optional[str] = None

        if provider is not None:
            login_windows = provider.get_authenticated_login(request)
        elif request.app.state.dev_mode:
            resolved = request.app.state.session_resolver.resolve(
                override_login=request.query_params.get("as_login")
            )
            login_windows = resolved.get("login_windows")
        else:
            raise HTTPException(
                status_code=503,
                detail="Fournisseur d'identité non configuré.",
            )

        if not login_windows or not login_windows.strip():
            raise HTTPException(status_code=401, detail="Authentification absente.")

        with request.app.state.db_manager.connect(immediate=True) as conn:
            agent = AgentRepository(conn).find_active_by_login(login_windows.strip())
            if not agent:
                raise HTTPException(
                    status_code=403,
                    detail="Compte inconnu ou inactif.",
                )
            enrichir_agent_avec_grade(conn, agent)
            session_data = request.app.state.session_service_factory(conn).create_session(
                agent["id_agent"]
            )

        csrf_token = generate_csrf_token()
        response = JSONResponse(
            {
                "authenticated": True,
                "user": {
                    "id_agent": agent["id_agent"],
                    "login_windows": agent["login_windows"],
                    "nom": agent["nom"],
                    "prenom": agent["prenom"],
                    "id_grade": agent.get("id_grade"),
                    "code_grade": agent.get("code_grade"),
                    "libelle_grade": agent.get("libelle_grade"),
                },
            }
        )
        set_auth_cookies(
            response,
            session_data["token"],
            csrf_token,
            secure=request.app.state.secure_cookies,
        )
        return response

    @application.post("/api/auth/logout")
    def logout(request: Request):
        session_token = request.cookies.get(SESSION_COOKIE_NAME)
        if session_token:
            with request.app.state.db_manager.connect(immediate=True) as conn:
                request.app.state.session_service_factory(conn).revoke_session(
                    session_token
                )

        response = JSONResponse({"authenticated": False})
        clear_auth_cookies(response, secure=request.app.state.secure_cookies)
        return response

    application.include_router(agent_router)
    application.include_router(manager_router)
    application.include_router(secretariat_router)
    application.include_router(admin_router)

    application.mount("/html", StaticFiles(directory=HTML_DIR), name="html")

    return application


app = create_app()