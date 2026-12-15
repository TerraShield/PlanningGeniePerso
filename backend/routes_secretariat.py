import sqlite3
from datetime import date, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query

from .core import (
    db_manager,
    enrichir_agent_avec_grade,
    ensure_lieux_schema,
    est_mangeant,
    est_type_exceptionnel,
    get_current_secretariat,
    get_grades_referentiel,
    half_day_index,
    position_couvre_demi_journee,
)

router = APIRouter()


@router.get("/api/secretariat/overview")
def get_secretariat_overview(
    month: Optional[str] = Query(default=None, description="Format YYYY-MM"),
    service_id: Optional[int] = Query(default=None),
    search: Optional[str] = Query(default=None),
    agent: dict = Depends(get_current_secretariat),
):
    today_dt = date.today()
    if month:
        try:
            year, m = map(int, month.split("-"))
            month_start = date(year, m, 1)
        except ValueError:
            raise HTTPException(status_code=400, detail="Format de mois invalide (attendu : YYYY-MM).")
    else:
        year, m = today_dt.year, today_dt.month
        month_start = date(year, m, 1)

    month_end_excl = date(year + 1, 1, 1) if m == 12 else date(year, m + 1, 1)
    month_end = month_end_excl - timedelta(days=1)

    next_monday = today_dt + timedelta(days=(7 - today_dt.weekday()))
    s1_friday = next_monday + timedelta(days=4)

    window_start = min(month_start, next_monday).isoformat()
    window_end = max(month_end, s1_friday).isoformat()

    with db_manager.connect() as conn:
        conn.row_factory = sqlite3.Row
        ensure_lieux_schema(conn)
        cur = conn.cursor()

        enrichir_agent_avec_grade(conn, agent)
        grades_ref = get_grades_referentiel(conn)

        services = [
            dict(r)
            for r in cur.execute(
                "SELECT id_service, nom_service, code_section FROM services ORDER BY nom_service, code_section;"
            ).fetchall()
        ]

        types_positions = [
            dict(r)
            for r in cur.execute(
                """
                SELECT id_type_position, code_type, libelle, categorie, couleur_hex,
                       compte_rationnaire, necessite_validation
                FROM types_positions
                WHERE COALESCE(actif, 1) = 1
                  AND UPPER(code_type) NOT LIKE '%A REVOIR%'
                  AND UPPER(code_type) NOT LIKE '%A_REVOIR%'
                  AND UPPER(libelle) NOT LIKE '%À REVOIR%'
                  AND UPPER(libelle) NOT LIKE '%A REVOIR%'
                ORDER BY id_type_position;
                """
            ).fetchall()
        ]

        agent_sql = """
            SELECT a.id_agent, a.matricule, a.login_windows, a.nom, a.prenom, a.email,
                   a.id_grade, g.code_grade, g.libelle AS libelle_grade,
                   g.categorie AS categorie_grade, g.ordre_hierarchique,
                   a.id_service, a.id_responsable_n1, COALESCE(a.actif, 1) AS actif,
                   s.nom_service, s.code_section,
                   COALESCE(r.code_role, 'AGENT') AS code_role,
                   COALESCE(r.libelle, 'Agent') AS libelle_role,
                   (n1.prenom || ' ' || n1.nom) AS responsable_n1_nom
            FROM agents a
            LEFT JOIN grades g ON a.id_grade = g.id_grade
            LEFT JOIN services s ON a.id_service = s.id_service
            LEFT JOIN roles r ON a.id_role = r.id_role
            LEFT JOIN agents n1 ON a.id_responsable_n1 = n1.id_agent
            WHERE COALESCE(a.actif, 1) = 1
        """
        params: list = []

        if service_id is not None:
            agent_sql += " AND a.id_service = ?"
            params.append(service_id)

        if search and search.strip():
            like = f"%{search.strip()}%"
            agent_sql += """
                AND (
                    a.nom LIKE ? OR a.prenom LIKE ?
                    OR COALESCE(a.matricule, '') LIKE ? OR a.login_windows LIKE ?
                    OR COALESCE(g.code_grade, '') LIKE ? OR COALESCE(g.libelle, '') LIKE ?
                    OR COALESCE(s.nom_service, '') LIKE ? OR COALESCE(s.code_section, '') LIKE ?
                )
            """
            params.extend([like, like, like, like, like, like, like, like])

        agent_sql += " ORDER BY COALESCE(s.nom_service, ''), COALESCE(g.ordre_hierarchique, -1) DESC, a.nom, a.prenom;"

        agents_rows = [dict(r) for r in cur.execute(agent_sql, tuple(params)).fetchall()]
        agent_ids = [int(a["id_agent"]) for a in agents_rows]

        positions_all: list[dict] = []
        excluded_meals_by_day: dict[str, set[int]] = {}

        if agent_ids:
            placeholders = ",".join("?" for _ in agent_ids)
            pos_rows = cur.execute(
                f"""
                SELECT p.id_position, p.id_agent, p.id_type_position,
                       tp.code_type, tp.libelle AS type_libelle, tp.categorie, tp.couleur_hex,
                       p.date_debut, p.demi_journee_debut, p.date_fin, p.demi_journee_fin,
                       p.intitule, p.emplacement, p.motif, p.statut_global,
                       a.nom AS agent_nom, a.prenom AS agent_prenom, a.matricule AS agent_matricule,
                       g.code_grade AS agent_code_grade, g.libelle AS agent_grade,
                       s.nom_service, s.code_section
                FROM positions_administratives p
                JOIN types_positions tp ON p.id_type_position = tp.id_type_position
                JOIN agents a ON p.id_agent = a.id_agent
                LEFT JOIN grades g ON a.id_grade = g.id_grade
                LEFT JOIN services s ON a.id_service = s.id_service
                WHERE p.id_agent IN ({placeholders})
                  AND p.date_debut <= ? AND p.date_fin >= ?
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
                ORDER BY p.date_debut ASC, p.id_position ASC;
                """,
                (*agent_ids, window_end, window_start),
            ).fetchall()
            positions_all = [dict(r) for r in pos_rows]

            rep_rows = cur.execute(
                f"""
                SELECT id_agent, date_jour
                FROM repas_exclusions
                WHERE id_agent IN ({placeholders}) AND date_jour BETWEEN ? AND ?;
                """,
                (*agent_ids, next_monday.isoformat(), s1_friday.isoformat()),
            ).fetchall()
            for r in rep_rows:
                excluded_meals_by_day.setdefault(str(r["date_jour"])[:10], set()).add(
                    int(r["id_agent"])
                )

        jours_fr = ["Lundi", "Mardi", "Mercredi", "Jeudi", "Vendredi"]
        rationnaire_s1 = []
        total_effectif = len(agents_rows)

        for idx, nom_jour in enumerate(jours_fr):
            day_dt = next_monday + timedelta(days=idx)
            day_str = day_dt.isoformat()
            excl_ids = excluded_meals_by_day.get(day_str, set())
            nb_mangeants = 0
            nb_non_mangeants = 0

            for ag in agents_rows:
                aid = int(ag["id_agent"])
                if aid in excl_ids:
                    nb_non_mangeants += 1
                    continue

                ag_day_pos = [
                    p
                    for p in positions_all
                    if int(p["id_agent"]) == aid
                    and position_couvre_demi_journee(p, day_dt, "MATIN")
                ]
                if not ag_day_pos:
                    nb_mangeants += 1
                    continue

                last_p = ag_day_pos[-1]
                if est_mangeant(
                    last_p.get("code_type") or "",
                    last_p.get("type_libelle") or "",
                    last_p.get("emplacement"),
                ):
                    nb_mangeants += 1
                else:
                    nb_non_mangeants += 1

            taux_presence = round((nb_mangeants / total_effectif) * 100) if total_effectif > 0 else 0
            rationnaire_s1.append(
                {
                    "jour": nom_jour,
                    "date": day_str,
                    "effectif_total": total_effectif,
                    "taux_presence": taux_presence,
                    "repas_prevus": nb_mangeants,
                    "non_mangeants": nb_non_mangeants,
                }
            )

        anomalies = []
        by_agent: dict[int, list[dict]] = {}
        for p in positions_all:
            by_agent.setdefault(int(p["id_agent"]), []).append(p)

        for aid, ag_pos in by_agent.items():
            for i in range(len(ag_pos)):
                for j in range(i + 1, len(ag_pos)):
                    p1, p2 = ag_pos[i], ag_pos[j]
                    if est_type_exceptionnel(
                        p1.get("code_type") or "", p1.get("categorie"), p1.get("type_libelle")
                    ) or est_type_exceptionnel(
                        p2.get("code_type") or "", p2.get("categorie"), p2.get("type_libelle")
                    ):
                        continue

                    s1 = half_day_index(date.fromisoformat(str(p1["date_debut"])[:10]), p1.get("demi_journee_debut"))
                    e1 = half_day_index(date.fromisoformat(str(p1["date_fin"])[:10]), p1.get("demi_journee_fin"))
                    s2 = half_day_index(date.fromisoformat(str(p2["date_debut"])[:10]), p2.get("demi_journee_debut"))
                    e2 = half_day_index(date.fromisoformat(str(p2["date_fin"])[:10]), p2.get("demi_journee_fin"))

                    if s1 <= e2 and e1 >= s2:
                        grade_prefix = f"{p1.get('agent_grade')} " if p1.get("agent_grade") else ""
                        agent_label = f"{grade_prefix}{p1.get('agent_prenom') or ''} {p1.get('agent_nom') or ''}".strip()
                        anomalies.append(
                            {
                                "type": "CHEVAUCHEMENT",
                                "id_agent": aid,
                                "agent": agent_label,
                                "grade": p1.get("agent_grade"),
                                "service": p1.get("nom_service") or p1.get("code_section") or "Non affecté",
                                "detail": (
                                    f"Conflit entre {p1.get('type_libelle') or p1.get('code_type')} "
                                    f"({p1.get('date_debut')} -> {p1.get('date_fin')}) et "
                                    f"{p2.get('type_libelle') or p2.get('code_type')} "
                                    f"({p2.get('date_debut')} -> {p2.get('date_fin')})"
                                ),
                            }
                        )

        month_positions = [
            p
            for p in positions_all
            if str(p["date_debut"])[:10] <= month_end.isoformat()
            and str(p["date_fin"])[:10] >= month_start.isoformat()
        ]

    return {
        "month": f"{year:04d}-{m:02d}",
        "user": {k: v for k, v in agent.items() if k != "_session_info"},
        "grades": grades_ref,
        "services": services,
        "types_positions": types_positions,
        "agents": agents_rows,
        "positions": month_positions,
        "rationnaire_s1": rationnaire_s1,
        "anomalies": anomalies,
    }