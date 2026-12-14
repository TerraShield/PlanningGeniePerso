import csv
import io
import json
import os
import sqlite3
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Optional

from fastapi import Depends, FastAPI, File, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from auth.windows_session import WindowsSessionResolver
from db.connection import DatabaseConnectionManager
from repositories.agent_repository import AgentRepository
from services.position_service import PositionService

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
db_manager = DatabaseConnectionManager(DB_PATH)
session_resolver = WindowsSessionResolver()

MAX_HEURES_ABS_EXCEPTIONNELLE_PAR_JOUR = 2.0

app = FastAPI(title="Gestion des Positions Administratives - API")
# noinspection PyTypeChecker
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Expose /html/... pour charger les scripts JS et fragments HTML de l'espace agent
app.mount("/html", StaticFiles(directory=HTML_DIR), name="html")


class PositionCreateRequest(BaseModel):
    code_type: str = Field(default="ABS_EXCEPTIONNELLE", min_length=1)
    date_debut: date
    date_fin: date
    demi_journee_debut: str = Field(default="MATIN")
    demi_journee_fin: str = Field(default="APRES_MIDI")
    duree_heures: float = Field(default=1.0, gt=0, le=MAX_HEURES_ABS_EXCEPTIONNELLE_PAR_JOUR)
    motif: Optional[str] = Field(default=None, max_length=500)


class PositionColorUpdateRequest(BaseModel):
    id_type_position: int
    couleur_hex: str = Field(pattern=r"^#[0-9A-Fa-f]{6}$")


class ManagerDecisionRequest(BaseModel):
    action: str = Field(pattern=r"^(VALIDER|REFUSER|DELEGUER)$")
    id_suppleant: Optional[int] = None
    commentaire: Optional[str] = Field(default=None, max_length=500)


class ManagerPositionUpdateRequest(BaseModel):
    id_position: int
    code_type: Optional[str] = None
    date_debut: Optional[date] = None
    date_fin: Optional[date] = None
    emplacement: Optional[str] = Field(default=None, max_length=120)
    motif: Optional[str] = Field(default=None, max_length=500)
    nouvel_agent_id: Optional[int] = None


class ManagerBulkPlanningRequest(BaseModel):
    id_agents: list[int] = Field(default_factory=list)
    date_debut: Optional[date] = None
    date_fin: Optional[date] = None
    code_type: str = Field(min_length=1)
    emplacement: Optional[str] = Field(default=None, max_length=120)


class ManagerDelegationRequest(BaseModel):
    id_suppleant: int
    date_debut: date
    date_fin: date
    deleguer_droits: bool = True


class AgentMealExclusionRequest(BaseModel):
    date_jour: date
    non_mangeant: bool = True
    motif: Optional[str] = Field(default=None, max_length=250)


class AdminLieuCreateRequest(BaseModel):
    libelle: str = Field(min_length=1, max_length=120)


class AdminLieuUpdateRequest(BaseModel):
    libelle: Optional[str] = Field(default=None, min_length=1, max_length=120)
    actif: Optional[bool] = None
    update_positions: bool = True


class AdminPositionForceRequest(BaseModel):
    id_agent: int
    id_type_position: int
    date_debut: date
    date_fin: date
    emplacement: Optional[str] = Field(default=None, max_length=120)
    motif: Optional[str] = Field(default=None, max_length=500)


def _norm_key(s: str) -> str:
    return " ".join((s or "").strip().lower().split())


def _verifier_plafond_absence_exceptionnelle(
    conn: sqlite3.Connection,
    id_agent: int,
    code_type: str,
    date_debut: date,
    date_fin: date,
    duree_heures: float,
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
    if any(k in combined for k in ("CONGE", "CONGÉ", "RTT", "A REVOIR", "À REVOIR", "A_REVOIR")):
        raise ValueError("Les types Congés, RTT ou à revoir ne sont pas autorisés.")

    is_exceptional = (
        code_upper == "ABS_EXCEPTIONNELLE"
        or "EXCEPTIONNEL" in code_upper
        or "EXCEPTIONNEL" in cat_upper
        or "EXCEPTIONNEL" in lib_upper
    )

    if not is_exceptional:
        raise ValueError("Seules les demandes d'absence exceptionnelle sont autorisées.")

    existing_rows = cur.execute(
        """
        SELECT p.date_debut, p.date_fin, p.motif
        FROM positions_administratives p
        JOIN types_positions tp ON p.id_type_position = tp.id_type_position
        WHERE p.id_agent = ?
          AND p.statut_global NOT IN ('REFUSE', 'ANNULE')
          AND p.date_debut <= ?
          AND p.date_fin >= ?;
        """,
        (id_agent, date_fin.isoformat(), date_debut.isoformat()),
    ).fetchall()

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


def _get_suppleance_active_pour_suppleant(
    conn: sqlite3.Connection,
    id_suppleant: int,
    today_iso: Optional[str] = None,
) -> Optional[dict]:
    """Retourne la suppléance active aujourd'hui où id_suppleant est désigné suppléant."""
    conn.row_factory = sqlite3.Row
    day_ref = today_iso or date.today().isoformat()
    row = conn.execute(
        """
        SELECT s.id_suppleance,
               s.id_titulaire,
               s.id_suppleant,
               s.date_debut,
               s.date_fin,
               COALESCE(s.deleguer_validation, 1) AS deleguer_validation,
               COALESCE(s.deleguer_planning, 1) AS deleguer_planning,
               t.nom AS titulaire_nom,
               t.prenom AS titulaire_prenom
        FROM suppleances s
        JOIN agents t ON s.id_titulaire = t.id_agent
        WHERE s.id_suppleant = ?
          AND COALESCE(s.actif, 1) = 1
          AND s.date_debut <= ?
          AND s.date_fin >= ?
          AND (
              COALESCE(s.deleguer_validation, 1) = 1
              OR COALESCE(s.deleguer_planning, 1) = 1
          )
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


def _resoudre_acces_et_titulaire(
    conn: sqlite3.Connection,
    agent: dict,
    today_iso: Optional[str] = None,
) -> tuple[int, Optional[dict]]:
    """
    Vérifie l'accès à l'espace Manager et retourne (id_titulaire_effectif, suppleance_en_cours).
    Si l'agent n'a pas un rôle manager/admin mais est suppléant actif aujourd'hui,
    il obtient l'accès sur le périmètre du titulaire qui le supplée.
    """
    role_code = str(agent.get("code_role") or "").upper()
    peut_valider = bool(agent.get("peut_valider"))
    acces_admin = bool(agent.get("acces_admin"))
    is_direct_manager = role_code in ("ADMIN", "MANAGER") or peut_valider or acces_admin

    sup_active = _get_suppleance_active_pour_suppleant(
        conn, int(agent["id_agent"]), today_iso=today_iso
    )

    if not is_direct_manager and not sup_active:
        raise HTTPException(
            status_code=403,
            detail="Accès réservé aux managers, administrateurs ou suppléants actifs.",
        )

    if not is_direct_manager and sup_active:
        return int(sup_active["id_titulaire"]), sup_active

    return int(agent["id_agent"]), None


def _verifier_droit_validation(sup_en_cours: Optional[dict]) -> None:
    if sup_en_cours is not None and not sup_en_cours.get("deleguer_validation", True):
        raise HTTPException(
            status_code=403,
            detail="Votre suppléance active n'autorise pas la validation des demandes.",
        )


def _verifier_droit_planning(sup_en_cours: Optional[dict]) -> None:
    if sup_en_cours is not None and not sup_en_cours.get("deleguer_planning", True):
        raise HTTPException(
            status_code=403,
            detail="Votre suppléance active n'autorise pas la modification du planning.",
        )


def _verifier_acces_admin(agent: dict) -> None:
    role_code = str(agent.get("code_role") or "").upper()
    acces_admin = bool(agent.get("acces_admin"))
    if role_code != "ADMIN" and not acces_admin:
        raise HTTPException(
            status_code=403,
            detail="Accès réservé aux administrateurs.",
        )


def _normaliser_libelle_lieu(raw: Optional[str]) -> str:
    cleaned = " ".join((raw or "").strip().split())
    if not cleaned:
        raise HTTPException(status_code=400, detail="Le libellé du lieu ne peut pas être vide.")
    return cleaned


def _valider_emplacement_local(cur: sqlite3.Cursor, emplacement: Optional[str]) -> Optional[str]:
    if emplacement is None:
        return None
    cleaned = " ".join(emplacement.strip().split())
    if not cleaned:
        return None

    row = cur.execute(
        """
        SELECT libelle
        FROM lieux_autorises
        WHERE COALESCE(actif, 1) = 1
          AND LOWER(TRIM(libelle)) = LOWER(?)
        LIMIT 1;
        """,
        (cleaned,),
    ).fetchone()
    if not row:
        raise HTTPException(
            status_code=400,
            detail=f"Lieu '{cleaned}' non autorisé : sélectionnez une ville de la liste locale.",
        )
    return row["libelle"]


def _ensure_lieux_schema(conn: sqlite3.Connection) -> None:
    cur = conn.cursor()
    cols = {
        r["name"] if isinstance(r, sqlite3.Row) else r[1]
        for r in cur.execute("PRAGMA table_info(positions_administratives);").fetchall()
    }
    if "emplacement" not in cols:
        cur.execute("ALTER TABLE positions_administratives ADD COLUMN emplacement TEXT;")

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


def _log_audit(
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


@app.on_event("startup")
def on_startup_init_lieux():
    with db_manager.connect() as conn:
        conn.row_factory = sqlite3.Row
        _ensure_lieux_schema(conn)


def get_current_agent(as_login: Optional[str] = Query(default=None)) -> dict:
    session_info = session_resolver.resolve(override_login=as_login)
    login = session_info["login_windows"]
    if not login:
        raise HTTPException(status_code=401, detail="Session Windows introuvable.")

    with db_manager.connect() as conn:
        agent = AgentRepository(conn).find_active_by_login(login)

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


@app.get("/")
def serve_home():
    path = HTML_DIR / "index.html"
    if not path.exists():
        raise HTTPException(status_code=404, detail="Fichier index.html introuvable.")
    return FileResponse(path)


@app.get("/dashboard/agent")
def serve_agent_dashboard():
    path = HTML_DIR / "agent" / "agent.html"
    if not path.exists():
        raise HTTPException(status_code=404, detail="Fichier agent.html introuvable.")
    return FileResponse(path)


@app.get("/manager")
@app.get("/dashboard/manager")
def serve_manager_dashboard():
    path = HTML_DIR / "manager" / "manager.html"
    if not path.exists():
        raise HTTPException(status_code=404, detail="Fichier manager.html introuvable.")
    return FileResponse(path)


@app.get("/admin")
@app.get("/dashboard/admin")
def serve_admin_dashboard():
    path = HTML_DIR / "admin" / "admin.html"
    if not path.exists():
        raise HTTPException(status_code=404, detail="Fichier admin.html introuvable.")
    return FileResponse(path)


@app.get("/api/auth/session")
def get_session_and_profile(agent: dict = Depends(get_current_agent)):
    session_info = agent["_session_info"]
    role_code = agent["code_role"]

    with db_manager.connect() as conn:
        sup_en_cours = _get_suppleance_active_pour_suppleant(conn, int(agent["id_agent"]))

    default_route = "/dashboard/agent"
    if role_code == "ADMIN":
        default_route = "/admin"
    elif role_code == "SECRETARIAT":
        default_route = "/secretariat"
    elif role_code == "MANAGER":
        default_route = "/manager"
    elif sup_en_cours is not None:
        default_route = "/manager"

    n1_full_name = (
        f"{agent.get('n1_prenom') or ''} {agent.get('n1_nom') or ''}".strip()
        or None
    )

    return {
        "authenticated": True,
        "auth_mode": session_info["auth_mode"],
        "system_login_windows": session_info["system_login_windows"],
        "default_route": default_route,
        "suppleance_en_cours": sup_en_cours,
        "acces_manager_autorise": (
            role_code in ("ADMIN", "MANAGER")
            or bool(agent.get("peut_valider"))
            or bool(agent.get("acces_admin"))
            or sup_en_cours is not None
        ),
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


@app.get("/api/agent/dashboard")
def get_agent_dashboard(
    month: Optional[str] = Query(default=None, description="Format YYYY-MM"),
    agent: dict = Depends(get_current_agent),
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

        sup_en_cours = _get_suppleance_active_pour_suppleant(conn, int(agent["id_agent"]))

        types_positions = [
            dict(r)
            for r in cur.execute(
                """
                SELECT id_type_position, code_type, libelle, categorie, couleur_hex,
                       compte_rationnaire, necessite_validation, id_workflow_defaut
                FROM types_positions
                WHERE actif = 1
                  AND UPPER(code_type) NOT LIKE '%CONGE%'
                  AND UPPER(code_type) NOT LIKE '%RTT%'
                  AND UPPER(code_type) NOT LIKE '%A REVOIR%'
                  AND UPPER(code_type) NOT LIKE '%A_REVOIR%'
                  AND UPPER(COALESCE(categorie, '')) NOT LIKE '%CONGE%'
                  AND UPPER(COALESCE(categorie, '')) NOT LIKE '%RTT%'
                  AND UPPER(COALESCE(categorie, '')) NOT LIKE '%A REVOIR%'
                  AND UPPER(COALESCE(categorie, '')) NOT LIKE '%A_REVOIR%'
                  AND UPPER(libelle) NOT LIKE '%À REVOIR%'
                  AND UPPER(libelle) NOT LIKE '%A REVOIR%'
                ORDER BY id_type_position;
                """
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
                       tp.couleur_hex,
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
                       tp.code_type,
                       tp.libelle,
                       tp.categorie,
                       tp.couleur_hex,
                       p.date_debut,
                       p.date_fin,
                       p.statut_global,
                       p.motif
                FROM positions_administratives p
                JOIN types_positions tp ON p.id_type_position = tp.id_type_position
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
                ORDER BY p.date_debut;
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
                       tp.couleur_hex,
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
        "suppleance_en_cours": sup_en_cours,
        "types_positions": types_positions,
        "positions": positions,
        "absence_requests": absence_requests,
        "planning": planning_rows,
    }


@app.post("/api/positions", status_code=201)
def create_position(
    payload: PositionCreateRequest,
    agent: dict = Depends(get_current_agent),
):
    with db_manager.connect() as conn:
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


@app.patch("/api/agent/settings/colors")
def update_position_colors(
    payload: PositionColorUpdateRequest,
    agent: dict = Depends(get_current_agent),
):
    with db_manager.connect() as conn:
        conn.row_factory = sqlite3.Row
        cur = conn.cursor()
        row = cur.execute(
            "SELECT id_type_position FROM types_positions WHERE id_type_position = ? AND actif = 1;",
            (payload.id_type_position,),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Type de position introuvable.")

        cur.execute(
            "UPDATE types_positions SET couleur_hex = ? WHERE id_type_position = ?;",
            (payload.couleur_hex.upper(), payload.id_type_position),
        )
        conn.commit()

        updated_types = [
            dict(r)
            for r in cur.execute(
                """
                SELECT id_type_position, code_type, libelle, categorie, couleur_hex,
                       compte_rationnaire, necessite_validation, id_workflow_defaut
                FROM types_positions
                WHERE actif = 1
                ORDER BY id_type_position;
                """
            ).fetchall()
        ]

    return {"updated": True, "types_positions": updated_types}


@app.get("/api/agent/repas")
def get_agent_meal_exclusions(
    month: Optional[str] = Query(default=None, description="Format YYYY-MM"),
    agent: dict = Depends(get_current_agent),
):
    today = date.today()
    if month:
        year, m = map(int, month.split("-"))
    else:
        year, m = today.year, today.month

    prefix = f"{year:04d}-{m:02d}-"
    with db_manager.connect() as conn:
        conn.row_factory = sqlite3.Row
        _ensure_lieux_schema(conn)
        rows = conn.execute(
            """
            SELECT date_jour, motif, date_maj
            FROM repas_exclusions
            WHERE id_agent = ?
              AND date_jour LIKE ?
            ORDER BY date_jour ASC;
            """,
            (agent["id_agent"], f"{prefix}%"),
        ).fetchall()
    return {"month": f"{year:04d}-{m:02d}", "exclusions": [dict(r) for r in rows]}


@app.post("/api/agent/repas/non-mangeant")
def set_agent_meal_exclusion(
    payload: AgentMealExclusionRequest,
    agent: dict = Depends(get_current_agent),
):
    day_str = payload.date_jour.isoformat()
    with db_manager.connect() as conn:
        _ensure_lieux_schema(conn)
        cur = conn.cursor()
        if payload.non_mangeant:
            cur.execute(
                """
                INSERT INTO repas_exclusions (id_agent, date_jour, motif, date_maj)
                VALUES (?, ?, ?, CURRENT_TIMESTAMP)
                ON CONFLICT(id_agent, date_jour) DO UPDATE SET
                    motif = excluded.motif,
                    date_maj = CURRENT_TIMESTAMP;
                """,
                (agent["id_agent"], day_str, (payload.motif or "").strip() or None),
            )
        else:
            cur.execute(
                "DELETE FROM repas_exclusions WHERE id_agent = ? AND date_jour = ?;",
                (agent["id_agent"], day_str),
            )
        conn.commit()

    return {
        "updated": True,
        "date_jour": day_str,
        "non_mangeant": payload.non_mangeant,
    }


def _est_mangeant(
    code_type: str,
    libelle: str,
    emplacement: Optional[str],
    base_keywords: tuple[str, ...] = ("ANGERS", "BASE"),
) -> bool:
    code_u = (code_type or "").strip().upper()
    emp_u = (emplacement or "").strip().upper()

    # Présent au poste -> mangeant
    if code_u == "PRESENT":
        return True

    # Stage -> mangeant uniquement s'il est à la base (Angers)
    if code_u == "STAGE":
        if not emp_u:
            return False
        return any(kw in emp_u for kw in base_keywords)

    # MISSION, ABS_EXCEP ou toute autre position -> non mangeant
    return False


@app.get("/api/manager/dashboard")
def get_manager_dashboard(
    start_date: Optional[str] = Query(default=None, description="Format YYYY-MM-DD"),
    agent: dict = Depends(get_current_agent),
):
    today_dt = date.today()
    today_iso = today_dt.isoformat()

    try:
        ref_day = date.fromisoformat(start_date) if start_date else today_dt
    except ValueError:
        ref_day = today_dt

    # Recale sur le lundi (weekday() == 0) de la semaine de référence
    monday = ref_day - timedelta(days=ref_day.weekday())
    days_list = [(monday + timedelta(days=i)).isoformat() for i in range(7)]
    window_start = days_list[0]
    window_end = days_list[-1]

    with db_manager.connect() as conn:
        id_titulaire_effectif, sup_en_cours = _resoudre_acces_et_titulaire(
            conn, agent, today_iso=today_iso
        )
        conn.row_factory = sqlite3.Row
        _ensure_lieux_schema(conn)
        cur = conn.cursor()

        team_rows = cur.execute(
            """
            SELECT a.id_agent, a.matricule, a.login_windows, a.nom, a.prenom,
                   a.id_service, a.id_responsable_n1,
                   COALESCE(r.code_role, 'AGENT') AS code_role
            FROM agents a
            LEFT JOIN roles r ON a.id_role = r.id_role
            WHERE COALESCE(a.actif, 1) = 1
              AND a.id_responsable_n1 = ?
            ORDER BY a.nom, a.prenom;
            """,
            (id_titulaire_effectif,),
        ).fetchall()

        team_members = [dict(r) for r in team_rows]
        team_ids = [m["id_agent"] for m in team_members]

        suppleants_rows = cur.execute(
            """
            SELECT a.id_agent, a.nom, a.prenom, COALESCE(r.code_role, 'AGENT') AS code_role
            FROM agents a
            LEFT JOIN roles r ON a.id_role = r.id_role
            WHERE COALESCE(a.actif, 1) = 1
              AND a.id_agent != ?
            ORDER BY a.nom, a.prenom;
            """,
            (id_titulaire_effectif,),
        ).fetchall()
        suppleants = [dict(r) for r in suppleants_rows]

        types_positions = [
            dict(r)
            for r in cur.execute(
                """
                SELECT id_type_position, code_type, libelle, categorie, couleur_hex
                FROM types_positions
                WHERE COALESCE(actif, 1) = 1
                ORDER BY id_type_position;
                """
            ).fetchall()
        ]

        lieux = [
            dict(r)
            for r in cur.execute(
                """
                SELECT id_lieu, libelle, COALESCE(actif, 1) AS actif
                FROM lieux_autorises
                WHERE COALESCE(actif, 1) = 1
                ORDER BY LOWER(libelle), id_lieu;
                """
            ).fetchall()
        ]

        planning_entries = []
        pending_requests = []
        present_today_ids = set()

        if team_ids:
            placeholders = ",".join("?" for _ in team_ids)

            p_rows = cur.execute(
                f"""
                SELECT p.id_position, p.id_agent, p.id_type_position,
                       tp.code_type, tp.libelle AS type_libelle, tp.categorie, tp.couleur_hex,
                       p.date_debut, p.date_fin, p.emplacement, p.motif, p.statut_global
                FROM positions_administratives p
                JOIN types_positions tp ON p.id_type_position = tp.id_type_position
                WHERE p.id_agent IN ({placeholders})
                  AND p.date_debut <= ?
                  AND p.date_fin >= ?
                  AND UPPER(TRIM(COALESCE(p.statut_global, ''))) NOT IN ('REFUSE', 'ANNULE')
                ORDER BY p.date_debut, p.id_position;
                """,
                (*team_ids, window_end, window_start),
            ).fetchall()
            planning_entries = [dict(r) for r in p_rows]

            today_rows = cur.execute(
                f"""
                SELECT p.id_agent, tp.code_type, tp.libelle
                FROM positions_administratives p
                JOIN types_positions tp ON p.id_type_position = tp.id_type_position
                WHERE p.id_agent IN ({placeholders})
                  AND p.date_debut <= ?
                  AND p.date_fin >= ?
                  AND UPPER(TRIM(COALESCE(p.statut_global, ''))) NOT IN ('REFUSE', 'ANNULE')
                ORDER BY p.date_debut ASC, p.id_position ASC;
                """,
                (*team_ids, today_iso, today_iso),
            ).fetchall()

            last_pos_by_agent = {}
            for r in today_rows:
                last_pos_by_agent[r["id_agent"]] = r

            for aid, r in last_pos_by_agent.items():
                code_u = (r["code_type"] or "").strip().upper()
                if code_u == "PRESENT":
                    present_today_ids.add(aid)

            req_rows = cur.execute(
                f"""
                SELECT p.id_position, p.id_agent, a.nom, a.prenom,
                       tp.code_type, tp.libelle AS type_libelle,
                       p.date_debut, p.date_fin, p.emplacement, p.motif, p.statut_global
                FROM positions_administratives p
                JOIN agents a ON p.id_agent = a.id_agent
                JOIN types_positions tp ON p.id_type_position = tp.id_type_position
                WHERE p.id_agent IN ({placeholders})
                  AND UPPER(TRIM(COALESCE(p.statut_global, ''))) = 'EN_ATTENTE'
                ORDER BY p.date_debut ASC, p.id_position DESC;
                """,
                tuple(team_ids),
            ).fetchall()
            pending_requests = [dict(r) for r in req_rows]

        sup_row = cur.execute(
            """
            SELECT s.id_suppleance,
                   s.id_titulaire,
                   s.id_suppleant,
                   s.date_debut,
                   s.date_fin,
                   s.deleguer_validation,
                   s.deleguer_planning,
                   a.nom    AS suppleant_nom,
                   a.prenom AS suppleant_prenom
            FROM suppleances s
            JOIN agents a ON s.id_suppleant = a.id_agent
            WHERE s.id_titulaire = ?
              AND COALESCE(s.actif, 1) = 1
              AND s.date_debut <= ?
              AND s.date_fin >= ?
            ORDER BY s.id_suppleance DESC
            LIMIT 1;
            """,
            (id_titulaire_effectif, today_iso, today_iso),
        ).fetchone()

        active_delegation = None
        if sup_row:
            s_dict = dict(sup_row)
            s_dict["suppleant_nom_complet"] = (
                f"{s_dict.get('suppleant_prenom') or ''} {s_dict.get('suppleant_nom') or ''}".strip()
            )
            active_delegation = s_dict

        total_team = len(team_members)
        present_today = len(present_today_ids)

        # --- Restauration Collective : Prévisionnel Semaine S+1 (Lundi -> Vendredi) ---
        next_monday = today_dt + timedelta(days=(7 - today_dt.weekday()))
        jours_fr = ["Lundi", "Mardi", "Mercredi", "Jeudi", "Vendredi"]
        rationnaire_s1 = []

        for idx, nom_jour in enumerate(jours_fr):
            day_dt = next_monday + timedelta(days=idx)
            day_str = day_dt.isoformat()
            nb_mangeants = 0

            if team_ids:
                placeholders = ",".join("?" for _ in team_ids)
                day_pos_rows = cur.execute(
                    f"""
                    SELECT p.id_agent,
                           tp.code_type,
                           tp.libelle,
                           p.emplacement
                    FROM positions_administratives p
                    JOIN types_positions tp ON p.id_type_position = tp.id_type_position
                    WHERE p.id_agent IN ({placeholders})
                      AND p.date_debut <= ?
                      AND p.date_fin >= ?
                      AND UPPER(TRIM(COALESCE(p.statut_global, ''))) NOT IN ('REFUSE', 'ANNULE')
                    ORDER BY p.date_debut ASC, p.id_position ASC;
                    """,
                    (*team_ids, day_str, day_str),
                ).fetchall()

                excluded_rows = cur.execute(
                    f"""
                    SELECT id_agent
                    FROM repas_exclusions
                    WHERE id_agent IN ({placeholders})
                      AND date_jour = ?;
                    """,
                    (*team_ids, day_str),
                ).fetchall()
                excluded_ids = {int(r["id_agent"]) for r in excluded_rows}

                last_by_agent = {}
                for r in day_pos_rows:
                    last_by_agent[int(r["id_agent"])] = r

                for aid, r in last_by_agent.items():
                    if aid in excluded_ids:
                        continue
                    emp_val = r["emplacement"] if "emplacement" in r.keys() else None
                    if _est_mangeant(r["code_type"], r["libelle"], emp_val):
                        nb_mangeants += 1

            taux_presence = (
                round((nb_mangeants / total_team) * 100)
                if total_team > 0
                else 0
            )

            rationnaire_s1.append(
                {
                    "jour": nom_jour,
                    "date": day_str,
                    "effectif_total": total_team,
                    "taux_presence": taux_presence,
                    "repas_prevus": nb_mangeants,
                }
            )

    return {
        "id_titulaire_effectif": id_titulaire_effectif,
        "suppleance_en_cours": sup_en_cours,
        "kpis": {
            "presents_aujourd_hui": present_today,
            "total_equipe": total_team,
            "demandes_en_attente": len(pending_requests),
            "suppleance_active": active_delegation,
        },
        "days": days_list,
        "team_members": team_members,
        "suppleants": suppleants,
        "types_positions": types_positions,
        "lieux": lieux,
        "planning": planning_entries,
        "pending_requests": pending_requests,
        "rationnaire_s1": rationnaire_s1,
    }


@app.post("/api/manager/requests/{id_position}/decision")
def decide_manager_request(
    id_position: int,
    payload: ManagerDecisionRequest,
    agent: dict = Depends(get_current_agent),
):
    with db_manager.connect() as conn:
        _, sup_en_cours = _resoudre_acces_et_titulaire(conn, agent)
        _verifier_droit_validation(sup_en_cours)

        conn.row_factory = sqlite3.Row
        cur = conn.cursor()

        pos = cur.execute(
            """
            SELECT id_position, id_agent, statut_global, motif, etape_courante
            FROM positions_administratives
            WHERE id_position = ?;
            """,
            (id_position,),
        ).fetchone()
        if not pos:
            raise HTTPException(status_code=404, detail="Demande introuvable.")

        if payload.action == "VALIDER":
            new_status = "VALIDE"
            new_motif = pos["motif"]
            audit_type = "VALIDATION_N1"
        elif payload.action == "REFUSER":
            new_status = "REFUSE"
            new_motif = pos["motif"]
            audit_type = "REFUS"
        else:
            new_status = "A_REVOIR"
            tag = f"[Délégué à #{payload.id_suppleant}]" if payload.id_suppleant else "[Délégué]"
            base_m = (pos["motif"] or "").strip()
            new_motif = f"{base_m} {tag}".strip() if tag not in base_m else base_m
            audit_type = "A_REVOIR"

        cur.execute(
            """
            UPDATE positions_administratives
            SET statut_global = ?, motif = ?, date_derniere_modif = CURRENT_TIMESTAMP
            WHERE id_position = ?;
            """,
            (new_status, new_motif, id_position),
        )
        cur.execute(
            """
            UPDATE validations_suivi
            SET statut_etape = ?,
                id_valideur_effectif = ?,
                commentaire = ?,
                date_decision = CURRENT_TIMESTAMP
            WHERE id_position = ? AND ordre_etape = COALESCE(?, 1);
            """,
            (
                "VALIDE" if payload.action == "VALIDER" else ("REFUSE" if payload.action == "REFUSER" else "A_REVOIR"),
                agent["id_agent"],
                payload.commentaire,
                id_position,
                pos["etape_courante"],
            ),
        )
        _log_audit(
            cur,
            id_auteur=agent["id_agent"],
            type_action=audit_type,
            cible_table="positions_administratives",
            id_enregistrement_cible=id_position,
            anciennes_valeurs={"statut_global": pos["statut_global"], "motif": pos["motif"]},
            nouvelles_valeurs={"statut_global": new_status, "motif": new_motif},
            details=f"suppleant={payload.id_suppleant}, commentaire={payload.commentaire or ''}",
        )
        conn.commit()

    return {"updated": True, "id_position": id_position, "statut_global": new_status}


@app.patch("/api/manager/planning/position")
def update_manager_position(
    payload: ManagerPositionUpdateRequest,
    agent: dict = Depends(get_current_agent),
):
    with db_manager.connect() as conn:
        _, sup_en_cours = _resoudre_acces_et_titulaire(conn, agent)
        _verifier_droit_planning(sup_en_cours)

        conn.row_factory = sqlite3.Row
        _ensure_lieux_schema(conn)
        cur = conn.cursor()

        row = cur.execute(
            "SELECT * FROM positions_administratives WHERE id_position = ?;",
            (payload.id_position,),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Position introuvable.")

        id_type_pos = row["id_type_position"]
        effective_code = ""
        if payload.code_type:
            tp_row = cur.execute(
                "SELECT id_type_position, code_type FROM types_positions WHERE UPPER(code_type) = UPPER(?);",
                (payload.code_type.strip(),),
            ).fetchone()
            if not tp_row:
                raise HTTPException(status_code=400, detail="Type de position inconnu.")
            id_type_pos = tp_row["id_type_position"]
            effective_code = (tp_row["code_type"] or "").strip().upper()
        else:
            tp_curr = cur.execute(
                "SELECT code_type FROM types_positions WHERE id_type_position = ?;",
                (id_type_pos,),
            ).fetchone()
            effective_code = (tp_curr["code_type"] or "").strip().upper() if tp_curr else ""

        new_start = payload.date_debut.isoformat() if payload.date_debut else row["date_debut"]
        new_end = payload.date_fin.isoformat() if payload.date_fin else row["date_fin"]
        new_motif = payload.motif if payload.motif is not None else row["motif"]
        new_agent = payload.nouvel_agent_id if payload.nouvel_agent_id else row["id_agent"]

        existing_emp = row["emplacement"] if "emplacement" in row.keys() else None
        if payload.emplacement is not None:
            new_emplacement = _valider_emplacement_local(cur, payload.emplacement)
        elif effective_code in ("MISSION", "STAGE"):
            new_emplacement = existing_emp
        else:
            new_emplacement = None

        cur.execute(
            """
            UPDATE positions_administratives
            SET id_agent = ?,
                id_type_position = ?,
                date_debut = ?,
                date_fin = ?,
                emplacement = ?,
                motif = ?,
                saisi_par = ?,
                date_derniere_modif = CURRENT_TIMESTAMP
            WHERE id_position = ?;
            """,
            (
                new_agent,
                id_type_pos,
                new_start,
                new_end,
                new_emplacement,
                new_motif,
                agent["id_agent"],
                payload.id_position,
            ),
        )
        _log_audit(
            cur,
            id_auteur=agent["id_agent"],
            type_action="MODIF_PLANNING",
            cible_table="positions_administratives",
            id_enregistrement_cible=payload.id_position,
            anciennes_valeurs={
                "id_agent": row["id_agent"],
                "id_type_position": row["id_type_position"],
                "date_debut": row["date_debut"],
                "date_fin": row["date_fin"],
                "emplacement": existing_emp,
                "motif": row["motif"],
            },
            nouvelles_valeurs={
                "id_agent": new_agent,
                "id_type_position": id_type_pos,
                "date_debut": new_start,
                "date_fin": new_end,
                "emplacement": new_emplacement,
                "motif": new_motif,
            },
            details=f"agent={new_agent}, type={id_type_pos}, {new_start}..{new_end}, lieu={new_emplacement or '-'}",
        )
        conn.commit()

    return {"updated": True, "id_position": payload.id_position}


@app.delete("/api/manager/planning/position/{id_position}")
def delete_manager_position(
    id_position: int,
    agent: dict = Depends(get_current_agent),
):
    with db_manager.connect() as conn:
        _, sup_en_cours = _resoudre_acces_et_titulaire(conn, agent)
        _verifier_droit_planning(sup_en_cours)

        conn.row_factory = sqlite3.Row
        cur = conn.cursor()

        existing = cur.execute(
            "SELECT * FROM positions_administratives WHERE id_position = ?;",
            (id_position,),
        ).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="Position introuvable.")

        cur.execute("DELETE FROM positions_administratives WHERE id_position = ?;", (id_position,))
        _log_audit(
            cur,
            id_auteur=agent["id_agent"],
            type_action="MODIF_PLANNING",
            cible_table="positions_administratives",
            id_enregistrement_cible=id_position,
            anciennes_valeurs=dict(existing),
            nouvelles_valeurs=None,
            details="Suppression de position administrative",
        )
        conn.commit()

    return {"deleted": True, "id_position": id_position}


@app.post("/api/manager/planning/bulk")
def apply_manager_bulk_planning(
    payload: ManagerBulkPlanningRequest,
    agent: dict = Depends(get_current_agent),
):
    chosen_code = payload.code_type.strip().upper()
    if chosen_code not in ("PRESENT", "MISSION", "STAGE"):
        raise HTTPException(
            status_code=400,
            detail="Position non autorisée (uniquement Présent au poste, Mission extérieure ou Stage).",
        )

    d_start = (payload.date_debut or date.today()).isoformat()
    d_end = (payload.date_fin or date.fromisoformat(d_start)).isoformat()

    with db_manager.connect() as conn:
        id_titulaire_effectif, sup_en_cours = _resoudre_acces_et_titulaire(conn, agent)
        _verifier_droit_planning(sup_en_cours)

        conn.row_factory = sqlite3.Row
        _ensure_lieux_schema(conn)
        cur = conn.cursor()

        emplacement_val = (
            _valider_emplacement_local(cur, payload.emplacement)
            if chosen_code in ("MISSION", "STAGE")
            else None
        )

        if payload.id_agents:
            agent_ids = payload.id_agents
        else:
            agent_ids = [
                r["id_agent"]
                for r in cur.execute(
                    "SELECT id_agent FROM agents WHERE COALESCE(actif, 1) = 1 AND id_responsable_n1 = ?;",
                    (id_titulaire_effectif,),
                ).fetchall()
            ]

        if not agent_ids:
            raise HTTPException(status_code=400, detail="Aucun agent rattaché à ce responsable.")

        tp_row = cur.execute(
            "SELECT id_type_position FROM types_positions WHERE UPPER(code_type) = ?;",
            (chosen_code,),
        ).fetchone()
        if not tp_row:
            raise HTTPException(status_code=404, detail=f"Type de position '{chosen_code}' introuvable en base.")

        id_tp = tp_row["id_type_position"]
        prev_day = (date.fromisoformat(d_start) - timedelta(days=1)).isoformat()
        count_created = 0
        for aid in agent_ids:
            cur.execute(
                """
                DELETE FROM positions_administratives
                WHERE id_agent = ?
                  AND date_debut >= ?
                  AND date_fin <= ?
                  AND UPPER(TRIM(COALESCE(statut_global, ''))) = 'VALIDE';
                """,
                (aid, d_start, d_end),
            )
            cur.execute(
                """
                UPDATE positions_administratives
                SET date_fin = ?, date_derniere_modif = CURRENT_TIMESTAMP
                WHERE id_agent = ?
                  AND date_debut < ?
                  AND date_fin >= ?
                  AND UPPER(TRIM(COALESCE(statut_global, ''))) = 'VALIDE';
                """,
                (prev_day, aid, d_start, d_start),
            )
            cur.execute(
                """
                INSERT INTO positions_administratives (
                    id_agent, id_type_position, date_debut, demi_journee_debut,
                    date_fin, demi_journee_fin, emplacement, motif, statut_global, etape_courante, saisi_par
                )
                VALUES (?, ?, ?, 'MATIN', ?, 'APRES_MIDI', ?, 'Mise à jour rapide Manager N+1', 'VALIDE', 1, ?);
                """,
                (aid, id_tp, d_start, d_end, emplacement_val, agent["id_agent"]),
            )
            count_created += 1

        _log_audit(
            cur,
            id_auteur=agent["id_agent"],
            type_action="MODIF_PLANNING",
            cible_table="positions_administratives",
            id_enregistrement_cible=None,
            anciennes_valeurs=None,
            nouvelles_valeurs={
                "id_type_position": id_tp,
                "date_debut": d_start,
                "date_fin": d_end,
                "emplacement": emplacement_val,
                "agents": agent_ids,
            },
            details=f"code={chosen_code}, agents={len(agent_ids)}, {d_start}..{d_end}, lieu={emplacement_val or '-'}",
        )
        conn.commit()

    return {"updated": True, "count": count_created}


@app.post("/api/manager/delegation")
def create_manager_delegation(
    payload: ManagerDelegationRequest,
    agent: dict = Depends(get_current_agent),
):
    if payload.date_fin < payload.date_debut:
        raise HTTPException(status_code=400, detail="La date de fin doit être supérieure ou égale à la date de début.")

    with db_manager.connect() as conn:
        id_titulaire_effectif, sup_en_cours = _resoudre_acces_et_titulaire(conn, agent)
        if sup_en_cours is not None:
            raise HTTPException(
                status_code=403,
                detail="Un suppléant ne peut pas redéléguer la suppléance.",
            )

        conn.row_factory = sqlite3.Row
        cur = conn.cursor()

        sup = cur.execute(
            "SELECT id_agent, nom, prenom FROM agents WHERE id_agent = ?;",
            (payload.id_suppleant,),
        ).fetchone()
        if not sup:
            raise HTTPException(status_code=404, detail="Suppléant introuvable.")

        cur.execute("UPDATE suppleances SET actif = 0 WHERE id_titulaire = ?;", (id_titulaire_effectif,))
        cur.execute(
            """
            INSERT INTO suppleances (
                id_titulaire, id_suppleant, date_debut, date_fin,
                deleguer_validation, deleguer_planning, actif
            )
            VALUES (?, ?, ?, ?, ?, ?, 1);
            """,
            (
                id_titulaire_effectif,
                payload.id_suppleant,
                payload.date_debut.isoformat(),
                payload.date_fin.isoformat(),
                1 if payload.deleguer_droits else 0,
                1 if payload.deleguer_droits else 0,
            ),
        )
        _log_audit(
            cur,
            id_auteur=agent["id_agent"],
            type_action="MODIF_PLANNING",
            cible_table="suppleances",
            id_enregistrement_cible=payload.id_suppleant,
            anciennes_valeurs=None,
            nouvelles_valeurs={
                "id_titulaire": id_titulaire_effectif,
                "id_suppleant": payload.id_suppleant,
                "date_debut": payload.date_debut.isoformat(),
                "date_fin": payload.date_fin.isoformat(),
                "deleguer_droits": payload.deleguer_droits,
            },
            details=f"Suppléance activée pour #{payload.id_suppleant} ({payload.date_debut}..{payload.date_fin})",
        )
        conn.commit()

    return {
        "activated": True,
        "suppleant_nom_complet": f"{sup['prenom'] or ''} {sup['nom'] or ''}".strip(),
        "date_debut": payload.date_debut.isoformat(),
        "date_fin": payload.date_fin.isoformat(),
        "deleguer_droits": payload.deleguer_droits,
    }


@app.get("/api/admin/lieux")
def list_admin_lieux(
    include_inactive: bool = Query(default=True),
    agent: dict = Depends(get_current_agent),
):
    with db_manager.connect() as conn:
        conn.row_factory = sqlite3.Row
        _ensure_lieux_schema(conn)
        sql = "SELECT id_lieu, libelle, COALESCE(actif, 1) AS actif FROM lieux_autorises"
        if not include_inactive:
            sql += " WHERE COALESCE(actif, 1) = 1"
        sql += " ORDER BY LOWER(libelle), id_lieu;"
        rows = [dict(r) for r in conn.execute(sql).fetchall()]
    return {"lieux": rows}


@app.post("/api/admin/lieux", status_code=201)
def create_admin_lieu(
    payload: AdminLieuCreateRequest,
    agent: dict = Depends(get_current_agent),
):
    with db_manager.connect() as conn:
        _verifier_acces_admin(agent)
        conn.row_factory = sqlite3.Row
        _ensure_lieux_schema(conn)
        cur = conn.cursor()

        libelle = _normaliser_libelle_lieu(payload.libelle)
        existing = cur.execute(
            "SELECT id_lieu, libelle, actif FROM lieux_autorises WHERE LOWER(TRIM(libelle)) = LOWER(?);",
            (libelle,),
        ).fetchone()

        if existing:
            if not existing["actif"]:
                cur.execute(
                    "UPDATE lieux_autorises SET libelle = ?, actif = 1 WHERE id_lieu = ?;",
                    (libelle, existing["id_lieu"]),
                )
                _log_audit(
                    cur,
                    id_auteur=agent["id_agent"],
                    type_action="MODIF_PARAMETRAGE",
                    cible_table="lieux_autorises",
                    id_enregistrement_cible=existing["id_lieu"],
                    anciennes_valeurs=dict(existing),
                    nouvelles_valeurs={"libelle": libelle, "actif": 1},
                    details=f"Réactivation et mise à jour du lieu '{libelle}'",
                )
                conn.commit()
                return {"id_lieu": existing["id_lieu"], "libelle": libelle, "actif": 1, "reactivated": True}
            raise HTTPException(status_code=409, detail="Ce lieu existe déjà dans la liste.")

        cur.execute(
            "INSERT INTO lieux_autorises (libelle, actif) VALUES (?, 1);",
            (libelle,),
        )
        new_id = cur.lastrowid
        _log_audit(
            cur,
            id_auteur=agent["id_agent"],
            type_action="CREATION_PARAMETRAGE",
            cible_table="lieux_autorises",
            id_enregistrement_cible=new_id,
            anciennes_valeurs=None,
            nouvelles_valeurs={"libelle": libelle, "actif": 1},
            details=f"Ajout du lieu autorisé '{libelle}'",
        )
        conn.commit()

    return {"id_lieu": new_id, "libelle": libelle, "actif": 1}


@app.patch("/api/admin/lieux/{id_lieu}")
def update_admin_lieu(
    id_lieu: int,
    payload: AdminLieuUpdateRequest,
    agent: dict = Depends(get_current_agent),
):
    with db_manager.connect() as conn:
        _verifier_acces_admin(agent)
        conn.row_factory = sqlite3.Row
        _ensure_lieux_schema(conn)
        cur = conn.cursor()

        row = cur.execute(
            "SELECT id_lieu, libelle, COALESCE(actif, 1) AS actif FROM lieux_autorises WHERE id_lieu = ?;",
            (id_lieu,),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Lieu introuvable.")

        new_libelle = _normaliser_libelle_lieu(payload.libelle) if payload.libelle is not None else row["libelle"]
        new_actif = int(bool(payload.actif)) if payload.actif is not None else int(row["actif"])

        conflict = cur.execute(
            "SELECT id_lieu FROM lieux_autorises WHERE LOWER(TRIM(libelle)) = LOWER(?) AND id_lieu != ?;",
            (new_libelle, id_lieu),
        ).fetchone()
        if conflict:
            raise HTTPException(status_code=409, detail="Un autre lieu porte déjà ce libellé.")

        cur.execute(
            "UPDATE lieux_autorises SET libelle = ?, actif = ? WHERE id_lieu = ?;",
            (new_libelle, new_actif, id_lieu),
        )

        updated_positions = 0
        if payload.update_positions and new_libelle != row["libelle"]:
            upd = cur.execute(
                """
                UPDATE positions_administratives
                SET emplacement = ?, date_derniere_modif = CURRENT_TIMESTAMP
                WHERE LOWER(TRIM(COALESCE(emplacement, ''))) = LOWER(?);
                """,
                (new_libelle, row["libelle"]),
            )
            updated_positions = upd.rowcount or 0

        _log_audit(
            cur,
            id_auteur=agent["id_agent"],
            type_action="MODIF_PARAMETRAGE",
            cible_table="lieux_autorises",
            id_enregistrement_cible=id_lieu,
            anciennes_valeurs={"libelle": row["libelle"], "actif": row["actif"]},
            nouvelles_valeurs={
                "libelle": new_libelle,
                "actif": new_actif,
                "positions_mises_a_jour": updated_positions,
            },
            details=f"Correction/MAJ lieu #{id_lieu}: '{row['libelle']}' -> '{new_libelle}' (actif={new_actif})",
        )
        conn.commit()

    return {
        "updated": True,
        "id_lieu": id_lieu,
        "libelle": new_libelle,
        "actif": bool(new_actif),
        "positions_mises_a_jour": updated_positions,
    }


@app.delete("/api/admin/lieux/{id_lieu}")
def delete_admin_lieu(
    id_lieu: int,
    agent: dict = Depends(get_current_agent),
):
    with db_manager.connect() as conn:
        _verifier_acces_admin(agent)
        conn.row_factory = sqlite3.Row
        _ensure_lieux_schema(conn)
        cur = conn.cursor()

        row = cur.execute(
            "SELECT id_lieu, libelle, COALESCE(actif, 1) AS actif FROM lieux_autorises WHERE id_lieu = ?;",
            (id_lieu,),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Lieu introuvable.")

        used_row = cur.execute(
            """
            SELECT COUNT(*) AS cnt
            FROM positions_administratives
            WHERE LOWER(TRIM(COALESCE(emplacement, ''))) = LOWER(?);
            """,
            (row["libelle"],),
        ).fetchone()
        used_count = used_row["cnt"] if used_row else 0

        if used_count > 0:
            cur.execute("UPDATE lieux_autorises SET actif = 0 WHERE id_lieu = ?;", (id_lieu,))
            mode = "desactivated"
        else:
            cur.execute("DELETE FROM lieux_autorises WHERE id_lieu = ?;", (id_lieu,))
            mode = "deleted"

        _log_audit(
            cur,
            id_auteur=agent["id_agent"],
            type_action="MODIF_PARAMETRAGE",
            cible_table="lieux_autorises",
            id_enregistrement_cible=id_lieu,
            anciennes_valeurs=dict(row),
            nouvelles_valeurs={"mode": mode, "positions_liees": used_count},
            details=f"{mode} lieu '{row['libelle']}' (utilisé {used_count} fois)",
        )
        conn.commit()

    return {"ok": True, "mode": mode, "id_lieu": id_lieu}


@app.post("/api/admin/agents/import-csv")
async def import_agents_csv(
    file: UploadFile = File(...),
    agent: dict = Depends(get_current_agent),
):
    if not file.filename or not file.filename.lower().endswith(".csv"):
        raise HTTPException(status_code=400, detail="Veuillez sélectionner un fichier .csv.")

    raw_bytes = await file.read()
    if not raw_bytes:
        raise HTTPException(status_code=400, detail="Le fichier CSV est vide.")

    text = raw_bytes.decode("utf-8-sig", errors="replace")
    first_line = text.splitlines()[0] if text.splitlines() else ""
    delimiter = ";" if first_line.count(";") >= first_line.count(",") else ","

    reader = csv.DictReader(io.StringIO(text), delimiter=delimiter)
    if not reader.fieldnames:
        raise HTTPException(status_code=400, detail="En-têtes CSV introuvables.")

    created = 0
    updated = 0
    errors: list[str] = []
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    with db_manager.connect() as conn:
        _verifier_acces_admin(agent)
        conn.row_factory = sqlite3.Row
        cur = conn.cursor()

        roles_map: dict[str, int] = {}
        valid_role_ids: set[int] = set()
        for r in cur.execute("SELECT id_role, code_role, libelle FROM roles").fetchall():
            rid = int(r["id_role"])
            valid_role_ids.add(rid)
            if r["code_role"]:
                roles_map[_norm_key(r["code_role"])] = rid
            if r["libelle"]:
                roles_map[_norm_key(r["libelle"])] = rid

        default_role_id = roles_map.get("agent") or (next(iter(valid_role_ids)) if valid_role_ids else None)

        services_map: dict[str, int] = {}
        valid_service_ids: set[int] = set()
        for s in cur.execute("SELECT id_service, code_section FROM services").fetchall():
            sid = int(s["id_service"])
            valid_service_ids.add(sid)
            if s["code_section"]:
                services_map[_norm_key(s["code_section"])] = sid

        all_agents = cur.execute(
            "SELECT id_agent, matricule, login_windows, nom, prenom FROM agents"
        ).fetchall()
        n1_map: dict[str, int] = {}
        valid_agent_ids: set[int] = set()
        for ag in all_agents:
            aid = int(ag["id_agent"])
            valid_agent_ids.add(aid)
            if ag["login_windows"]:
                n1_map[_norm_key(ag["login_windows"])] = aid
            if ag["matricule"]:
                n1_map[_norm_key(ag["matricule"])] = aid
            np = _norm_key(f"{ag['nom'] or ''} {ag['prenom'] or ''}")
            pn = _norm_key(f"{ag['prenom'] or ''} {ag['nom'] or ''}")
            if np:
                n1_map[np] = aid
            if pn and pn not in n1_map:
                n1_map[pn] = aid

        for idx, raw_row in enumerate(reader, start=2):
            row = {
                _norm_key(k): (v or "").strip()
                for k, v in raw_row.items()
                if k is not None
            }
            if not any(row.values()):
                continue

            login_win = row.get("login_windows") or row.get("login") or ""
            nom = row.get("nom") or ""
            prenom = row.get("prenom") or ""
            matricule = row.get("matricule") or None
            email = row.get("email") or None

            if not login_win or not nom or not prenom:
                errors.append(f"Ligne {idx} : login_windows, nom et prenom sont obligatoires.")
                continue

            role_raw = (
                row.get("code_role")
                or row.get("role")
                or row.get("profil")
                or row.get("id_role")
                or ""
            )
            id_role = None
            if role_raw:
                id_role = roles_map.get(_norm_key(role_raw))
                if id_role is None and role_raw.isdigit() and int(role_raw) in valid_role_ids:
                    id_role = int(role_raw)
                if id_role is None:
                    errors.append(f"Ligne {idx} : rôle '{role_raw}' introuvable (rôle par défaut appliqué).")
            if id_role is None:
                id_role = default_role_id

            section_raw = (
                row.get("code_section")
                or row.get("section")
                or row.get("service")
                or row.get("id_service")
                or ""
            )
            id_service = None
            if section_raw:
                id_service = services_map.get(_norm_key(section_raw))
                if id_service is None and section_raw.isdigit() and int(section_raw) in valid_service_ids:
                    id_service = int(section_raw)
                if id_service is None:
                    errors.append(f"Ligne {idx} : section/service '{section_raw}' introuvable.")

            n1_raw = (
                row.get("responsable_n1")
                or row.get("superieur_n1")
                or row.get("n1")
                or row.get("id_responsable_n1")
                or ""
            )
            id_n1 = None
            if n1_raw:
                id_n1 = n1_map.get(_norm_key(n1_raw))
                if id_n1 is None and n1_raw.isdigit() and int(n1_raw) in valid_agent_ids:
                    id_n1 = int(n1_raw)
                if id_n1 is None:
                    errors.append(f"Ligne {idx} : responsable N+1 '{n1_raw}' introuvable.")

            actif_raw = _norm_key(row.get("actif") or "1")
            actif = 0 if actif_raw in {"0", "false", "non", "inactif"} else 1

            existing = cur.execute(
                "SELECT id_agent FROM agents WHERE LOWER(login_windows) = LOWER(?)",
                (login_win,),
            ).fetchone()

            if existing:
                cur.execute(
                    """
                    UPDATE agents
                    SET matricule = COALESCE(?, matricule),
                        nom = ?,
                        prenom = ?,
                        email = COALESCE(?, email),
                        id_role = COALESCE(?, id_role),
                        id_service = COALESCE(?, id_service),
                        id_responsable_n1 = ?,
                        actif = ?
                    WHERE id_agent = ?
                    """,
                    (
                        matricule,
                        nom,
                        prenom,
                        email,
                        id_role,
                        id_service,
                        id_n1,
                        actif,
                        existing["id_agent"],
                    ),
                )
                updated += 1
            else:
                cur.execute(
                    """
                    INSERT INTO agents (
                        matricule, login_windows, nom, prenom, email,
                        id_role, id_service, id_responsable_n1, actif, date_import
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        matricule,
                        login_win,
                        nom,
                        prenom,
                        email,
                        id_role,
                        id_service,
                        id_n1,
                        actif,
                        now_str,
                    ),
                )
                new_id = cur.lastrowid
                if new_id:
                    valid_agent_ids.add(int(new_id))
                    n1_map[_norm_key(login_win)] = int(new_id)
                    if matricule:
                        n1_map[_norm_key(matricule)] = int(new_id)
                    n1_map[_norm_key(f"{nom} {prenom}")] = int(new_id)
                created += 1

        _log_audit(
            cur,
            id_auteur=agent["id_agent"],
            type_action="IMPORT_CSV",
            cible_table="agents",
            id_enregistrement_cible=None,
            anciennes_valeurs=None,
            nouvelles_valeurs={"created": created, "updated": updated, "errors_count": len(errors)},
            details=f"Import CSV agents ({file.filename}) : +{created}, maj={updated}, erreurs={len(errors)}",
        )
        conn.commit()

    return {
        "status": "ok",
        "created": created,
        "updated": updated,
        "errors": errors,
    }


@app.get("/api/admin/dashboard")
def get_admin_dashboard(agent: dict = Depends(get_current_agent)):
    today_dt = date.today()
    today_iso = today_dt.isoformat()

    with db_manager.connect() as conn:
        _verifier_acces_admin(agent)
        conn.row_factory = sqlite3.Row
        _ensure_lieux_schema(conn)
        cur = conn.cursor()

        agents_rows = [
            dict(r)
            for r in cur.execute(
                """
                SELECT a.id_agent,
                       a.matricule,
                       a.login_windows,
                       a.nom,
                       a.prenom,
                       a.id_responsable_n1,
                       a.id_service,
                       COALESCE(a.actif, 1)           AS actif,
                       s.code_section                 AS code_section,
                       COALESCE(r.code_role, 'AGENT') AS code_role,
                       COALESCE(r.libelle, 'Agent')   AS libelle_role,
                       (n1.nom || ' ' || n1.prenom)   AS superieur_n1
                FROM agents a
                         LEFT JOIN services s ON a.id_service = s.id_service
                         LEFT JOIN roles r ON a.id_role = r.id_role
                         LEFT JOIN agents n1 ON a.id_responsable_n1 = n1.id_agent
                ORDER BY a.nom, a.prenom;
                """
            ).fetchall()
        ]

        types_positions = [
            dict(r)
            for r in cur.execute(
                """
                SELECT id_type_position, code_type, libelle, categorie, couleur_hex
                FROM types_positions
                WHERE COALESCE(actif, 1) = 1
                ORDER BY id_type_position;
                """
            ).fetchall()
        ]

        lieux = [
            dict(r)
            for r in cur.execute(
                """
                SELECT id_lieu, libelle, COALESCE(actif, 1) AS actif
                FROM lieux_autorises
                ORDER BY LOWER(libelle), id_lieu;
                """
            ).fetchall()
        ]

        absence_requests = [
            dict(r)
            for r in cur.execute(
                """
                SELECT p.id_position,
                       p.id_agent,
                       a.nom AS agent_nom,
                       a.prenom AS agent_prenom,
                       a.login_windows,
                       tp.code_type,
                       tp.libelle AS type_libelle,
                       tp.categorie,
                       p.date_debut,
                       p.date_fin,
                       p.motif,
                       p.statut_global,
                       p.date_saisie,
                       p.date_derniere_modif,
                       v.nom AS valideur_nom,
                       v.prenom AS valideur_prenom
                FROM positions_administratives p
                JOIN agents a ON p.id_agent = a.id_agent
                JOIN types_positions tp ON p.id_type_position = tp.id_type_position
                LEFT JOIN validations_suivi vs
                       ON vs.id_position = p.id_position
                      AND vs.ordre_etape = COALESCE(p.etape_courante, 1)
                LEFT JOIN agents v ON vs.id_valideur_effectif = v.id_agent
                WHERE (
                    UPPER(COALESCE(tp.categorie, '')) LIKE '%ABS%'
                    OR UPPER(COALESCE(tp.code_type, '')) LIKE '%ABS%'
                    OR UPPER(COALESCE(tp.libelle, '')) LIKE '%ABSENCE%'
                    OR UPPER(COALESCE(tp.libelle, '')) LIKE '%PERMISSION%'
                    OR UPPER(COALESCE(tp.libelle, '')) LIKE '%CONG%'
                    OR UPPER(COALESCE(tp.libelle, '')) LIKE '%RTT%'
                )
                ORDER BY COALESCE(p.date_derniere_modif, p.date_saisie) DESC, p.id_position DESC
                LIMIT 50;
                """
            ).fetchall()
        ]

        audit_rows = [
            dict(r)
            for r in cur.execute(
                """
                SELECT id_historique, h.date_action, h.type_action, h.cible_table,
                       h.id_enregistrement_cible, h.details,
                       a.nom AS auteur_nom, a.prenom AS auteur_prenom
                FROM historique_audit h
                LEFT JOIN agents a ON h.id_auteur = a.id_agent
                ORDER BY h.id_historique DESC
                LIMIT 30;
                """
            ).fetchall()
        ]

        # --- 1. KPIs globaux Admin ---
        total_effectifs_row = cur.execute(
            "SELECT COUNT(*) AS cnt FROM agents WHERE COALESCE(actif, 1) = 1;"
        ).fetchone()
        vue_globale_effectifs = int(total_effectifs_row["cnt"] if total_effectifs_row else 0)

        active_pos_rows = cur.execute(
            """
            SELECT p.id_agent,
                   UPPER(COALESCE(tp.code_type, ''))  AS code_type,
                   UPPER(COALESCE(tp.categorie, ''))  AS categorie,
                   UPPER(COALESCE(tp.libelle, ''))    AS libelle,
                   COALESCE(tp.compte_rationnaire, 1) AS compte_rationnaire
            FROM positions_administratives p
            JOIN agents a ON p.id_agent = a.id_agent
            JOIN types_positions tp ON p.id_type_position = tp.id_type_position
            WHERE COALESCE(a.actif, 1) = 1
              AND p.date_debut <= ?
              AND p.date_fin >= ?
              AND UPPER(TRIM(COALESCE(p.statut_global, ''))) NOT IN ('REFUSE', 'REFUSEE', 'REFUSÉ', 'ANNULE', 'ANNULEE');
            """,
            (today_iso, today_iso),
        ).fetchall()

        conges_ids: set[int] = set()
        mission_ids: set[int] = set()
        absent_excep_ids: set[int] = set()

        for r in active_pos_rows:
            aid = int(r["id_agent"])
            blob = f"{r['code_type']} {r['categorie']} {r['libelle']}"
            if any(k in blob for k in ("CONGE", "CONGÉ", "RTT", "PERMISSION")):
                conges_ids.add(aid)
            if any(k in blob for k in ("MISSION", "STAGE", "DEPLACEMENT", "DÉPLACEMENT")):
                mission_ids.add(aid)
            if "EXCEPTIONNEL" in blob or "ABS_EXCEPTIONNELLE" in r["code_type"]:
                absent_excep_ids.add(aid)

        admin_kpis = {
            "vue_globale_effectifs": vue_globale_effectifs,
            "en_conges": len(conges_ids),
            "en_mission": len(mission_ids),
            "absent_exceptionnel": len(absent_excep_ids),
        }

    return {
        "kpis": admin_kpis,
        "agents": agents_rows,
        "types_positions": types_positions,
        "lieux": lieux,
        "absence_requests": absence_requests,
        "audit": audit_rows,
    }