import os
import sqlite3
from datetime import date, timedelta
from datetime import date
from pathlib import Path
from typing import Optional

from fastapi import Depends, FastAPI, HTTPException, Query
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
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Expose /html/... pour charger les scripts JS et fragments HTML de l'espace agent
app.mount("/html", StaticFiles(directory=HTML_DIR), name="html")


@app.on_event("startup")
def ensure_agent_color_preferences_table() -> None:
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


    motif: Optional[str] = Field(default=None, max_length=500)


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


@app.get("/api/auth/session")
def get_session_and_profile(agent: dict = Depends(get_current_agent)):
    session_info = agent["_session_info"]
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
        "auth_mode": session_info["auth_mode"],
        "system_login_windows": session_info["system_login_windows"],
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
            "soldes": {
                "conges": agent["solde_conges"],
                "rtt": agent["solde_rtt"],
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


@app.post("/api/positions", status_code=201)
def create_position(
    payload: PositionCreateRequest,
    agent: dict = Depends(get_current_agent),
):
    with db_manager.connect() as conn:
        _verifier_plafond_absence_exceptionnelle(
            conn=conn,
            id_agent=agent["id_agent"],
            code_type=payload.code_type,
            date_debut=payload.date_debut,
            date_fin=payload.date_fin,
            duree_heures=payload.duree_heures,
        )
        service = PositionService(conn)
        try:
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


@app.delete("/api/agent/settings/colors/{id_type_position}")
def reset_position_color(
    id_type_position: int,
    agent: dict = Depends(get_current_agent),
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
