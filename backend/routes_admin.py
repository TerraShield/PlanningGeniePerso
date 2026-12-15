import csv
import io
import sqlite3
from datetime import date, datetime

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile

from .core import (
    db_manager,
    get_current_agent,
    get_grades_referentiel,
    log_audit,
    norm_key,
    verifier_acces_admin,
)

router = APIRouter()


@router.post("/api/admin/agents/import-csv")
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

    with db_manager.connect(immediate=True) as conn:
        verifier_acces_admin(agent)
        conn.row_factory = sqlite3.Row
        cur = conn.cursor()

        grades_map: dict[str, int] = {}
        valid_grade_ids: set[int] = set()
        for g in cur.execute("SELECT id_grade, code_grade, libelle FROM grades").fetchall():
            gid = int(g["id_grade"])
            valid_grade_ids.add(gid)
            if g["code_grade"]:
                grades_map[norm_key(g["code_grade"])] = gid
            if g["libelle"]:
                grades_map[norm_key(g["libelle"])] = gid

        roles_map: dict[str, int] = {}
        valid_role_ids: set[int] = set()
        for r in cur.execute("SELECT id_role, code_role, libelle FROM roles").fetchall():
            rid = int(r["id_role"])
            valid_role_ids.add(rid)
            if r["code_role"]:
                roles_map[norm_key(r["code_role"])] = rid
            if r["libelle"]:
                roles_map[norm_key(r["libelle"])] = rid

        default_role_id = roles_map.get("agent") or (next(iter(valid_role_ids)) if valid_role_ids else None)

        services_map: dict[str, int] = {}
        valid_service_ids: set[int] = set()
        for s in cur.execute("SELECT id_service, code_section FROM services").fetchall():
            sid = int(s["id_service"])
            valid_service_ids.add(sid)
            if s["code_section"]:
                services_map[norm_key(s["code_section"])] = sid

        all_agents = cur.execute(
            "SELECT id_agent, matricule, login_windows, nom, prenom FROM agents"
        ).fetchall()
        n1_map: dict[str, int] = {}
        valid_agent_ids: set[int] = set()
        for ag in all_agents:
            aid = int(ag["id_agent"])
            valid_agent_ids.add(aid)
            if ag["login_windows"]:
                n1_map[norm_key(ag["login_windows"])] = aid
            if ag["matricule"]:
                n1_map[norm_key(ag["matricule"])] = aid
            np = norm_key(f"{ag['nom'] or ''} {ag['prenom'] or ''}")
            pn = norm_key(f"{ag['prenom'] or ''} {ag['nom'] or ''}")
            if np:
                n1_map[np] = aid
            if pn and pn not in n1_map:
                n1_map[pn] = aid

        for idx, raw_row in enumerate(reader, start=2):
            row = {norm_key(k): (v or "").strip() for k, v in raw_row.items() if k is not None}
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

            grade_raw = row.get("code_grade") or row.get("grade") or row.get("libelle_grade") or row.get("id_grade") or ""
            id_grade = None
            if grade_raw:
                id_grade = grades_map.get(norm_key(grade_raw))
                if id_grade is None and grade_raw.isdigit() and int(grade_raw) in valid_grade_ids:
                    id_grade = int(grade_raw)
                if id_grade is None:
                    errors.append(f"Ligne {idx} : grade '{grade_raw}' introuvable.")

            role_raw = row.get("code_role") or row.get("role") or row.get("profil") or row.get("id_role") or ""
            id_role = None
            if role_raw:
                id_role = roles_map.get(norm_key(role_raw))
                if id_role is None and role_raw.isdigit() and int(role_raw) in valid_role_ids:
                    id_role = int(role_raw)
                if id_role is None:
                    errors.append(f"Ligne {idx} : rôle '{role_raw}' introuvable (rôle par défaut appliqué).")
            if id_role is None:
                id_role = default_role_id

            section_raw = row.get("code_section") or row.get("section") or row.get("service") or row.get("id_service") or ""
            id_service = None
            if section_raw:
                id_service = services_map.get(norm_key(section_raw))
                if id_service is None and section_raw.isdigit() and int(section_raw) in valid_service_ids:
                    id_service = int(section_raw)
                if id_service is None:
                    errors.append(f"Ligne {idx} : section/service '{section_raw}' introuvable.")

            n1_raw = row.get("responsable_n1") or row.get("superieur_n1") or row.get("n1") or row.get("id_responsable_n1") or ""
            id_n1 = None
            if n1_raw:
                id_n1 = n1_map.get(norm_key(n1_raw))
                if id_n1 is None and n1_raw.isdigit() and int(n1_raw) in valid_agent_ids:
                    id_n1 = int(n1_raw)
                if id_n1 is None:
                    errors.append(f"Ligne {idx} : responsable N+1 '{n1_raw}' introuvable.")

            actif_raw = norm_key(row.get("actif") or "1")
            actif = 0 if actif_raw in {"0", "false", "non", "inactif"} else 1

            existing = cur.execute(
                "SELECT id_agent FROM agents WHERE LOWER(login_windows) = LOWER(?)",
                (login_win,),
            ).fetchone()

            if existing:
                cur.execute(
                    """
                    UPDATE agents
                    SET matricule = COALESCE(?, matricule), nom = ?, prenom = ?,
                        email = COALESCE(?, email), id_grade = COALESCE(?, id_grade),
                        id_role = COALESCE(?, id_role),
                        id_service = COALESCE(?, id_service), id_responsable_n1 = ?, actif = ?
                    WHERE id_agent = ?
                    """,
                    (matricule, nom, prenom, email, id_grade, id_role, id_service, id_n1, actif, existing["id_agent"]),
                )
                updated += 1
            else:
                cur.execute(
                    """
                    INSERT INTO agents (
                        matricule, login_windows, nom, prenom, email,
                        id_grade, id_role, id_service, id_responsable_n1, actif, date_import
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (matricule, login_win, nom, prenom, email, id_grade, id_role, id_service, id_n1, actif, now_str),
                )
                new_id = cur.lastrowid
                if new_id:
                    valid_agent_ids.add(int(new_id))
                    n1_map[norm_key(login_win)] = int(new_id)
                    if matricule:
                        n1_map[norm_key(matricule)] = int(new_id)
                    n1_map[norm_key(f"{nom} {prenom}")] = int(new_id)
                created += 1

        log_audit(
            cur,
            id_auteur=agent["id_agent"],
            type_action="IMPORT_CSV",
            cible_table="agents",
            id_enregistrement_cible=None,
            anciennes_valeurs=None,
            nouvelles_valeurs={"created": created, "updated": updated, "errors_count": len(errors)},
            details=f"Import CSV agents ({file.filename}) : +{created}, maj={updated}, erreurs={len(errors)}",
        )

    return {"status": "ok", "created": created, "updated": updated, "errors": errors}


@router.get("/api/admin/dashboard")
def get_admin_dashboard(agent: dict = Depends(get_current_agent)):
    today_iso = date.today().isoformat()

    with db_manager.connect() as conn:
        verifier_acces_admin(agent)
        conn.row_factory = sqlite3.Row
        cur = conn.cursor()

        grades_ref = get_grades_referentiel(conn)

        agents_rows = [
            dict(r)
            for r in cur.execute(
                """
                SELECT a.id_agent, a.matricule, a.login_windows, a.nom, a.prenom,
                       a.id_grade, g.code_grade, g.libelle AS libelle_grade,
                       g.categorie AS categorie_grade, g.ordre_hierarchique,
                       a.id_responsable_n1, a.id_service, COALESCE(a.actif, 1) AS actif,
                       s.code_section AS code_section,
                       COALESCE(r.code_role, 'AGENT') AS code_role,
                       COALESCE(r.libelle, 'Agent') AS libelle_role,
                       (n1.nom || ' ' || n1.prenom) AS superieur_n1
                FROM agents a
                LEFT JOIN grades g ON a.id_grade = g.id_grade
                LEFT JOIN services s ON a.id_service = s.id_service
                LEFT JOIN roles r ON a.id_role = r.id_role
                LEFT JOIN agents n1 ON a.id_responsable_n1 = n1.id_agent
                ORDER BY COALESCE(g.ordre_hierarchique, -1) DESC, a.nom, a.prenom;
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

        absence_requests = [
            dict(r)
            for r in cur.execute(
                """
                SELECT p.id_position, p.id_agent, a.nom AS agent_nom, a.prenom AS agent_prenom,
                       a.login_windows, tp.code_type, tp.libelle AS type_libelle, tp.categorie,
                       p.date_debut, p.date_fin, p.motif, p.statut_global, p.date_saisie,
                       p.date_derniere_modif, v.nom AS valideur_nom, v.prenom AS valideur_prenom
                FROM positions_administratives p
                JOIN agents a ON p.id_agent = a.id_agent
                JOIN types_positions tp ON p.id_type_position = tp.id_type_position
                LEFT JOIN validations_suivi vs
                       ON vs.id_position = p.id_position AND vs.ordre_etape = COALESCE(p.etape_courante, 1)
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

        total_effectifs_row = cur.execute(
            "SELECT COUNT(*) AS cnt FROM agents WHERE COALESCE(actif, 1) = 1;"
        ).fetchone()
        vue_globale_effectifs = int(total_effectifs_row["cnt"] if total_effectifs_row else 0)

        active_pos_rows = cur.execute(
            """
            SELECT p.id_agent,
                   UPPER(COALESCE(tp.code_type, '')) AS code_type,
                   UPPER(COALESCE(tp.categorie, '')) AS categorie,
                   UPPER(COALESCE(tp.libelle, '')) AS libelle
            FROM positions_administratives p
            JOIN agents a ON p.id_agent = a.id_agent
            JOIN types_positions tp ON p.id_type_position = tp.id_type_position
            WHERE COALESCE(a.actif, 1) = 1
              AND p.date_debut <= ? AND p.date_fin >= ?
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
        "grades": grades_ref,
        "agents": agents_rows,
        "types_positions": types_positions,
        "absence_requests": absence_requests,
        "audit": audit_rows,
    }