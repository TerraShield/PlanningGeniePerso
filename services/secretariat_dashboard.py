"""Read-only Secretariat dashboard calculations."""

import sqlite3
from datetime import date, timedelta


def _is_exceptional_position(row: sqlite3.Row) -> bool:
    values = (
        str(row["code_type"] or "").upper(),
        str(row["categorie"] or "").upper(),
        str(row["type_libelle"] or "").upper(),
    )
    return any("EXCEPTIONNEL" in value or "EXCEP" in value for value in values)


def _half_day_index(day: date, half_day: str | None) -> int:
    value = str(half_day or "MATIN").strip().upper()
    return day.toordinal() * 2 + int(value in {"APRES_MIDI", "APRES-MIDI", "PM"})


def _covers_half_day(position: sqlite3.Row, target: date, half_day: str) -> bool:
    start = date.fromisoformat(str(position["date_debut"])[:10])
    end = date.fromisoformat(str(position["date_fin"])[:10])
    if target < start or target > end:
        return False
    start_half = str(position["demi_journee_debut"] or "MATIN").strip().upper()
    end_half = str(position["demi_journee_fin"] or "APRES_MIDI").strip().upper()
    return not (
        (target == start and half_day == "MATIN" and start_half in {"APRES_MIDI", "APRES-MIDI", "PM"})
        or (target == end and half_day == "APRES_MIDI" and end_half == "MATIN")
    )


def _counts_for_meal(position: sqlite3.Row) -> bool:
    code = str(position["code_type"] or "").strip().upper()
    location = str(position["emplacement"] or "").strip().upper()
    if code == "PRESENT":
        return True
    return code == "STAGE" and any(keyword in location for keyword in ("ANGERS", "BASE"))


def build_secretariat_dashboard(
    conn: sqlite3.Connection,
    *,
    agent: dict,
    month: str | None = None,
    service_id: int | None = None,
    search: str | None = None,
    today: date | None = None,
) -> dict:
    """Build the read model using the caller's connection and authenticated user."""
    conn.row_factory = sqlite3.Row
    today_dt = today or date.today()
    if month:
        try:
            year, month_number = map(int, month.split("-"))
            if len(month) != 7 or month[4] != "-":
                raise ValueError
            month_start = date(year, month_number, 1)
        except ValueError as exc:
            raise ValueError("Format de mois invalide (attendu : YYYY-MM).") from exc
    else:
        year, month_number = today_dt.year, today_dt.month
        month_start = date(year, month_number, 1)

    next_month = date(year + (month_number == 12), 1 if month_number == 12 else month_number + 1, 1)
    month_end = next_month - timedelta(days=1)
    next_monday = today_dt + timedelta(days=7 - today_dt.weekday())
    s1_friday = next_monday + timedelta(days=4)
    window_start = min(month_start, next_monday).isoformat()
    window_end = max(month_end, s1_friday).isoformat()

    services = [dict(row) for row in conn.execute(
        "SELECT id_service, nom_service, code_section FROM services ORDER BY nom_service, code_section;"
    ).fetchall()]
    grades = [dict(row) for row in conn.execute(
        "SELECT id_grade, code_grade, libelle, categorie, ordre_hierarchique FROM grades ORDER BY ordre_hierarchique DESC, libelle;"
    ).fetchall()]
    types_positions = [dict(row) for row in conn.execute(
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
    ).fetchall()]

    agent_sql = """
        SELECT a.id_agent, a.matricule, a.login_windows, a.nom, a.prenom,
               a.id_service, a.id_responsable_n1, COALESCE(a.actif, 1) AS actif,
               s.nom_service, s.code_section,
               a.id_grade, g.code_grade, g.libelle AS libelle_grade,
               g.categorie AS categorie_grade, g.ordre_hierarchique AS ordre_grade,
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
            AND (a.nom LIKE ? OR a.prenom LIKE ? OR COALESCE(a.matricule, '') LIKE ?
                 OR a.login_windows LIKE ? OR COALESCE(s.nom_service, '') LIKE ?
                 OR COALESCE(s.code_section, '') LIKE ? OR COALESCE(g.code_grade, '') LIKE ?
                 OR COALESCE(g.libelle, '') LIKE ?)
        """
        params.extend([like] * 8)
    agent_sql += " ORDER BY COALESCE(s.nom_service, ''), COALESCE(g.ordre_hierarchique, -1) DESC, a.nom, a.prenom;"
    agents = conn.execute(agent_sql, tuple(params)).fetchall()
    agent_ids = [int(row["id_agent"]) for row in agents]

    positions: list[sqlite3.Row] = []
    exclusions_by_day: dict[str, set[int]] = {}
    if agent_ids:
        placeholders = ",".join("?" for _ in agent_ids)
        positions = conn.execute(
            f"""
            SELECT p.id_position, p.id_agent, p.id_type_position,
                   tp.code_type, tp.libelle AS type_libelle, tp.categorie, tp.couleur_hex,
                   p.date_debut, p.demi_journee_debut, p.date_fin, p.demi_journee_fin,
                   p.emplacement, p.motif, p.statut_global,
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
              AND UPPER(TRIM(COALESCE(p.statut_global, ''))) NOT IN
                  ('REFUSE', 'REFUSEE', 'REFUSÉ', 'REFUSÉE', 'ANNULE', 'ANNULEE', 'ANNULÉ', 'ANNULÉE')
              AND UPPER(COALESCE(p.statut_global, '')) NOT LIKE '%A REVOIR%'
              AND UPPER(COALESCE(p.statut_global, '')) NOT LIKE '%À REVOIR%'
              AND UPPER(tp.code_type) NOT LIKE '%A REVOIR%'
              AND UPPER(tp.code_type) NOT LIKE '%A_REVOIR%'
              AND UPPER(tp.libelle) NOT LIKE '%À REVOIR%'
              AND UPPER(tp.libelle) NOT LIKE '%A REVOIR%'
              AND (UPPER(tp.code_type) NOT LIKE '%EXCEP%'
                   AND UPPER(COALESCE(tp.categorie, '')) NOT LIKE '%EXCEP%'
                   AND UPPER(tp.libelle) NOT LIKE '%EXCEPTIONNEL%'
                   OR UPPER(TRIM(COALESCE(p.statut_global, ''))) IN ('VALIDE', 'VALIDEE', 'VALIDÉ', 'VALIDÉE'))
            ORDER BY p.date_debut ASC, p.id_position ASC;
            """,
            (*agent_ids, window_end, window_start),
        ).fetchall()
        exclusions = conn.execute(
            f"SELECT id_agent, date_jour FROM repas_exclusions WHERE id_agent IN ({placeholders}) AND date_jour BETWEEN ? AND ?;",
            (*agent_ids, next_monday.isoformat(), s1_friday.isoformat()),
        ).fetchall()
        for row in exclusions:
            exclusions_by_day.setdefault(str(row["date_jour"])[:10], set()).add(int(row["id_agent"]))

    weekdays = ("Lundi", "Mardi", "Mercredi", "Jeudi", "Vendredi")
    rationnaire_s1 = []
    for offset, label in enumerate(weekdays):
        day_dt = next_monday + timedelta(days=offset)
        day_iso = day_dt.isoformat()
        excluded = exclusions_by_day.get(day_iso, set())
        meals = 0
        non_meals = 0
        for person in agents:
            person_id = int(person["id_agent"])
            if person_id in excluded:
                non_meals += 1
                continue
            day_positions = [p for p in positions if int(p["id_agent"]) == person_id and _covers_half_day(p, day_dt, "MATIN")]
            if not day_positions or _counts_for_meal(day_positions[-1]):
                meals += 1
            else:
                non_meals += 1
        rationnaire_s1.append({
            "jour": label,
            "date": day_iso,
            "effectif_total": len(agents),
            "taux_presence": round(meals / len(agents) * 100) if agents else 0,
            "repas_prevus": meals,
            "non_mangeants": non_meals,
        })

    anomalies = []
    by_agent: dict[int, list[sqlite3.Row]] = {}
    for position in positions:
        by_agent.setdefault(int(position["id_agent"]), []).append(position)
    for person_id, rows in by_agent.items():
        for i, first in enumerate(rows):
            for second in rows[i + 1:]:
                if _is_exceptional_position(first) or _is_exceptional_position(second):
                    continue
                first_start = _half_day_index(date.fromisoformat(str(first["date_debut"])[:10]), first["demi_journee_debut"])
                first_end = _half_day_index(date.fromisoformat(str(first["date_fin"])[:10]), first["demi_journee_fin"])
                second_start = _half_day_index(date.fromisoformat(str(second["date_debut"])[:10]), second["demi_journee_debut"])
                second_end = _half_day_index(date.fromisoformat(str(second["date_fin"])[:10]), second["demi_journee_fin"])
                if first_start <= second_end and first_end >= second_start:
                    anomalies.append({
                        "type": "CHEVAUCHEMENT",
                        "id_agent": person_id,
                        "agent": f"{(first['agent_grade'] + ' ') if first['agent_grade'] else ''}{first['agent_prenom'] or ''} {first['agent_nom'] or ''}".strip(),
                        "grade": first["agent_grade"],
                        "service": first["nom_service"] or first["code_section"] or "Non affecté",
                        "detail": (
                            f"Conflit entre {first['type_libelle'] or first['code_type']} "
                            f"({first['date_debut']} -> {first['date_fin']}) et "
                            f"{second['type_libelle'] or second['code_type']} "
                            f"({second['date_debut']} -> {second['date_fin']})"
                        ),
                    })

    month_positions = [p for p in positions if str(p["date_debut"])[:10] <= month_end.isoformat() and str(p["date_fin"])[:10] >= month_start.isoformat()]
    return {
        "month": f"{year:04d}-{month_number:02d}",
        "user": {
            key: agent.get(key)
            for key in (
                "id_agent", "nom", "prenom", "code_role", "libelle_role",
                "acces_admin", "peut_valider", "vue_globale",
            )
        },
        "services": services,
        "grades": grades,
        "types_positions": types_positions,
        "agents": [dict(row) for row in agents],
        "positions": [dict(row) for row in month_positions],
        "rationnaire_s1": rationnaire_s1,
        "anomalies": anomalies,
    }
