import json
import re
import sqlite3
from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse

from .core import (
    AgentMealExclusionRequest,
    AgentPlanningPositionUpdateRequest,
    HTML_DIR,
    PositionCreateRequest,
    compute_half_day_duration,
    db_manager,
    enrichir_agent_avec_grade,
    est_type_exceptionnel,
    get_current_agent,
    get_current_secretariat,
    get_grades_referentiel,
    get_suppleance_active_pour_suppleant,
    half_day_index,
    log_audit,
    valider_emplacement_local,
    verifier_plafond_absence_exceptionnelle,
)
from services.position_service import PositionService

router = APIRouter()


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


@router.get("/manager")
@router.get("/dashboard/manager")
def serve_manager_dashboard():
    path = HTML_DIR / "manager" / "manager.html"
    if not path.exists():
        raise HTTPException(status_code=404, detail="Fichier manager.html introuvable.")
    return FileResponse(path)


@router.get("/secretariat")
@router.get("/dashboard/secretariat")
def serve_secretariat_dashboard(agent: dict = Depends(get_current_secretariat)):
    path = HTML_DIR / "secretariat" / "secretariat.html"
    if not path.exists():
        raise HTTPException(status_code=404, detail="Fichier secretariat.html introuvable.")
    return FileResponse(path)


@router.get("/admin")
@router.get("/dashboard/admin")
def serve_admin_dashboard():
    path = HTML_DIR / "admin" / "admin.html"
    if not path.exists():
        raise HTTPException(status_code=404, detail="Fichier admin.html introuvable.")
    return FileResponse(path)


@router.get("/api/auth/session")
def get_session_and_profile(agent: dict = Depends(get_current_agent)):
    session_info = agent.get(
        "_session_info",
        {
            "auth_mode": "cookie_session",
            "system_login_windows": None,
        },
    )
    role_code = agent["code_role"]

    with db_manager.connect() as conn:
        enrichir_agent_avec_grade(conn, agent)
        sup_en_cours = get_suppleance_active_pour_suppleant(conn, int(agent["id_agent"]))

    default_route = "/dashboard/agent"
    if role_code == "ADMIN":
        default_route = "/admin"
    elif role_code == "SECRETARIAT" or bool(agent.get("vue_globale")):
        default_route = "/secretariat"
    elif role_code == "MANAGER" or sup_en_cours is not None:
        default_route = "/manager"

    n1_full_name = (
        f"{agent.get('n1_prenom') or ''} {agent.get('n1_nom') or ''}".strip() or None
    )

    return {
        "authenticated": True,
        "auth_mode": session_info.get("auth_mode"),
        "system_login_windows": session_info.get("system_login_windows"),
        "default_route": default_route,
        "suppleance_en_cours": sup_en_cours,
        "acces_manager_autorise": (
            role_code in ("ADMIN", "MANAGER")
            or bool(agent.get("peut_valider"))
            or bool(agent.get("acces_admin"))
            or sup_en_cours is not None
        ),
        "acces_secretariat_autorise": (
            role_code in ("ADMIN", "SECRETARIAT")
            or bool(agent.get("vue_globale"))
            or bool(agent.get("acces_admin"))
        ),
        "user": {
            "id_agent": agent["id_agent"],
            "matricule": agent["matricule"],
            "login_windows": agent["login_windows"],
            "nom": agent["nom"],
            "prenom": agent["prenom"],
            "email": agent["email"],
            "id_grade": agent.get("id_grade"),
            "code_grade": agent.get("code_grade"),
            "libelle_grade": agent.get("libelle_grade"),
            "categorie_grade": agent.get("categorie_grade"),
            "ordre_hierarchique": agent.get("ordre_hierarchique"),
            "grade": {
                "id_grade": agent.get("id_grade"),
                "code_grade": agent.get("code_grade"),
                "libelle": agent.get("libelle_grade"),
                "categorie": agent.get("categorie_grade"),
                "ordre_hierarchique": agent.get("ordre_hierarchique"),
            },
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


@router.get("/api/agent/dashboard")
def get_agent_dashboard(
    month: Optional[str] = Query(default=None, description="Format YYYY-MM"),
    agent: dict = Depends(get_current_agent),
):
    today = date.today()
    year, m = map(int, month.split("-")) if month else (today.year, today.month)

    month_start = date(year, m, 1).isoformat()
    month_end = date(year + 1, 1, 1).isoformat() if m == 12 else date(year, m + 1, 1).isoformat()

    n1_full_name = (
        f"{agent.get('n1_prenom') or ''} {agent.get('n1_nom') or ''}".strip() or None
    )

    with db_manager.connect() as conn:
        conn.row_factory = sqlite3.Row
        cur = conn.cursor()

        enrichir_agent_avec_grade(conn, agent)
        grades_ref = get_grades_referentiel(conn)

        user_payload = {k: v for k, v in agent.items() if k != "_session_info"}
        user_payload["responsable_n1_nom"] = n1_full_name
        user_payload["responsable_n1"] = {
            "id_agent": agent.get("id_responsable_n1"),
            "nom_complet": n1_full_name,
        }
        user_payload["grade"] = {
            "id_grade": agent.get("id_grade"),
            "code_grade": agent.get("code_grade"),
            "libelle": agent.get("libelle_grade"),
            "categorie": agent.get("categorie_grade"),
            "ordre_hierarchique": agent.get("ordre_hierarchique"),
        }

        sup_en_cours = get_suppleance_active_pour_suppleant(conn, int(agent["id_agent"]))

        types_positions = [
            dict(r)
            for r in cur.execute(
                """
                SELECT id_type_position, code_type, libelle, categorie, couleur_hex,
                       compte_rationnaire, necessite_validation, id_workflow_defaut
                FROM types_positions
                WHERE actif = 1
                  AND UPPER(code_type) NOT LIKE '%A REVOIR%'
                  AND UPPER(code_type) NOT LIKE '%A_REVOIR%'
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
                SELECT p.id_position, p.id_agent, p.id_type_position,
                       tp.code_type, tp.libelle AS type_libelle, tp.categorie, tp.couleur_hex,
                       p.date_debut, p.demi_journee_debut, p.date_fin, p.demi_journee_fin,
                       p.intitule, p.emplacement, p.motif, p.statut_global, p.etape_courante, p.date_saisie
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
                SELECT p.id_position, p.id_type_position,
                       tp.code_type, tp.libelle, tp.categorie, tp.couleur_hex,
                       p.date_debut, p.date_fin, p.demi_journee_debut, p.demi_journee_fin,
                       p.intitule, p.emplacement, p.statut_global, p.motif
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
                SELECT p.id_position, p.id_agent, p.id_type_position,
                       tp.code_type, tp.libelle AS type_libelle, tp.categorie, tp.couleur_hex,
                       p.date_debut, p.demi_journee_debut, p.date_fin, p.demi_journee_fin,
                       p.intitule, p.emplacement, p.motif, p.statut_global, p.etape_courante, p.date_saisie
                FROM positions_administratives p
                JOIN types_positions tp ON p.id_type_position = tp.id_type_position
                WHERE p.id_agent = ?
                  AND (
                      UPPER(COALESCE(tp.categorie, '')) LIKE '%ABS%'
                      OR UPPER(COALESCE(tp.code_type, '')) LIKE '%ABS%'
                      OR UPPER(COALESCE(tp.code_type, '')) LIKE '%CONGE%'
                      OR UPPER(COALESCE(tp.libelle, '')) LIKE '%CONG%'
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
        "grades": grades_ref,
        "suppleance_en_cours": sup_en_cours,
        "types_positions": types_positions,
        "positions": positions,
        "absence_requests": absence_requests,
        "planning": planning_rows,
    }


@router.post("/api/positions", status_code=201)
def create_position(
    payload: PositionCreateRequest,
    agent: dict = Depends(get_current_agent),
):
    motif_val = (payload.motif or "").strip()
    if not motif_val:
        raise HTTPException(status_code=400, detail="Le motif est obligatoire.")

    with db_manager.connect(immediate=True) as conn:
        try:
            verifier_plafond_absence_exceptionnelle(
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
                motif=motif_val,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        except LookupError as exc:
            raise HTTPException(status_code=404, detail=str(exc))


@router.post("/api/agent/planning/position", status_code=201)
def create_agent_planning_position(
    payload: PositionCreateRequest,
    agent: dict = Depends(get_current_agent),
):
    if payload.date_fin < payload.date_debut:
        raise HTTPException(
            status_code=400,
            detail="La date de fin doit être supérieure ou égale à la date de début.",
        )

    motif_val = (payload.motif or "").strip()
    if not motif_val:
        raise HTTPException(status_code=400, detail="Le motif est obligatoire.")

    with db_manager.connect(immediate=True) as conn:
        conn.row_factory = sqlite3.Row
        cur = conn.cursor()

        tp = cur.execute(
            """
            SELECT id_type_position, code_type, libelle, categorie, necessite_validation
            FROM types_positions
            WHERE UPPER(code_type) = UPPER(?)
              AND COALESCE(actif, 1) = 1;
            """,
            (payload.code_type.strip(),),
        ).fetchone()
        if not tp:
            raise HTTPException(status_code=400, detail="Type de position inconnu.")

        code_u = (tp["code_type"] or "").strip().upper()
        combined = f"{code_u} {(tp['categorie'] or '').upper()} {(tp['libelle'] or '').upper()}"
        if any(k in combined for k in ("A REVOIR", "À REVOIR", "A_REVOIR")):
            raise HTTPException(
                status_code=400,
                detail="Type de position non autorisé depuis le planning agent.",
            )

        try:
            verifier_plafond_absence_exceptionnelle(
                conn=conn,
                id_agent=int(agent["id_agent"]),
                code_type=tp["code_type"],
                date_debut=payload.date_debut,
                date_fin=payload.date_fin,
                duree_heures=payload.duree_heures,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))

        intitule_val = " ".join((payload.intitule or "").strip().split()) or None
        emplacement_val = (
            valider_emplacement_local(cur, payload.emplacement)
            if (payload.emplacement or "").strip()
            else None
        )

        statut_val = (
            "EN_ATTENTE"
            if (
                bool(tp["necessite_validation"])
                or est_type_exceptionnel(code_u, tp["categorie"], tp["libelle"])
            )
            else "VALIDE"
        )

        cur.execute(
            """
            INSERT INTO positions_administratives (
                id_agent, id_type_position, date_debut, demi_journee_debut,
                date_fin, demi_journee_fin, intitule, emplacement, motif,
                statut_global, etape_courante, saisi_par
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?);
            """,
            (
                int(agent["id_agent"]),
                int(tp["id_type_position"]),
                payload.date_debut.isoformat(),
                payload.demi_journee_debut,
                payload.date_fin.isoformat(),
                payload.demi_journee_fin,
                intitule_val,
                emplacement_val,
                motif_val,
                statut_val,
                int(agent["id_agent"]),
            ),
        )
        new_id = cur.lastrowid

        if statut_val == "EN_ATTENTE" and new_id:
            cur.execute(
                """
                INSERT INTO validations_suivi (
                    id_position, ordre_etape, id_valideur_prevu, statut_etape
                )
                VALUES (?, 1, ?, 'EN_ATTENTE');
                """,
                (new_id, agent.get("id_responsable_n1")),
            )

        log_audit(
            cur,
            id_auteur=int(agent["id_agent"]),
            type_action="CREATION_PLANNING_AGENT",
            cible_table="positions_administratives",
            id_enregistrement_cible=new_id,
            anciennes_valeurs=None,
            nouvelles_valeurs={
                "code_type": tp["code_type"],
                "date_debut": payload.date_debut.isoformat(),
                "date_fin": payload.date_fin.isoformat(),
                "intitule": intitule_val,
                "emplacement": emplacement_val,
                "motif": motif_val,
                "statut_global": statut_val,
            },
            details=(
                f"Ajout planning agent #{agent['id_agent']} : {tp['code_type']} "
                f"({payload.date_debut}..{payload.date_fin}), lieu={emplacement_val or '-'}"
            ),
        )

    return {
        "created": True,
        "id_position": new_id,
        "intitule": intitule_val,
        "emplacement": emplacement_val,
        "statut_global": statut_val,
    }


@router.patch("/api/agent/planning/position/{id_position}")
def update_agent_planning_position(
    id_position: int,
    payload: AgentPlanningPositionUpdateRequest,
    agent: dict = Depends(get_current_agent),
):
    with db_manager.connect(immediate=True) as conn:
        conn.row_factory = sqlite3.Row
        cur = conn.cursor()

        row = cur.execute(
            "SELECT * FROM positions_administratives WHERE id_position = ?;",
            (id_position,),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Position introuvable.")
        if int(row["id_agent"]) != int(agent["id_agent"]):
            raise HTTPException(status_code=403, detail="Vous ne pouvez modifier que votre propre planning.")

        curr_tp = cur.execute(
            "SELECT id_type_position, code_type, categorie, libelle, necessite_validation FROM types_positions WHERE id_type_position = ?;",
            (row["id_type_position"],),
        ).fetchone()

        id_type_pos = int(row["id_type_position"])
        effective_code = (curr_tp["code_type"] if curr_tp else "").strip().upper()
        effective_cat = curr_tp["categorie"] if curr_tp else None
        effective_lib = curr_tp["libelle"] if curr_tp else None
        needs_val = bool(curr_tp["necessite_validation"]) if curr_tp else False

        if payload.code_type:
            tp_row = cur.execute(
                "SELECT id_type_position, code_type, categorie, libelle, necessite_validation FROM types_positions WHERE UPPER(code_type) = UPPER(?) AND COALESCE(actif, 1) = 1;",
                (payload.code_type.strip(),),
            ).fetchone()
            if not tp_row:
                raise HTTPException(status_code=400, detail="Type de position inconnu.")
            new_combined = f"{(tp_row['code_type'] or '').upper()} {(tp_row['categorie'] or '').upper()} {(tp_row['libelle'] or '').upper()}"
            if any(k in new_combined for k in ("A REVOIR", "À REVOIR", "A_REVOIR")):
                raise HTTPException(status_code=400, detail="Type de position non autorisé depuis le planning agent.")
            id_type_pos = int(tp_row["id_type_position"])
            effective_code = (tp_row["code_type"] or "").strip().upper()
            effective_cat = tp_row["categorie"]
            effective_lib = tp_row["libelle"]
            needs_val = bool(tp_row["necessite_validation"])

        new_start_dt = payload.date_debut or date.fromisoformat(row["date_debut"])
        new_end_dt = payload.date_fin or date.fromisoformat(row["date_fin"])
        if new_end_dt < new_start_dt:
            raise HTTPException(
                status_code=400,
                detail="La date de fin doit être supérieure ou égale à la date de début.",
            )

        existing_dj_start = row["demi_journee_debut"] if "demi_journee_debut" in row.keys() else "MATIN"
        existing_dj_end = row["demi_journee_fin"] if "demi_journee_fin" in row.keys() else "APRES_MIDI"
        new_dj_start = (payload.demi_journee_debut or existing_dj_start or "MATIN").strip().upper()
        new_dj_end = (payload.demi_journee_fin or existing_dj_end or "APRES_MIDI").strip().upper()

        valid_half_days = {"MATIN", "APRES_MIDI"}
        if new_dj_start not in valid_half_days or new_dj_end not in valid_half_days:
            raise HTTPException(
                status_code=400,
                detail="Demi-journée invalide (attendu : MATIN ou APRES_MIDI).",
            )

        if new_start_dt == new_end_dt and new_dj_start == "APRES_MIDI" and new_dj_end == "MATIN":
            raise HTTPException(
                status_code=400,
                detail="Sur une même journée, la demi-journée de fin ne peut pas précéder celle de début.",
            )

        raw_motif = payload.motif if payload.motif is not None else (row["motif"] or "")
        new_motif = raw_motif.strip()
        if not new_motif:
            raise HTTPException(status_code=400, detail="Le motif est obligatoire.")

        if est_type_exceptionnel(effective_code, effective_cat, effective_lib):
            cleaned_motif = re.sub(r"^\[\d{2}:\d{2}-\d{2}:\d{2}\]\s*", "", new_motif).strip()
            if not cleaned_motif:
                raise HTTPException(
                    status_code=400,
                    detail="Le motif est obligatoire pour une absence exceptionnelle.",
                )
            try:
                verifier_plafond_absence_exceptionnelle(
                    conn=conn,
                    id_agent=int(agent["id_agent"]),
                    code_type=effective_code,
                    date_debut=new_start_dt,
                    date_fin=new_end_dt,
                    duree_heures=1.0,
                    exclude_id_position=id_position,
                )
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc))

        new_start_idx = half_day_index(new_start_dt, new_dj_start)
        new_end_idx = half_day_index(new_end_dt, new_dj_end)

        other_rows = cur.execute(
            """
            SELECT id_position, date_debut, date_fin, demi_journee_debut, demi_journee_fin, statut_global
            FROM positions_administratives
            WHERE id_agent = ?
              AND id_position != ?
              AND UPPER(COALESCE(statut_global, '')) NOT IN ('REFUSE', 'REFUSEE', 'ANNULE', 'ANNULEE');
            """,
            (int(agent["id_agent"]), id_position),
        ).fetchall()

        for other in other_rows:
            other_start_dt = date.fromisoformat(str(other["date_debut"])[:10])
            other_end_dt = date.fromisoformat(str(other["date_fin"])[:10])
            other_dj_start = other["demi_journee_debut"] if "demi_journee_debut" in other.keys() else "MATIN"
            other_dj_end = other["demi_journee_fin"] if "demi_journee_fin" in other.keys() else "APRES_MIDI"

            other_start_idx = half_day_index(other_start_dt, other_dj_start)
            other_end_idx = half_day_index(other_end_dt, other_dj_end)

            if new_start_idx <= other_end_idx and new_end_idx >= other_start_idx:
                raise HTTPException(
                    status_code=409,
                    detail="Ce créneau chevauche une position déjà enregistrée sur cette demi-journée.",
                )

        existing_intitule = row["intitule"] if "intitule" in row.keys() else None
        new_intitule = (
            (" ".join(payload.intitule.strip().split()) or None)
            if payload.intitule is not None
            else existing_intitule
        )

        existing_emp = row["emplacement"] if "emplacement" in row.keys() else None
        if payload.emplacement is not None:
            new_emplacement = (
                valider_emplacement_local(cur, payload.emplacement)
                if payload.emplacement.strip()
                else None
            )
        else:
            new_emplacement = existing_emp

        new_statut = (
            "EN_ATTENTE"
            if (needs_val or est_type_exceptionnel(effective_code, effective_cat, effective_lib))
            else "VALIDE"
        )

        has_duree_col = "duree_heures" in row.keys()
        new_duree = compute_half_day_duration(new_start_dt, new_dj_start, new_end_dt, new_dj_end)

        if has_duree_col:
            cur.execute(
                """
                UPDATE positions_administratives
                SET id_type_position = ?, date_debut = ?, date_fin = ?,
                    demi_journee_debut = ?, demi_journee_fin = ?, duree_heures = ?,
                    intitule = ?, emplacement = ?, motif = ?, statut_global = ?,
                    saisi_par = ?, date_derniere_modif = CURRENT_TIMESTAMP
                WHERE id_position = ?;
                """,
                (
                    id_type_pos, new_start_dt.isoformat(), new_end_dt.isoformat(),
                    new_dj_start, new_dj_end, new_duree, new_intitule,
                    new_emplacement, new_motif, new_statut, int(agent["id_agent"]), id_position,
                ),
            )
        else:
            cur.execute(
                """
                UPDATE positions_administratives
                SET id_type_position = ?, date_debut = ?, date_fin = ?,
                    demi_journee_debut = ?, demi_journee_fin = ?,
                    intitule = ?, emplacement = ?, motif = ?, statut_global = ?,
                    saisi_par = ?, date_derniere_modif = CURRENT_TIMESTAMP
                WHERE id_position = ?;
                """,
                (
                    id_type_pos, new_start_dt.isoformat(), new_end_dt.isoformat(),
                    new_dj_start, new_dj_end, new_intitule,
                    new_emplacement, new_motif, new_statut, int(agent["id_agent"]), id_position,
                ),
            )

        log_audit(
            cur,
            id_auteur=int(agent["id_agent"]),
            type_action="MODIFICATION_PLANNING_AGENT",
            cible_table="positions_administratives",
            id_enregistrement_cible=id_position,
            anciennes_valeurs={
                "id_type_position": row["id_type_position"],
                "date_debut": row["date_debut"],
                "date_fin": row["date_fin"],
                "demi_journee_debut": existing_dj_start,
                "demi_journee_fin": existing_dj_end,
                "intitule": existing_intitule,
                "emplacement": existing_emp,
                "motif": row["motif"],
                "statut_global": row["statut_global"],
            },
            nouvelles_valeurs={
                "id_type_position": id_type_pos,
                "date_debut": new_start_dt.isoformat(),
                "date_fin": new_end_dt.isoformat(),
                "demi_journee_debut": new_dj_start,
                "demi_journee_fin": new_dj_end,
                "intitule": new_intitule,
                "emplacement": new_emplacement,
                "motif": new_motif,
                "statut_global": new_statut,
            },
            details=f"Modification planning agent #{agent['id_agent']} position #{id_position}",
        )

    return {
        "updated": True,
        "id_position": id_position,
        "statut_global": new_statut,
        "demi_journee_debut": new_dj_start,
        "demi_journee_fin": new_dj_end,
    }


@router.delete("/api/agent/planning/position/{id_position}")
def delete_agent_planning_position(
    id_position: int,
    agent: dict = Depends(get_current_agent),
):
    with db_manager.connect(immediate=True) as conn:
        conn.row_factory = sqlite3.Row
        cur = conn.cursor()

        existing = cur.execute(
            "SELECT * FROM positions_administratives WHERE id_position = ?;",
            (id_position,),
        ).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="Position introuvable.")
        if int(existing["id_agent"]) != int(agent["id_agent"]):
            raise HTTPException(status_code=403, detail="Vous ne pouvez supprimer que votre propre planning.")

        cur.execute("DELETE FROM positions_administratives WHERE id_position = ?;", (id_position,))
        log_audit(
            cur,
            id_auteur=int(agent["id_agent"]),
            type_action="SUPPRESSION_PLANNING_AGENT",
            cible_table="positions_administratives",
            id_enregistrement_cible=id_position,
            anciennes_valeurs=dict(existing),
            nouvelles_valeurs=None,
            details=f"Suppression planning agent #{agent['id_agent']} position #{id_position}",
        )

    return {"deleted": True, "id_position": id_position}


@router.get("/api/agent/repas")
def get_agent_meal_exclusions(
    month: Optional[str] = Query(default=None, description="Format YYYY-MM"),
    agent: dict = Depends(get_current_agent),
):
    today = date.today()
    year, m = map(int, month.split("-")) if month else (today.year, today.month)
    prefix = f"{year:04d}-{m:02d}-"
    with db_manager.connect() as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            """
            SELECT date_jour, motif, date_maj
            FROM repas_exclusions
            WHERE id_agent = ? AND date_jour LIKE ?
            ORDER BY date_jour ASC;
            """,
            (agent["id_agent"], f"{prefix}%"),
        ).fetchall()
    return {"month": f"{year:04d}-{m:02d}", "exclusions": [dict(r) for r in rows]}


@router.post("/api/agent/repas/non-mangeant")
def set_agent_meal_exclusion(
    payload: AgentMealExclusionRequest,
    agent: dict = Depends(get_current_agent),
):
    day_str = payload.date_jour.isoformat()
    motif = (payload.motif or "").strip() or None

    with db_manager.connect(immediate=True) as conn:
        conn.row_factory = sqlite3.Row
        cur = conn.cursor()
        previous = cur.execute(
            """
            SELECT id_exclusion, date_jour, motif
            FROM repas_exclusions
            WHERE id_agent = ? AND date_jour = ?;
            """,
            (agent["id_agent"], day_str),
        ).fetchone()

        if payload.non_mangeant:
            cur.execute(
                """
                INSERT INTO repas_exclusions (id_agent, date_jour, motif, date_maj)
                VALUES (?, ?, ?, CURRENT_TIMESTAMP)
                ON CONFLICT(id_agent, date_jour) DO UPDATE SET
                    motif = excluded.motif,
                    date_maj = CURRENT_TIMESTAMP;
                """,
                (agent["id_agent"], day_str, motif),
            )
            current = cur.execute(
                """
                SELECT id_exclusion, date_jour, motif
                FROM repas_exclusions
                WHERE id_agent = ? AND date_jour = ?;
                """,
                (agent["id_agent"], day_str),
            ).fetchone()
            log_audit(
                cur,
                id_auteur=int(agent["id_agent"]),
                type_action="DECLARATION_NON_MANGEANT",
                cible_table="repas_exclusions",
                id_enregistrement_cible=current["id_exclusion"] if current else None,
                anciennes_valeurs=dict(previous) if previous else None,
                nouvelles_valeurs=dict(current) if current else None,
                details=f"Déclaration non mangeant pour le {day_str}.",
            )
            return {
                "saved": True,
                "updated": True,
                "date_jour": day_str,
                "motif": motif,
                "non_mangeant": True,
            }

        cur.execute(
            "DELETE FROM repas_exclusions WHERE id_agent = ? AND date_jour = ?;",
            (agent["id_agent"], day_str),
        )
        deleted = cur.rowcount > 0
        if deleted and previous:
            log_audit(
                cur,
                id_auteur=int(agent["id_agent"]),
                type_action="RETRAIT_NON_MANGEANT",
                cible_table="repas_exclusions",
                id_enregistrement_cible=previous["id_exclusion"],
                anciennes_valeurs=dict(previous),
                nouvelles_valeurs=None,
                details=f"Retrait de la déclaration non mangeant pour le {day_str}.",
            )

    return {
        "deleted": deleted,
        "updated": deleted,
        "date_jour": day_str,
        "non_mangeant": False,
    }