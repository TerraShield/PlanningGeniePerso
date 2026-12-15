import hashlib
import json
import hmac
import ipaddress
import os
import secrets
import sqlite3
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path
from typing import Callable, Optional
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from auth.identity_provider import IdentityProvider
from auth.development_identity_provider import DEVELOPMENT_TEST_USERS, DevelopmentIdentityProvider
from auth.session_service import SessionService
from auth.windows_session import WindowsSessionResolver
from db.connection import DatabaseConnectionManager
from repositories.session_repository import SessionRepository
from repositories.agent_repository import AgentRepository
from services.position_service import PositionService
from services.position_validation import _verifier_plafond_absence_exceptionnelle, MAX_HEURES_ABS_EXCEPTIONNELLE_PAR_JOUR
from routers.admin import build_admin_router
from routers.manager import build_manager_router
from routers.manager_delegations import build_manager_delegations_router

BASE_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = BASE_DIR.parent
HTML_DIR = BASE_DIR / "html"
DB_PATH = Path(
    os.environ.get(
        "APP_DB_PATH",
        BASE_DIR / "SQL" / "fichier.sqlite"
        if (BASE_DIR / "SQL" / "fichier.sqlite").exists()
        else PROJECT_ROOT / "SQL" / "fichier.sqlite",
    )
)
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

SESSION_COOKIE_NAME = "planning_genie_session"
CSRF_COOKIE_NAME = "planning_genie_csrf"
CSRF_HEADER_NAME = "X-CSRF-Token"
SESSION_COOKIE_MAX_AGE = 30 * 60


def _set_auth_cookies(response, session_token: str, csrf_token: str, *, secure: bool = True) -> None:
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=session_token,
        max_age=SESSION_COOKIE_MAX_AGE,
        httponly=True,
        secure=secure,
        samesite="lax",
        path="/",
    )
    response.set_cookie(
        key=CSRF_COOKIE_NAME,
        value=csrf_token,
        max_age=SESSION_COOKIE_MAX_AGE,
        httponly=False,
        secure=secure,
        samesite="lax",
        path="/",
    )


def _clear_auth_cookies(response, *, secure: bool = True) -> None:
    response.delete_cookie(
        key=SESSION_COOKIE_NAME, path="/", secure=secure,
        httponly=True, samesite="lax",
    )
    response.delete_cookie(
        key=CSRF_COOKIE_NAME, path="/", secure=secure,
        httponly=False, samesite="lax",
    )


def _is_loopback_hostname(hostname: Optional[str]) -> bool:
    if not hostname:
        return False
    if hostname.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(hostname).is_loopback
    except ValueError:
        return False


def _normalize_origin(
    origin: Optional[str], *, allow_local_http: bool = False
) -> Optional[str]:
    """Canonicalize HTTPS origins, or explicitly enabled loopback HTTP origins."""
    if not origin:
        return None
    parsed = urlsplit(origin)
    scheme = parsed.scheme.lower()
    valid_scheme = scheme == "https" or (
        scheme == "http"
        and allow_local_http
        and _is_loopback_hostname(parsed.hostname)
    )
    if (
        not valid_scheme
        or not parsed.netloc
        or parsed.username is not None
        or parsed.password is not None
        or parsed.path not in ("", "/")
        or parsed.query
        or parsed.fragment
    ):
        return None
    return f"{scheme}://{parsed.netloc.lower()}"


def _csrf_tokens_match(request: Request) -> bool:
    cookie_token = request.cookies.get(CSRF_COOKIE_NAME)
    header_token = request.headers.get(CSRF_HEADER_NAME)
    return bool(
        cookie_token
        and header_token
        and hmac.compare_digest(cookie_token, header_token)
    )


def _profile_payload(agent: dict) -> dict:
    role_code = agent["code_role"]
    default_route = "/dashboard/agent"
    if role_code == "ADMIN":
        default_route = "/admin"
    elif role_code == "SECRETARIAT":
        default_route = "/secretariat"
    elif role_code == "MANAGER":
        default_route = "/manager"

    n1_full_name = (
        f"{agent.get('n1_prenom') or ''} {agent.get('n1_nom') or ''}".strip()
        or None
    )
    return {
        "authenticated": True,
        "default_route": default_route,
        "user": {
            "id_agent": agent["id_agent"],
            "matricule": agent["matricule"],
            "login_windows": agent["login_windows"],
            "nom": agent["nom"],
            "prenom": agent["prenom"],
            "email": agent["email"],
            "service": {
                "id_service": agent["id_service"],
                "nom_service": agent["nom_service"],
                "code_section": agent["code_section"],
            },
            "id_responsable_n1": agent["id_responsable_n1"],
            "responsable_n1_nom": n1_full_name,
            "responsable_n1": {
                "id_agent": agent["id_responsable_n1"],
                "nom_complet": n1_full_name,
            },
            "role": {
                "id_role": agent["id_role"],
                "code_role": agent["code_role"],
                "libelle": agent["libelle_role"],
                "permissions": {
                    "peut_valider": bool(agent["peut_valider"]),
                    "vue_globale": bool(agent["vue_globale"]),
                    "acces_admin": bool(agent["acces_admin"]),
                },
            },
        },
    }


def ensure_agent_color_preferences_table(db_manager: DatabaseConnectionManager) -> None:
    """Create the personal color preference table for existing databases."""
    with db_manager.connect() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS preferences_couleurs_agent (
                id_agent INTEGER NOT NULL,
                id_type_position INTEGER NOT NULL,
                couleur_hex TEXT NOT NULL,
                PRIMARY KEY (id_agent, id_type_position),
                FOREIGN KEY (id_agent) REFERENCES agents(id_agent) ON DELETE CASCADE,
                FOREIGN KEY (id_type_position) REFERENCES types_positions(id_type_position) ON DELETE CASCADE
            );
            """
        )



class PositionCreateRequest(BaseModel):
    code_type: str = Field(default="ABS_EXCEPTIONNELLE", min_length=1)
    code_type: str = Field(..., min_length=1)
    date_debut: date
    date_fin: date
    demi_journee_debut: str = Field(default="MATIN")
    demi_journee_fin: str = Field(default="APRES_MIDI")
    duree_heures: float = Field(default=1.0, gt=0, le=MAX_HEURES_ABS_EXCEPTIONNELLE_PAR_JOUR)
    motif: Optional[str] = Field(default=None, max_length=500)


class PositionColorUpdateRequest(BaseModel):
    id_type_position: int
    couleur_hex: str = Field(pattern=r"^#[0-9A-Fa-f]{6}$")


class MealExclusionRequest(BaseModel):
    date_jour: date
    non_mangeant: bool = True
    motif: Optional[str] = Field(default=None, max_length=250)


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


@router.get("/")
def serve_home():
    path = HTML_DIR / "index.html"
    if not path.exists():
        raise HTTPException(status_code=404, detail="Fichier index.html introuvable.")
    return FileResponse(path)


@router.get("/dashboard/agent")
def serve_agent_dashboard():
    path = HTML_DIR / "agent" / "agent.html"
    if not path.exists():
        raise HTTPException(status_code=404, detail="Fichier agent.html introuvable.")
    return FileResponse(path)


@router.get("/admin")
@router.get("/dashboard/admin")
def serve_admin_dashboard():
    path = HTML_DIR / "admin" / "admin.html"
    if not path.exists():
        raise HTTPException(status_code=404, detail="Fichier admin.html introuvable.")
    return FileResponse(path)


@router.get("/manager")
def serve_manager_default_route():
    return serve_manager_dashboard()


@router.get("/dashboard/manager")
def serve_manager_dashboard():
    path = HTML_DIR / "manager" / "manager.html"
    if not path.exists():
        raise HTTPException(status_code=404, detail="Fichier manager.html introuvable.")
    return FileResponse(path)


@router.get("/dashboard/manager/suppleances")
def serve_manager_delegations():
    path = HTML_DIR / "manager" / "delegations.html"
    if not path.exists():
        raise HTTPException(status_code=404, detail="Fichier delegations.html introuvable.")
    return FileResponse(path)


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


@router.get("/api/agent/dashboard")
def get_agent_dashboard(
    month: Optional[str] = Query(default=None, description="Format YYYY-MM"),
    agent: dict = Depends(get_current_agent),
    db_manager: DatabaseConnectionManager = Depends(get_db_manager),
):
    today = date.today()
    if month:
        year, m = map(int, month.split("-"))
    else:
        year, m = today.year, today.month

    month_start = date(year, m, 1).isoformat()
    month_end = date(year + 1, 1, 1).isoformat() if m == 12 else date(year, m + 1, 1).isoformat()

    n1_full_name = (
        f"{agent.get('n1_prenom') or ''} {agent.get('n1_nom') or ''}".strip()
        or None
    )
    user_payload = {k: v for k, v in agent.items() if k != "_session_info"}
    user_payload["responsable_n1_nom"] = n1_full_name
    user_payload["responsable_n1"] = {
        "id_agent": agent.get("id_responsable_n1"),
        "nom_complet": n1_full_name,
    }

    with db_manager.connect() as conn:
        conn.row_factory = sqlite3.Row
        cur = conn.cursor()

        types_positions = [
            dict(r)
            for r in cur.execute(
                """
                SELECT tp.id_type_position,
                       tp.code_type,
                       tp.libelle,
                       tp.categorie,
                       COALESCE(pca.couleur_hex, tp.couleur_hex) AS couleur_hex,
                       tp.couleur_hex AS couleur_hex_defaut,
                       CASE WHEN pca.id_agent IS NULL THEN 0 ELSE 1 END AS couleur_personnalisee,
                       tp.compte_rationnaire,
                       tp.necessite_validation,
                       tp.id_workflow_defaut
                FROM types_positions tp
                LEFT JOIN preferences_couleurs_agent pca
                  ON pca.id_type_position = tp.id_type_position
                 AND pca.id_agent = ?
                WHERE tp.actif = 1
                  AND UPPER(tp.code_type) NOT LIKE '%CONGE%'
                  AND UPPER(tp.code_type) NOT LIKE '%RTT%'
                  AND UPPER(tp.code_type) NOT LIKE '%A REVOIR%'
                  AND UPPER(tp.code_type) NOT LIKE '%A_REVOIR%'
                  AND UPPER(COALESCE(tp.categorie, '')) NOT LIKE '%CONGE%'
                  AND UPPER(COALESCE(tp.categorie, '')) NOT LIKE '%RTT%'
                  AND UPPER(COALESCE(tp.categorie, '')) NOT LIKE '%A REVOIR%'
                  AND UPPER(COALESCE(tp.categorie, '')) NOT LIKE '%A_REVOIR%'
                  AND UPPER(tp.libelle) NOT LIKE '%À REVOIR%'
                  AND UPPER(tp.libelle) NOT LIKE '%A REVOIR%'
                ORDER BY tp.id_type_position;
                """,
                (agent["id_agent"],),
            ).fetchall()
        ]

        positions = [
            dict(r)
            for r in cur.execute(
                """
                SELECT p.id_position,
                       p.id_agent,
                       p.id_type_position,
                       tp.code_type,
                       tp.libelle AS type_libelle,
                       tp.categorie,
                       COALESCE(pca.couleur_hex, tp.couleur_hex) AS couleur_hex,
                       p.date_debut,
                       p.demi_journee_debut,
                       p.date_fin,
                       p.demi_journee_fin,
                       p.motif,
                       p.statut_global,
                       p.etape_courante,
                       p.date_saisie
                FROM positions_administratives p
                JOIN types_positions tp ON p.id_type_position = tp.id_type_position
                LEFT JOIN preferences_couleurs_agent pca
                  ON pca.id_type_position = tp.id_type_position
                 AND pca.id_agent = p.id_agent
                WHERE p.id_agent = ?
                  AND UPPER(TRIM(COALESCE(p.statut_global, ''))) NOT IN (
                      'REFUSE', 'REFUSEE', 'REFUSÉ', 'REFUSÉE',
                      'ANNULE', 'ANNULEE', 'ANNULÉ', 'ANNULÉE'
                  )
                  AND UPPER(COALESCE(p.statut_global, '')) NOT LIKE '%A REVOIR%'
                  AND UPPER(COALESCE(p.statut_global, '')) NOT LIKE '%À REVOIR%'
                  AND UPPER(tp.code_type) NOT LIKE '%A REVOIR%'
                  AND UPPER(tp.code_type) NOT LIKE '%A_REVOIR%'
                  AND UPPER(tp.libelle) NOT LIKE '%À REVOIR%'
                  AND UPPER(tp.libelle) NOT LIKE '%A REVOIR%'
                  AND (
                      NOT (
                          UPPER(tp.code_type) LIKE '%EXCEP%'
                          OR UPPER(COALESCE(tp.categorie, '')) LIKE '%EXCEP%'
                          OR UPPER(tp.libelle) LIKE '%EXCEPTIONNEL%'
                      )
                      OR UPPER(TRIM(COALESCE(p.statut_global, ''))) IN (
                          'VALIDE', 'VALIDEE', 'VALIDÉ', 'VALIDÉE'
                      )
                  )
                ORDER BY p.date_debut DESC, p.id_position DESC;
                """,
                (agent["id_agent"],),
            ).fetchall()
        ]

        planning_rows = [
            dict(r)
            for r in cur.execute(
                """
                SELECT p.id_position,
                       p.id_type_position,
                       tp.code_type,
                       tp.libelle,
                       tp.categorie,
                       COALESCE(pca.couleur_hex, tp.couleur_hex) AS couleur_hex,
                       p.date_debut,
                       p.date_fin,
                       p.statut_global,
                       p.motif
                FROM positions_administratives p
                JOIN types_positions tp ON p.id_type_position = tp.id_type_position
                LEFT JOIN preferences_couleurs_agent pca
                  ON pca.id_type_position = tp.id_type_position
                 AND pca.id_agent = p.id_agent
                WHERE p.id_agent = ?
                  AND p.date_debut < ?
                  AND p.date_fin >= ?
                  AND UPPER(TRIM(COALESCE(p.statut_global, ''))) NOT IN (
                      'REFUSE', 'REFUSEE', 'REFUSÉ', 'REFUSÉE',
                      'ANNULE', 'ANNULEE', 'ANNULÉ', 'ANNULÉE'
                  )
                  AND UPPER(COALESCE(p.statut_global, '')) NOT LIKE '%A REVOIR%'
                  AND UPPER(COALESCE(p.statut_global, '')) NOT LIKE '%À REVOIR%'
                  AND UPPER(tp.code_type) NOT LIKE '%A REVOIR%'
                  AND UPPER(tp.code_type) NOT LIKE '%A_REVOIR%'
                  AND UPPER(tp.libelle) NOT LIKE '%À REVOIR%'
                  AND UPPER(tp.libelle) NOT LIKE '%A REVOIR%'
                  AND (
                      NOT (
                          UPPER(tp.code_type) LIKE '%EXCEP%'
                          OR UPPER(COALESCE(tp.categorie, '')) LIKE '%EXCEP%'
                          OR UPPER(tp.libelle) LIKE '%EXCEPTIONNEL%'
                      )
                      OR UPPER(TRIM(COALESCE(p.statut_global, ''))) IN (
                          'VALIDE', 'VALIDEE', 'VALIDÉ', 'VALIDÉE'
                      )
                  )
                ORDER BY p.date_debut, p.id_position;
                """,
                (agent["id_agent"], month_end, month_start),
            ).fetchall()
        ]

        absence_requests = [
            dict(r)
            for r in cur.execute(
                """
                SELECT p.id_position,
                       p.id_agent,
                       p.id_type_position,
                       tp.code_type,
                       tp.libelle AS type_libelle,
                       tp.categorie,
                       COALESCE(pca.couleur_hex, tp.couleur_hex) AS couleur_hex,
                       p.date_debut,
                       p.demi_journee_debut,
                       p.date_fin,
                       p.demi_journee_fin,
                       p.motif,
                       p.statut_global,
                       p.etape_courante,
                       p.date_saisie
                FROM positions_administratives p
                JOIN types_positions tp ON p.id_type_position = tp.id_type_position
                LEFT JOIN preferences_couleurs_agent pca
                  ON pca.id_type_position = tp.id_type_position
                 AND pca.id_agent = p.id_agent
                WHERE p.id_agent = ?
                  AND (
                      UPPER(COALESCE(tp.categorie, '')) LIKE '%ABS%'
                      OR UPPER(COALESCE(tp.code_type, '')) LIKE '%ABS%'
                  )
                  AND UPPER(TRIM(COALESCE(p.statut_global, ''))) NOT IN (
                      'REFUSE', 'REFUSEE', 'REFUSÉ', 'REFUSÉE',
                      'ANNULE', 'ANNULEE', 'ANNULÉ', 'ANNULÉE'
                  )
                  AND UPPER(COALESCE(p.statut_global, '')) NOT LIKE '%A REVOIR%'
                  AND UPPER(COALESCE(p.statut_global, '')) NOT LIKE '%À REVOIR%'
                ORDER BY p.date_debut DESC, p.id_position DESC;
                """,
                (agent["id_agent"],),
            ).fetchall()
        ]

    return {
        "month": f"{year:04d}-{m:02d}",
        "user": user_payload,
        "types_positions": types_positions,
        "positions": positions,
        "planning": planning_rows,
        "absence_requests": absence_requests,
    }


@router.post("/api/positions", status_code=201)
def create_position(
    payload: PositionCreateRequest,
    agent: dict = Depends(get_current_agent),
    db_manager: DatabaseConnectionManager = Depends(get_db_manager),
):
    with db_manager.connect(immediate=True) as conn:
        try:
            _verifier_plafond_absence_exceptionnelle(
                conn=conn,
                id_agent=agent["id_agent"],
                code_type=payload.code_type,
                date_debut=payload.date_debut,
                date_fin=payload.date_fin,
                duree_heures=payload.duree_heures,
            )
            service = PositionService(conn)
            return service.create_position(
                agent=agent,
                code_type=payload.code_type,
                date_debut=payload.date_debut,
                date_fin=payload.date_fin,
                demi_journee_debut=payload.demi_journee_debut,
                demi_journee_fin=payload.demi_journee_fin,
                motif=payload.motif,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        except LookupError as exc:
            raise HTTPException(status_code=404, detail=str(exc))


@router.get("/api/agent/repas")
def get_agent_meal_exclusions(
    month: Optional[str] = Query(default=None, description="Format YYYY-MM"),
    agent: dict = Depends(get_current_agent),
    db_manager: DatabaseConnectionManager = Depends(get_db_manager),
):
    if month is None:
        today = date.today()
        year, month_number = today.year, today.month
    else:
        try:
            if len(month) != 7 or month[4] != "-":
                raise ValueError
            year, month_number = (int(part) for part in month.split("-"))
            date(year, month_number, 1)
        except (TypeError, ValueError):
            raise HTTPException(status_code=400, detail="Mois invalide. Format attendu : YYYY-MM.")

    month_start = date(year, month_number, 1)
    month_end = (
        date(year + 1, 1, 1)
        if month_number == 12
        else date(year, month_number + 1, 1)
    )

    with db_manager.connect() as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            """
            SELECT date_jour, motif, date_maj
            FROM repas_exclusions
            WHERE id_agent = ?
              AND date_jour >= ?
              AND date_jour < ?
            ORDER BY date_jour;
            """,
            (agent["id_agent"], month_start.isoformat(), month_end.isoformat()),
        ).fetchall()

    return {
        "month": f"{year:04d}-{month_number:02d}",
        "exclusions": [dict(row) for row in rows],
    }


@router.post("/api/agent/repas/non-mangeant")
def set_agent_meal_exclusion(
    payload: MealExclusionRequest,
    agent: dict = Depends(get_current_agent),
    db_manager: DatabaseConnectionManager = Depends(get_db_manager),
):
    date_jour = payload.date_jour.isoformat()
    motif = (payload.motif or "").strip() or None
    if motif and len(motif) > 250:
        raise HTTPException(status_code=422, detail="Le motif ne peut pas dépasser 250 caractères.")

    with db_manager.connect(immediate=True) as conn:
        conn.row_factory = sqlite3.Row
        cur = conn.cursor()
        previous = cur.execute(
            """
            SELECT id_exclusion, date_jour, motif
            FROM repas_exclusions
            WHERE id_agent = ? AND date_jour = ?;
            """,
            (agent["id_agent"], date_jour),
        ).fetchone()

        if payload.non_mangeant:
            cur.execute(
                """
                INSERT INTO repas_exclusions (id_agent, date_jour, motif)
                VALUES (?, ?, ?)
                ON CONFLICT(id_agent, date_jour)
                DO UPDATE SET
                    motif = excluded.motif,
                    date_maj = CURRENT_TIMESTAMP;
                """,
                (agent["id_agent"], date_jour, motif),
            )
            current = cur.execute(
                """
                SELECT id_exclusion, date_jour, motif
                FROM repas_exclusions
                WHERE id_agent = ? AND date_jour = ?;
                """,
                (agent["id_agent"], date_jour),
            ).fetchone()
            cur.execute(
                """
                INSERT INTO historique_audit (
                    id_auteur, type_action, cible_table, id_enregistrement_cible,
                    anciennes_valeurs, nouvelles_valeurs, details
                )
                VALUES (?, 'DECLARATION_NON_MANGEANT', 'repas_exclusions', ?, ?, ?, ?);
                """,
                (
                    agent["id_agent"],
                    current["id_exclusion"],
                    json.dumps(dict(previous), ensure_ascii=False) if previous else None,
                    json.dumps(dict(current), ensure_ascii=False),
                    f"Déclaration non mangeant pour le {date_jour}.",
                ),
            )
            return {
                "saved": True,
                "date_jour": date_jour,
                "motif": motif,
            }

        cur.execute(
            "DELETE FROM repas_exclusions WHERE id_agent = ? AND date_jour = ?;",
            (agent["id_agent"], date_jour),
        )
        deleted = cur.rowcount > 0
        if deleted:
            cur.execute(
                """
                INSERT INTO historique_audit (
                    id_auteur, type_action, cible_table, id_enregistrement_cible,
                    anciennes_valeurs, details
                )
                VALUES (?, 'RETRAIT_NON_MANGEANT', 'repas_exclusions', ?, ?, ?);
                """,
                (
                    agent["id_agent"],
                    previous["id_exclusion"],
                    json.dumps(dict(previous), ensure_ascii=False),
                    f"Retrait de la déclaration non mangeant pour le {date_jour}.",
                ),
            )

    return {"deleted": deleted, "date_jour": date_jour}


@router.patch("/api/agent/settings/colors")
def update_position_colors(
    payload: PositionColorUpdateRequest,
    agent: dict = Depends(get_current_agent),
    db_manager: DatabaseConnectionManager = Depends(get_db_manager),
):
    with db_manager.connect() as conn:
        cur = conn.cursor()
        row = cur.execute(
            "SELECT id_type_position FROM types_positions WHERE id_type_position = ? AND actif = 1;",
            (payload.id_type_position,),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Type de position introuvable.")

        cur.execute(
            """
            INSERT INTO preferences_couleurs_agent (id_agent, id_type_position, couleur_hex)
            VALUES (?, ?, ?)
            ON CONFLICT(id_agent, id_type_position)
            DO UPDATE SET couleur_hex = excluded.couleur_hex;
            """,
            (agent["id_agent"], payload.id_type_position, payload.couleur_hex.upper()),
        )
        return {
            "updated": True,
            "couleur_hex": payload.couleur_hex.upper(),
            "couleur_personnalisee": True,
        }


@router.delete("/api/agent/settings/colors/{id_type_position}")
def reset_position_color(
    id_type_position: int,
    agent: dict = Depends(get_current_agent),
    db_manager: DatabaseConnectionManager = Depends(get_db_manager),
):
    with db_manager.connect() as conn:
        cur = conn.cursor()
        row = cur.execute(
            """
            SELECT couleur_hex
            FROM types_positions
            WHERE id_type_position = ? AND actif = 1;
            """,
            (id_type_position,),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Type de position introuvable.")

        cur.execute(
            """
            DELETE FROM preferences_couleurs_agent
            WHERE id_agent = ? AND id_type_position = ?;
            """,
            (agent["id_agent"], id_type_position),
        )
        return {
            "updated": True,
            "couleur_hex": row["couleur_hex"],
            "couleur_personnalisee": False,
        }



def create_app(
    *,
    db_manager_override: Optional[DatabaseConnectionManager] = None,
    identity_provider: Optional[IdentityProvider] = None,
    session_service_factory: Optional[Callable[[sqlite3.Connection], SessionService]] = None,
    session_resolver_override: Optional[WindowsSessionResolver] = None,
    public_origin_override: Optional[str] = None,
) -> FastAPI:
    """Create an application with replaceable infrastructure dependencies.

    Production defaults are preserved. Tests can supply an isolated database,
    a fake trusted identity provider and a session-service factory.
    """
    @asynccontextmanager
    async def lifespan(application: FastAPI):
        ensure_agent_color_preferences_table(application.state.db_manager)
        yield

    application = FastAPI(
        title="Gestion des Positions Administratives - API",
        lifespan=lifespan,
    )
    application.state.db_manager = db_manager_override or DatabaseConnectionManager(DB_PATH)
    dev_origin = (
        public_origin_override
        if public_origin_override is not None
        else os.environ.get("APP_PUBLIC_ORIGIN")
    )
    dev_test_login_enabled = (
        os.environ.get("APP_ENV", "").strip().lower() == "development"
        and os.environ.get("APP_ENABLE_TEST_LOGIN", "").strip().lower() == "true"
        and _is_loopback_hostname(urlsplit(dev_origin or "").hostname)
    )
    application.state.dev_test_login_enabled = dev_test_login_enabled
    if identity_provider is None and dev_test_login_enabled:
        identity_provider = DevelopmentIdentityProvider()
    application.state.identity_provider = identity_provider
    application.state.session_service_factory = session_service_factory or build_session_service
    application.state.session_resolver = session_resolver_override or WindowsSessionResolver()

    configured_origin = (
        public_origin_override
        if public_origin_override is not None
        else os.environ.get("APP_PUBLIC_ORIGIN")
    )
    local_http_enabled = (
        os.environ.get("APP_ENV", "").strip().lower() == "development"
        and os.environ.get("APP_ALLOW_LOCAL_HTTP", "").strip().lower() == "true"
    )
    application.state.allow_local_http = local_http_enabled
    application.state.public_origin = _normalize_origin(
        configured_origin, allow_local_http=local_http_enabled
    )
    if configured_origin and application.state.public_origin is None:
        raise ValueError(
            "APP_PUBLIC_ORIGIN doit être une origine HTTPS sans chemin. "
            "HTTP est autorisé uniquement en développement avec "
            "APP_ENV=development, APP_ALLOW_LOCAL_HTTP=true et une adresse locale."
        )
    application.state.secure_cookies = not (
        local_http_enabled
        and urlsplit(configured_origin or "").scheme.lower() == "http"
    )

    @application.middleware("http")
    async def enforce_origin_and_csrf(request: Request, call_next):
        if request.method.upper() in {"POST", "PUT", "PATCH", "DELETE"}:
            expected_origin = request.app.state.public_origin
            request_origin = _normalize_origin(
                request.headers.get("origin"),
                allow_local_http=request.app.state.allow_local_http,
            )

            if expected_origin is None:
                return JSONResponse(
                    {"detail": "Origine publique HTTPS non configurée."},
                    status_code=503,
                )
            if request_origin is None or not hmac.compare_digest(
                request_origin, expected_origin
            ):
                return JSONResponse(
                    {"detail": "Origine de la requête non autorisée."},
                    status_code=403,
                )

            # Login is protected by Origin because no application session exists yet.
            # Every other mutation carrying an authenticated session must also
            # prove possession of the separate CSRF cookie through the request header.
            if (
                request.url.path != "/api/auth/login"
                and request.cookies.get(SESSION_COOKIE_NAME)
                and not _csrf_tokens_match(request)
            ):
                return JSONResponse(
                    {"detail": "Jeton CSRF invalide ou absent."},
                    status_code=403,
                )

        return await call_next(request)

    application.include_router(router)
    application.include_router(
        build_admin_router(
            get_db_manager=get_db_manager,
            get_current_agent=get_current_agent,
        )
    )
    application.include_router(
        build_manager_router(
            get_db_manager=get_db_manager,
            get_current_agent=get_current_agent,
        )
    )
    application.include_router(
        build_manager_delegations_router(
            get_db_manager=get_db_manager,
            get_current_agent=get_current_agent,
        )
    )

    # Expose /html/... for the agent workspace scripts and HTML fragments.
    application.mount("/html", StaticFiles(directory=HTML_DIR), name="html")

    return application


app = create_app()
