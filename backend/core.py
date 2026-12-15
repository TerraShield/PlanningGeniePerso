import hmac
import ipaddress
import json
import os
import re
import secrets
import sqlite3
from datetime import date, timedelta
from pathlib import Path
from typing import Optional
from urllib.parse import urlsplit

from fastapi import Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, field_validator

from auth.session_service import SessionService
from auth.windows_session import WindowsSessionResolver
from db.connection import DatabaseConnectionManager
from repositories.agent_repository import AgentRepository
from repositories.session_repository import SessionRepository

BASE_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = BASE_DIR.parent
HTML_DIR = (
    PROJECT_ROOT / "html"
    if (PROJECT_ROOT / "html").exists()
    else BASE_DIR / "html"
)
DB_PATH = Path(
    os.environ.get(
        "APP_DB_PATH",
        BASE_DIR / "SQL" / "fichier.sqlite"
        if (BASE_DIR / "SQL" / "fichier.sqlite").exists()
        else PROJECT_ROOT / "SQL" / "fichier.sqlite",
    )
)

SESSION_COOKIE_NAME = "planning_genie_session"
CSRF_COOKIE_NAME = "planning_genie_csrf"
CSRF_HEADER_NAME = "X-CSRF-Token"
SESSION_COOKIE_MAX_AGE = 30 * 60

db_manager = DatabaseConnectionManager(DB_PATH)
session_resolver = WindowsSessionResolver()


def build_session_service(conn: sqlite3.Connection) -> SessionService:
    """Build a session service bound to the caller's SQLite connection."""
    return SessionService(SessionRepository(conn))


MAX_HEURES_ABS_EXCEPTIONNELLE_PAR_JOUR = 2.0


# --- Modèles Pydantic ---

class PositionCreateRequest(BaseModel):
    code_type: str = Field(default="ABS_EXCEPTIONNELLE", min_length=1)
    date_debut: date
    date_fin: date
    demi_journee_debut: str = Field(default="MATIN")
    demi_journee_fin: str = Field(default="APRES_MIDI")
    duree_heures: float = Field(default=1.0, gt=0, le=MAX_HEURES_ABS_EXCEPTIONNELLE_PAR_JOUR)
    intitule: Optional[str] = Field(default=None, max_length=200)
    emplacement: Optional[str] = Field(default=None, max_length=120)
    motif: str = Field(..., min_length=1, max_length=500)

    @field_validator("motif")
    @classmethod
    def validate_motif_not_blank(cls, v: str) -> str:
        cleaned = re.sub(r"^\[\d{2}:\d{2}-\d{2}:\d{2}\]\s*", "", v or "").strip()
        if not cleaned:
            raise ValueError("Le motif est obligatoire.")
        return v.strip()


class AgentPlanningPositionUpdateRequest(BaseModel):
    code_type: Optional[str] = None
    date_debut: Optional[date] = None
    date_fin: Optional[date] = None
    demi_journee_debut: Optional[str] = None
    demi_journee_fin: Optional[str] = None
    intitule: Optional[str] = Field(default=None, max_length=200)
    emplacement: Optional[str] = Field(default=None, max_length=120)
    motif: Optional[str] = Field(default=None, max_length=500)


class ManagerPositionUpdateRequest(BaseModel):
    id_position: int
    code_type: Optional[str] = None
    date_debut: Optional[date] = None
    date_fin: Optional[date] = None
    intitule: Optional[str] = Field(default=None, max_length=200)
    emplacement: Optional[str] = Field(default=None, max_length=120)
    motif: Optional[str] = Field(default=None, max_length=500)
    nouvel_agent_id: Optional[int] = None


class ManagerBulkPlanningRequest(BaseModel):
    id_agents: list[int] = Field(default_factory=list)
    date_debut: Optional[date] = None
    date_fin: Optional[date] = None
    code_type: str = Field(min_length=1)
    intitule: Optional[str] = Field(default=None, max_length=200)
    emplacement: Optional[str] = Field(default=None, max_length=120)
    motif: Optional[str] = Field(default=None, max_length=500)


class PositionColorUpdateRequest(BaseModel):
    id_type_position: int
    couleur_hex: str = Field(pattern=r"^#[0-9A-Fa-f]{6}$")


class ManagerDecisionRequest(BaseModel):
    action: str = Field(pattern=r"^(VALIDER|REFUSER)$")
    commentaire: Optional[str] = Field(default=None, max_length=500)


class ManagerDelegationRequest(BaseModel):
    id_suppleant: int
    date_debut: date
    date_fin: date
    deleguer_droits: bool = True


class AgentMealExclusionRequest(BaseModel):
    date_jour: date
    non_mangeant: bool = True
    motif: Optional[str] = Field(default=None, max_length=250)


class AgentIdentityUpdateRequest(BaseModel):
    matricule: Optional[str] = Field(default=None, max_length=60)
    nom: Optional[str] = Field(default=None, max_length=120)
    prenom: Optional[str] = Field(default=None, max_length=120)
    email: Optional[str] = Field(default=None, max_length=160)
    id_grade: Optional[int] = None
    id_role: Optional[int] = None
    id_service: Optional[int] = None
    id_responsable_n1: Optional[int] = None
    actif: Optional[bool] = None


# --- Helpers Sécurité, Cookies & CSRF ---

def is_loopback_hostname(hostname: Optional[str]) -> bool:
    if not hostname:
        return False
    if hostname.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(hostname).is_loopback
    except ValueError:
        return False


def normalize_origin(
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
        and is_loopback_hostname(parsed.hostname)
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


def csrf_tokens_match(request: Request) -> bool:
    cookie_token = request.cookies.get(CSRF_COOKIE_NAME)
    header_token = request.headers.get(CSRF_HEADER_NAME)
    return bool(
        cookie_token
        and header_token
        and hmac.compare_digest(cookie_token, header_token)
    )


def generate_csrf_token() -> str:
    return secrets.token_urlsafe(32)


def set_auth_cookies(
    response, session_token: str, csrf_token: str, *, secure: bool = True
) -> None:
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


def clear_auth_cookies(response, *, secure: bool = True) -> None:
    response.delete_cookie(
        key=SESSION_COOKIE_NAME, path="/", secure=secure, httponly=True, samesite="lax"
    )
    response.delete_cookie(
        key=CSRF_COOKIE_NAME, path="/", secure=secure, httponly=False, samesite="lax"
    )


def validate_mutation_security(
    request: Request,
    *,
    public_origin: Optional[str],
    allow_local_http: bool = False,
    require_csrf_when_session: bool = True,
) -> Optional[JSONResponse]:
    """Enforce Origin and CSRF checks on state-changing HTTP methods."""
    if request.method.upper() not in {"POST", "PUT", "PATCH", "DELETE"}:
        return None

    request_origin = normalize_origin(
        request.headers.get("origin"), allow_local_http=allow_local_http
    )
    if public_origin is None:
        return JSONResponse(
            {"detail": "Origine publique HTTPS non configurée."},
            status_code=503,
        )
    if request_origin is None or not hmac.compare_digest(request_origin, public_origin):
        return JSONResponse(
            {"detail": "Origine de la requête non autorisée."},
            status_code=403,
        )
    if (
        require_csrf_when_session
        and request.url.path != "/api/auth/login"
        and request.cookies.get(SESSION_COOKIE_NAME)
        and not csrf_tokens_match(request)
    ):
        return JSONResponse(
            {"detail": "Jeton CSRF invalide ou absent."},
            status_code=403,
        )
    return None


# --- Helpers Métier, Grades & Demi-journées ---

def norm_key(s: str) -> str:
    return " ".join((s or "").strip().lower().split())


def get_grades_referentiel(conn: sqlite3.Connection) -> list[dict]:
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        """
        SELECT id_grade, code_grade, libelle, categorie, ordre_hierarchique
        FROM grades
        ORDER BY ordre_hierarchique ASC, id_grade ASC;
        """
    ).fetchall()
    return [dict(r) for r in rows]


def enrichir_agent_avec_grade(conn: sqlite3.Connection, agent: Optional[dict]) -> Optional[dict]:
    if not agent:
        return agent
    id_grade = agent.get("id_grade")
    if id_grade is None:
        agent.setdefault("code_grade", None)
        agent.setdefault("libelle_grade", None)
        agent.setdefault("categorie_grade", None)
        agent.setdefault("ordre_hierarchique", None)
        return agent

    conn.row_factory = sqlite3.Row
    row = conn.execute(
        """
        SELECT id_grade, code_grade, libelle, categorie, ordre_hierarchique
        FROM grades
        WHERE id_grade = ?;
        """,
        (id_grade,),
    ).fetchone()
    if row:
        agent["code_grade"] = row["code_grade"]
        agent["libelle_grade"] = row["libelle"]
        agent["categorie_grade"] = row["categorie"]
        agent["ordre_hierarchique"] = row["ordre_hierarchique"]
    else:
        agent.setdefault("code_grade", None)
        agent.setdefault("libelle_grade", None)
        agent.setdefault("categorie_grade", None)
        agent.setdefault("ordre_hierarchique", None)
    return agent


def est_type_exceptionnel(code_type: str, categorie: Optional[str], libelle: Optional[str]) -> bool:
    c_u = (code_type or "").strip().upper()
    cat_u = (categorie or "").strip().upper()
    lib_u = (libelle or "").strip().upper()
    return (
        c_u == "ABS_EXCEPTIONNELLE"
        or "EXCEPTIONNEL" in c_u
        or "EXCEPTIONNEL" in cat_u
        or "EXCEPTIONNEL" in lib_u
    )


def half_day_index(d: date, demi_journee: str | None) -> int:
    dj = (demi_journee or "MATIN").strip().upper()
    offset = 1 if dj in ("APRES_MIDI", "APRES-MIDI", "PM") else 0
    return d.toordinal() * 2 + offset


def compute_half_day_duration(
    d_start: date, dj_start: str | None, d_end: date, dj_end: str | None
) -> float:
    start_idx = half_day_index(d_start, dj_start)
    end_idx = half_day_index(d_end, dj_end)
    slots = max(1, end_idx - start_idx + 1)
    return round(slots * 0.5, 2)


def position_couvre_demi_journee(pos: dict, target_day: date, half_day: str) -> bool:
    d_start = date.fromisoformat(str(pos["date_debut"])[:10])
    d_end = date.fromisoformat(str(pos["date_fin"])[:10])
    if target_day < d_start or target_day > d_end:
        return False

    dj_start = str(pos.get("demi_journee_debut") or "MATIN").strip().upper()
    dj_end = str(pos.get("demi_journee_fin") or "APRES_MIDI").strip().upper()

    if target_day == d_start and half_day == "MATIN" and dj_start == "APRES_MIDI":
        return False
    if target_day == d_end and half_day == "APRES_MIDI" and dj_end == "MATIN":
        return False
    return True


def est_mangeant(
    code_type: str,
    libelle: str,
    emplacement: Optional[str],
    base_keywords: tuple[str, ...] = ("ANGERS", "BASE"),
) -> bool:
    code_u = (code_type or "").strip().upper()
    emp_u = (emplacement or "").strip().upper()
    if code_u == "PRESENT":
        return True
    if code_u == "STAGE":
        if not emp_u:
            return False
        return any(kw in emp_u for kw in base_keywords)
    return False


def verifier_plafond_absence_exceptionnelle(
    conn: sqlite3.Connection,
    id_agent: int,
    code_type: str,
    date_debut: date,
    date_fin: date,
    duree_heures: float,
    exclude_id_position: Optional[int] = None,
) -> None:
    if date_fin < date_debut:
        raise ValueError("La date de fin doit être supérieure ou égale à la date de début.")

    if duree_heures <= 0 or duree_heures > MAX_HEURES_ABS_EXCEPTIONNELLE_PAR_JOUR:
        raise ValueError(
            f"La durée d'une absence exceptionnelle ne peut pas dépasser {MAX_HEURES_ABS_EXCEPTIONNELLE_PAR_JOUR:g} h par jour."
        )

    conn.row_factory = sqlite3.Row
    cur = conn.cursor()

    type_row = cur.execute(
        "SELECT code_type, categorie, libelle FROM types_positions WHERE code_type = ?;",
        (code_type,),
    ).fetchone()

    code_upper = (type_row["code_type"] if type_row else code_type).upper()
    cat_upper = (type_row["categorie"] if type_row and type_row["categorie"] else "").upper()
    lib_upper = (type_row["libelle"] if type_row and type_row["libelle"] else "").upper()

    combined = f"{code_upper} {cat_upper} {lib_upper}"
    if any(k in combined for k in ("A REVOIR", "À REVOIR", "A_REVOIR")):
        raise ValueError("Les types à revoir ne sont pas autorisés.")

    if not est_type_exceptionnel(code_upper, cat_upper, lib_upper):
        return

    query = """
        SELECT p.date_debut, p.date_fin, p.motif
        FROM positions_administratives p
        JOIN types_positions tp ON p.id_type_position = tp.id_type_position
        WHERE p.id_agent = ?
          AND p.statut_global NOT IN ('REFUSE', 'ANNULE')
          AND p.date_debut <= ?
          AND p.date_fin >= ?
    """
    params: list = [id_agent, date_fin.isoformat(), date_debut.isoformat()]
    if exclude_id_position is not None:
        query += " AND p.id_position != ?"
        params.append(exclude_id_position)

    existing_rows = cur.execute(query, tuple(params)).fetchall()

    def _heures_depuis_motif(motif_val: Optional[str]) -> float:
        if not motif_val:
            return 1.0
        parts = motif_val.strip().split("]", 1)
        if len(parts) == 2 and parts[0].startswith("[") and "-" in parts[0][1:]:
            try:
                start_str, end_str = parts[0][1:].split("-", 1)
                sh, sm = map(int, start_str.strip().split(":"))
                eh, em = map(int, end_str.strip().split(":"))
                diff_h = ((eh * 60 + em) - (sh * 60 + sm)) / 60.0
                if 0 < diff_h <= MAX_HEURES_ABS_EXCEPTIONNELLE_PAR_JOUR:
                    return diff_h
            except ValueError:
                pass
        return 1.0

    current_day = date_debut
    while current_day <= date_fin:
        cumul_jour = duree_heures
        for row in existing_rows:
            d_start = date.fromisoformat(row["date_debut"])
            d_end = date.fromisoformat(row["date_fin"])
            if d_start <= current_day <= d_end:
                cumul_jour += _heures_depuis_motif(row["motif"])

        if cumul_jour > MAX_HEURES_ABS_EXCEPTIONNELLE_PAR_JOUR + 1e-9:
            raise ValueError(
                f"Cumul dépassé le {current_day.isoformat()} : maximum {MAX_HEURES_ABS_EXCEPTIONNELLE_PAR_JOUR:g} h par jour "
                f"(2 × 1 h maximum), cumul demandé : {cumul_jour:g} h."
            )
        current_day += timedelta(days=1)


def valider_emplacement_local(cur: sqlite3.Cursor, emplacement: Optional[str]) -> Optional[str]:
    if emplacement is None:
        return None
    cleaned = " ".join(emplacement.strip().split())
    return cleaned or None


def ensure_lieux_schema(conn: sqlite3.Connection) -> None:
    cur = conn.cursor()
    cols = {
        r["name"] if isinstance(r, sqlite3.Row) else r[1]
        for r in cur.execute("PRAGMA table_info(positions_administratives);").fetchall()
    }
    if "emplacement" not in cols:
        cur.execute("ALTER TABLE positions_administratives ADD COLUMN emplacement TEXT;")
    if "intitule" not in cols:
        cur.execute("ALTER TABLE positions_administratives ADD COLUMN intitule TEXT;")

    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS grades (
            id_grade INTEGER PRIMARY KEY AUTOINCREMENT,
            code_grade TEXT NOT NULL UNIQUE,
            libelle TEXT NOT NULL,
            categorie TEXT NOT NULL,
            ordre_hierarchique INTEGER NOT NULL DEFAULT 0
        );
        """
    )
    agent_cols = {
        r["name"] if isinstance(r, sqlite3.Row) else r[1]
        for r in cur.execute("PRAGMA table_info(agents);").fetchall()
    }
    if "id_grade" not in agent_cols:
        cur.execute("ALTER TABLE agents ADD COLUMN id_grade INTEGER REFERENCES grades(id_grade) ON DELETE SET NULL;")

    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS lieux_autorises (
            id_lieu INTEGER PRIMARY KEY AUTOINCREMENT,
            libelle TEXT NOT NULL UNIQUE,
            actif INTEGER NOT NULL DEFAULT 1
        );
        """
    )
    count_row = cur.execute("SELECT COUNT(*) AS cnt FROM lieux_autorises;").fetchone()
    cnt = count_row["cnt"] if isinstance(count_row, sqlite3.Row) else count_row[0]
    if cnt == 0:
        cur.executemany(
            "INSERT OR IGNORE INTO lieux_autorises (libelle, actif) VALUES (?, 1);",
            [
                ("Angers (49000)",),
                ("Tours (37000)",),
                ("Le Mans (72000)",),
                ("Nantes (44000)",),
                ("Saumur (49400)",),
            ],
        )

    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS repas_exclusions (
            id_exclusion INTEGER PRIMARY KEY AUTOINCREMENT,
            id_agent INTEGER NOT NULL,
            date_jour TEXT NOT NULL,
            motif TEXT,
            date_maj TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(id_agent, date_jour),
            FOREIGN KEY (id_agent) REFERENCES agents(id_agent)
        );
        """
    )
    conn.commit()


def log_audit(
    cur: sqlite3.Cursor,
    id_auteur: int,
    type_action: str,
    cible_table: str,
    id_enregistrement_cible: Optional[int],
    details: str,
    anciennes_valeurs: Optional[dict] = None,
    nouvelles_valeurs: Optional[dict] = None,
) -> None:
    cur.execute(
        """
        INSERT INTO historique_audit (
            id_auteur, type_action, cible_table, id_enregistrement_cible,
            anciennes_valeurs, nouvelles_valeurs, details
        )
        VALUES (?, ?, ?, ?, ?, ?, ?);
        """,
        (
            id_auteur,
            type_action,
            cible_table,
            id_enregistrement_cible,
            json.dumps(anciennes_valeurs, ensure_ascii=False) if anciennes_valeurs is not None else None,
            json.dumps(nouvelles_valeurs, ensure_ascii=False) if nouvelles_valeurs is not None else None,
            details,
        ),
    )


# --- Dépendances d'authentification & contrôle d'accès ---

def get_current_agent(
    request: Request,
    as_login: Optional[str] = Query(default=None),
) -> dict:
    session_token = request.cookies.get(SESSION_COOKIE_NAME)
    if session_token:
        with db_manager.connect(immediate=True) as conn:
            session = build_session_service(conn).validate_session(session_token)
            agent = (
                AgentRepository(conn).find_active_by_id(session["id_agent"])
                if session
                else None
            )
            if agent:
                enrichir_agent_avec_grade(conn, agent)

        if not session:
            raise HTTPException(status_code=401, detail="Session applicative invalide ou expirée.")
        if not agent:
            raise HTTPException(status_code=403, detail="Compte agent inconnu ou inactif.")
        agent.setdefault(
            "_session_info",
            {
                "login_windows": agent.get("login_windows"),
                "auth_mode": "cookie_session",
                "system_login_windows": None,
            },
        )
        return agent

    session_info = session_resolver.resolve(override_login=as_login)
    login = session_info["login_windows"]
    if not login:
        raise HTTPException(status_code=401, detail="Session Windows introuvable.")

    with db_manager.connect() as conn:
        agent = AgentRepository(conn).find_active_by_login(login)
        if agent:
            enrichir_agent_avec_grade(conn, agent)

    if not agent:
        raise HTTPException(
            status_code=403,
            detail={
                "message": "Session Windows non reconnue ou compte inactif.",
                "login_windows": login,
                "auth_mode": session_info["auth_mode"],
            },
        )
    agent["_session_info"] = session_info
    return agent


def verifier_acces_admin(agent: dict) -> None:
    role_code = str(agent.get("code_role") or "").upper()
    acces_admin = bool(agent.get("acces_admin"))
    if role_code != "ADMIN" and not acces_admin:
        raise HTTPException(status_code=403, detail="Accès réservé aux administrateurs.")


def verifier_acces_secretariat(agent: dict) -> None:
    role_code = str(agent.get("code_role") or "").strip().upper()
    vue_globale = bool(agent.get("vue_globale"))
    acces_admin = bool(agent.get("acces_admin"))
    acces_secretariat = bool(agent.get("acces_secretariat"))
    if (
        role_code not in ("SECRETARIAT", "ADMIN")
        and not vue_globale
        and not acces_admin
        and not acces_secretariat
    ):
        raise HTTPException(
            status_code=403,
            detail="Accès réservé au secrétariat, à la vision globale ou à l'administration.",
        )


def get_current_secretariat(agent: dict = Depends(get_current_agent)) -> dict:
    verifier_acces_secretariat(agent)
    return agent


def get_suppleance_active_pour_suppleant(
    conn: sqlite3.Connection,
    id_suppleant: int,
    today_iso: Optional[str] = None,
) -> Optional[dict]:
    conn.row_factory = sqlite3.Row
    day_ref = today_iso or date.today().isoformat()
    row = conn.execute(
        """
        SELECT s.id_suppleance, s.id_titulaire, s.id_suppleant,
               s.date_debut, s.date_fin,
               COALESCE(s.deleguer_validation, 1) AS deleguer_validation,
               COALESCE(s.deleguer_planning, 1) AS deleguer_planning,
               t.nom AS titulaire_nom, t.prenom AS titulaire_prenom
        FROM suppleances s
        JOIN agents t ON s.id_titulaire = t.id_agent
        WHERE s.id_suppleant = ?
          AND COALESCE(s.actif, 1) = 1
          AND s.date_debut <= ?
          AND s.date_fin >= ?
          AND (COALESCE(s.deleguer_validation, 1) = 1 OR COALESCE(s.deleguer_planning, 1) = 1)
        ORDER BY s.id_suppleance DESC
        LIMIT 1;
        """,
        (id_suppleant, day_ref, day_ref),
    ).fetchone()
    if not row:
        return None
    d = dict(row)
    d["deleguer_validation"] = bool(d["deleguer_validation"])
    d["deleguer_planning"] = bool(d["deleguer_planning"])
    d["titulaire_nom_complet"] = (
        f"{d.get('titulaire_prenom') or ''} {d.get('titulaire_nom') or ''}".strip()
    )
    return d