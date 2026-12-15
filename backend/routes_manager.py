import sqlite3
from datetime import date, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query

from .core import (
    ManagerBulkPlanningRequest,
    ManagerDecisionRequest,
    ManagerDelegationRequest,
    ManagerPositionUpdateRequest,
    db_manager,
    est_mangeant,
    get_current_agent,
    get_suppleance_active_pour_suppleant,
    log_audit,
    valider_emplacement_local,
)

router = APIRouter()


def _resoudre_acces_et_titulaire(
    conn: sqlite3.Connection,
    agent: dict,
    today_iso: Optional[str] = None,
) -> tuple[int, Optional[dict]]:
    role_code = str(agent.get("code_role") or "").upper()
    peut_valider = bool(agent.get("peut_valider"))
    acces_admin = bool(agent.get("acces_admin"))
    is_direct_manager = role_code in ("ADMIN", "MANAGER") or peut_valider or acces_admin

    sup_active = get_suppleance_active_pour_suppleant(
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


@router.get("/api/manager/dashboard")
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

    monday = ref_day - timedelta(days=ref_day.weekday())
    days_list = [(monday + timedelta(days=i)).isoformat() for i in range(7)]
    window_start = days_list[0]
    window_end = days_list[-1]

    with db_manager.connect() as conn:
        id_titulaire_effectif, sup_en_cours = _resoudre_acces_et_titulaire(
            conn, agent, today_iso=today_iso
        )
        conn.row_factory = sqlite3.Row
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
                       p.date_debut, p.date_fin, p.intitule, p.emplacement, p.motif, p.statut_global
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

            last_pos_by_agent = {r["id_agent"]: r for r in today_rows}
            for aid, r in last_pos_by_agent.items():
                if (r["code_type"] or "").strip().upper() == "PRESENT":
                    present_today_ids.add(aid)

            req_rows = cur.execute(
                f"""
                SELECT p.id_position, p.id_agent, a.nom, a.prenom,
                       tp.code_type, tp.libelle AS type_libelle,
                       p.date_debut, p.date_fin, p.intitule, p.emplacement, p.motif, p.statut_global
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
            SELECT s.id_suppleance, s.id_titulaire, s.id_suppleant,
                   s.date_debut, s.date_fin, s.deleguer_validation, s.deleguer_planning,
                   a.nom AS suppleant_nom, a.prenom AS suppleant_prenom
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
                    SELECT p.id_agent, tp.code_type, tp.libelle, p.emplacement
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
                    WHERE id_agent IN ({placeholders}) AND date_jour = ?;
                    """,
                    (*team_ids, day_str),
                ).fetchall()
                excluded_ids = {int(r["id_agent"]) for r in excluded_rows}

                last_by_agent = {int(r["id_agent"]): r for r in day_pos_rows}
                for aid, r in last_by_agent.items():
                    if aid in excluded_ids:
                        continue
                    emp_val = r["emplacement"] if "emplacement" in r.keys() else None
                    if est_mangeant(r["code_type"], r["libelle"], emp_val):
                        nb_mangeants += 1

            taux_presence = round((nb_mangeants / total_team) * 100) if total_team > 0 else 0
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


@router.post("/api/manager/requests/{id_position}/decision")
def decide_manager_request(
    id_position: int,
    payload: ManagerDecisionRequest,
    agent: dict = Depends(get_current_agent),
):
    with db_manager.connect(immediate=True) as conn:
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

        new_status = "VALIDE" if payload.action == "VALIDER" else "REFUSE"
        audit_type = "VALIDATION_N1" if payload.action == "VALIDER" else "REFUS"

        cur.execute(
            """
            UPDATE positions_administratives
            SET statut_global = ?, date_derniere_modif = CURRENT_TIMESTAMP
            WHERE id_position = ?;
            """,
            (new_status, id_position),
        )
        cur.execute(
            """
            UPDATE validations_suivi
            SET statut_etape = ?, id_valideur_effectif = ?,
                commentaire = ?, date_decision = CURRENT_TIMESTAMP
            WHERE id_position = ? AND ordre_etape = COALESCE(?, 1);
            """,
            (new_status, agent["id_agent"], payload.commentaire, id_position, pos["etape_courante"]),
        )
        log_audit(
            cur,
            id_auteur=agent["id_agent"],
            type_action=audit_type,
            cible_table="positions_administratives",
            id_enregistrement_cible=id_position,
            anciennes_valeurs={"statut_global": pos["statut_global"], "motif": pos["motif"]},
            nouvelles_valeurs={"statut_global": new_status, "motif": pos["motif"]},
            details=f"commentaire={payload.commentaire or ''}",
        )

    return {"updated": True, "id_position": id_position, "statut_global": new_status}


@router.patch("/api/manager/planning/position")
def update_manager_position(
    payload: ManagerPositionUpdateRequest,
    agent: dict = Depends(get_current_agent),
):
    with db_manager.connect(immediate=True) as conn:
        _, sup_en_cours = _resoudre_acces_et_titulaire(conn, agent)
        _verifier_droit_planning(sup_en_cours)

        conn.row_factory = sqlite3.Row
        cur = conn.cursor()

        row = cur.execute(
            "SELECT * FROM positions_administratives WHERE id_position = ?;",
            (payload.id_position,),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Position introuvable.")

        id_type_pos = row["id_type_position"]
        if payload.code_type:
            tp_row = cur.execute(
                "SELECT id_type_position, code_type FROM types_positions WHERE UPPER(code_type) = UPPER(?);",
                (payload.code_type.strip(),),
            ).fetchone()
            if not tp_row:
                raise HTTPException(status_code=400, detail="Type de position inconnu.")
            id_type_pos = tp_row["id_type_position"]

        new_start = payload.date_debut.isoformat() if payload.date_debut else row["date_debut"]
        new_end = payload.date_fin.isoformat() if payload.date_fin else row["date_fin"]
        raw_motif = payload.motif if payload.motif is not None else (row["motif"] or "")
        new_motif = raw_motif.strip()
        if not new_motif:
            raise HTTPException(status_code=400, detail="Le motif est obligatoire.")

        new_agent = payload.nouvel_agent_id if payload.nouvel_agent_id else row["id_agent"]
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

        cur.execute(
            """
            UPDATE positions_administratives
            SET id_agent = ?, id_type_position = ?, date_debut = ?, date_fin = ?,
                intitule = ?, emplacement = ?, motif = ?, saisi_par = ?,
                date_derniere_modif = CURRENT_TIMESTAMP
            WHERE id_position = ?;
            """,
            (
                new_agent, id_type_pos, new_start, new_end,
                new_intitule, new_emplacement, new_motif,
                agent["id_agent"], payload.id_position,
            ),
        )
        log_audit(
            cur,
            id_auteur=agent["id_agent"],
            type_action="MODIF_PLANNING",
            cible_table="positions_administratives",
            id_enregistrement_cible=payload.id_position,
            anciennes_valeurs={
                "id_agent": row["id_agent"], "id_type_position": row["id_type_position"],
                "date_debut": row["date_debut"], "date_fin": row["date_fin"],
                "intitule": existing_intitule, "emplacement": existing_emp, "motif": row["motif"],
            },
            nouvelles_valeurs={
                "id_agent": new_agent, "id_type_position": id_type_pos,
                "date_debut": new_start, "date_fin": new_end,
                "intitule": new_intitule, "emplacement": new_emplacement, "motif": new_motif,
            },
            details=f"agent={new_agent}, type={id_type_pos}, {new_start}..{new_end}, lieu={new_emplacement or '-'}",
        )

    return {"updated": True, "id_position": payload.id_position}


@router.delete("/api/manager/planning/position/{id_position}")
def delete_manager_position(
    id_position: int,
    agent: dict = Depends(get_current_agent),
):
    with db_manager.connect(immediate=True) as conn:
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
        log_audit(
            cur,
            id_auteur=agent["id_agent"],
            type_action="MODIF_PLANNING",
            cible_table="positions_administratives",
            id_enregistrement_cible=id_position,
            anciennes_valeurs=dict(existing),
            nouvelles_valeurs=None,
            details="Suppression de position administrative",
        )

    return {"deleted": True, "id_position": id_position}


@router.post("/api/manager/planning/bulk")
def apply_manager_bulk_planning(
    payload: ManagerBulkPlanningRequest,
    agent: dict = Depends(get_current_agent),
):
    chosen_code = payload.code_type.strip().upper()
    if not chosen_code:
        raise HTTPException(status_code=400, detail="Type de position requis.")

    motif_val = " ".join((payload.motif or "").strip().split())
    if not motif_val:
        raise HTTPException(status_code=400, detail="Le motif est obligatoire.")

    d_start = (payload.date_debut or date.today()).isoformat()
    d_end = (payload.date_fin or date.fromisoformat(d_start)).isoformat()

    with db_manager.connect(immediate=True) as conn:
        id_titulaire_effectif, sup_en_cours = _resoudre_acces_et_titulaire(conn, agent)
        _verifier_droit_planning(sup_en_cours)

        conn.row_factory = sqlite3.Row
        cur = conn.cursor()

        intitule_val = " ".join((payload.intitule or "").strip().split()) or None
        emplacement_val = (
            valider_emplacement_local(cur, payload.emplacement)
            if (payload.emplacement or "").strip()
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
                WHERE id_agent = ? AND date_debut >= ? AND date_fin <= ?
                  AND UPPER(TRIM(COALESCE(statut_global, ''))) = 'VALIDE';
                """,
                (aid, d_start, d_end),
            )
            cur.execute(
                """
                UPDATE positions_administratives
                SET date_fin = ?, date_derniere_modif = CURRENT_TIMESTAMP
                WHERE id_agent = ? AND date_debut < ? AND date_fin >= ?
                  AND UPPER(TRIM(COALESCE(statut_global, ''))) = 'VALIDE';
                """,
                (prev_day, aid, d_start, d_start),
            )
            cur.execute(
                """
                INSERT INTO positions_administratives (
                    id_agent, id_type_position, date_debut, demi_journee_debut,
                    date_fin, demi_journee_fin, intitule, emplacement, motif,
                    statut_global, etape_courante, saisi_par
                )
                VALUES (?, ?, ?, 'MATIN', ?, 'APRES_MIDI', ?, ?, ?, 'VALIDE', 1, ?);
                """,
                (aid, id_tp, d_start, d_end, intitule_val, emplacement_val, motif_val, agent["id_agent"]),
            )
            count_created += 1

        log_audit(
            cur,
            id_auteur=agent["id_agent"],
            type_action="MODIF_PLANNING",
            cible_table="positions_administratives",
            id_enregistrement_cible=None,
            anciennes_valeurs=None,
            nouvelles_valeurs={
                "id_type_position": id_tp, "date_debut": d_start, "date_fin": d_end,
                "intitule": intitule_val, "emplacement": emplacement_val,
                "motif": motif_val, "agents": agent_ids,
            },
            details=f"code={chosen_code}, agents={len(agent_ids)}, {d_start}..{d_end}, lieu={emplacement_val or '-'}",
        )

    return {"updated": True, "count": count_created}


@router.post("/api/manager/delegation")
def create_manager_delegation(
    payload: ManagerDelegationRequest,
    agent: dict = Depends(get_current_agent),
):
    if payload.date_fin < payload.date_debut:
        raise HTTPException(status_code=400, detail="La date de fin doit être supérieure ou égale à la date de début.")

    with db_manager.connect(immediate=True) as conn:
        id_titulaire_effectif, sup_en_cours = _resoudre_acces_et_titulaire(conn, agent)
        if sup_en_cours is not None:
            raise HTTPException(status_code=403, detail="Un suppléant ne peut pas redéléguer la suppléance.")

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
                id_titulaire_effectif, payload.id_suppleant,
                payload.date_debut.isoformat(), payload.date_fin.isoformat(),
                1 if payload.deleguer_droits else 0,
                1 if payload.deleguer_droits else 0,
            ),
        )
        log_audit(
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

    return {
        "activated": True,
        "suppleant_nom_complet": f"{sup['prenom'] or ''} {sup['nom'] or ''}".strip(),
        "date_debut": payload.date_debut.isoformat(),
        "date_fin": payload.date_fin.isoformat(),
        "deleguer_droits": payload.deleguer_droits,
    }