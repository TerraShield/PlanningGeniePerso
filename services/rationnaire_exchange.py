"""CSV/XLSX rationnaire exchange: one week per export, legacy multi-week imports supported."""

import csv
import copy
import io
import json
import re
import sqlite3
import unicodedata
from datetime import date, datetime, timedelta
from pathlib import Path

from openpyxl import load_workbook
from openpyxl.cell.cell import MergedCell
from openpyxl.utils import get_column_letter

from services.manager_rationnaire import _next_week_monday, _rationnaire_agents_by_day


RATIONNAIRE_TEMPLATE = Path(__file__).resolve().parents[1] / "templates" / "EffectifRationnaire.xlsx"
ROSTER_START = 9
ROSTER_END = 19
TOTAL_ROW = 20
DAY_NAMES = ("Lundi", "Mardi", "Mercredi", "Jeudi", "Vendredi", "Samedi", "Dimanche")
MEAL_HEADERS = tuple(
    f"{day.lower()}_{meal.lower()}"
    for day in DAY_NAMES
    for meal in ("Midi", "Soir")
)
DATE_RANGE_RE = re.compile(r"du\s*(\d{2}/\d{2}/\d{4})\s+au\s+(\d{2}/\d{2}/\d{4})", re.I)
WEEK_RE = re.compile(r"^(\d{4})\s*-\s*S\s*(\d{1,2})$", re.I)


def _norm(value) -> str:
    text = unicodedata.normalize("NFKD", str(value or ""))
    text = "".join(char for char in text if not unicodedata.combining(char))
    return re.sub(r"[^a-z0-9]+", "", text.casefold())


def _person_key(value) -> str:
    text = unicodedata.normalize("NFKD", str(value or ""))
    text = "".join(char for char in text if not unicodedata.combining(char))
    return " ".join(text.casefold().split())


def _two_week_period(today: date | None = None) -> tuple[date, date]:
    start = _next_week_monday(today or date.today())
    return start, start + timedelta(days=13)


def _iso_week_label(day: date) -> str:
    iso_year, iso_week, _ = day.isocalendar()
    return f"{iso_year}-S{iso_week:02d}"


def _week_start(value: str, row_number: int) -> date:
    match = WEEK_RE.fullmatch(str(value or "").strip())
    if not match:
        raise ValueError(f"Ligne {row_number} : la semaine doit être au format AAAA-Sxx.")
    try:
        return date.fromisocalendar(int(match.group(1)), int(match.group(2)), 1)
    except ValueError as exc:
        raise ValueError(f"Ligne {row_number} : semaine ISO invalide ({value}).") from exc


def _validate_two_weeks(week_starts: list[date], today: date | None = None) -> list[date]:
    unique = sorted(set(week_starts))
    reference_day = today or date.today()
    expected_start = _next_week_monday(reference_day)
    expected = [expected_start, expected_start + timedelta(days=7)]
    if unique != expected:
        raise ValueError(
            "Le fichier rationnaire doit couvrir exactement les deux semaines "
            "à partir du lundi suivant."
        )
    return unique

def _validate_csv_weeks(week_starts: list[date], today: date | None = None) -> list[date]:
    unique = sorted(set(week_starts))
    expected_start = _next_week_monday(today or date.today())
    one_week = [expected_start]
    legacy_two_weeks = [expected_start, expected_start + timedelta(days=7)]
    if unique not in (one_week, legacy_two_weeks):
        raise ValueError(
            "Le CSV rationnaire doit couvrir la semaine à partir du lundi suivant "
            "(les anciens fichiers de deux semaines restent acceptés)."
        )
    return unique


def _parse_value(value, row_number: int, header: str) -> int | None:
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, (int, float)) and value in (0, 1):
        return int(value)
    text = str(value).strip()
    if text in {"0", "1"}:
        return int(text)
    raise ValueError(f"Ligne {row_number} : {header} doit valoir 0, 1 ou être vide.")


def _meal_values(row: dict, row_number: int) -> dict[str, int | None]:
    result = {}
    for index, key in enumerate(MEAL_HEADERS):
        result[key] = _parse_value(row.get(key), row_number, key)
    for day_index, day_name in enumerate(DAY_NAMES):
        lunch = result[MEAL_HEADERS[day_index * 2]]
        dinner = result[MEAL_HEADERS[day_index * 2 + 1]]
        if (lunch is None) != (dinner is None):
            raise ValueError(
                f"Ligne {row_number} : Midi et Soir doivent être renseignés ensemble pour {day_name}."
            )
        if lunch is not None and lunch != dinner:
            raise ValueError(
                f"Ligne {row_number} : Midi et Soir sont contradictoires pour {day_name}."
            )
    return result


def _parse_csv(raw: bytes) -> list[dict]:
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError("Le CSV doit être encodé en UTF-8.") from exc
    records = list(csv.reader(io.StringIO(text), delimiter=";"))
    if not records:
        return []
    header_row = next(
        (index for index, values in enumerate(records) if "semaine" in {_norm(v) for v in values}),
        None,
    )
    if header_row is None:
        raise ValueError("Le CSV doit comporter une colonne Semaine.")
    raw_headers = [_norm(value) for value in records[header_row]]
    meal_header_map = {_norm(key): key for key in MEAL_HEADERS}
    canonical_headers = [
        meal_header_map.get(value, value)
        for value in raw_headers
    ]
    required = {"grade", "nom", "semaine", *MEAL_HEADERS}
    missing = required - set(canonical_headers)
    if missing:
        raise ValueError("Colonnes CSV manquantes : " + ", ".join(sorted(missing)) + ".")
    rows = []
    for line_number, values in enumerate(records[header_row + 1 :], start=header_row + 2):
        data = {
            canonical_headers[i]: values[i].strip() if i < len(values) else ""
            for i in range(len(canonical_headers))
        }
        if not any(data.values()):
            continue
        week_start = _week_start(data.get("semaine", ""), line_number)
        meals = _meal_values(data, line_number)
        if not data.get("nom", "").strip():
            if any(value is not None for value in meals.values()):
                raise ValueError(f"Ligne {line_number} : le nom est obligatoire si des repas sont renseignés.")
            continue
        rows.append(
            {
                "row": line_number,
                "week_start": week_start,
                "grade": data.get("grade", "").strip(),
                "nom": data.get("nom", "").strip(),
                "meals": meals,
            }
        )
    return rows


def _legacy_sheet_periods(workbook) -> list[date]:
    start = _next_week_monday(date.today())
    return [start + timedelta(days=7 * index) for index in range(len(workbook.worksheets))]


def _validate_xlsx_weeks(week_starts: list[date], today: date | None = None) -> list[date]:
    unique = sorted(set(week_starts))
    expected_start = _next_week_monday(today or date.today())
    accepted_periods = (
        [expected_start],
        [expected_start, expected_start + timedelta(days=7)],
    )
    if unique not in accepted_periods:
        raise ValueError(
            "Le XLSX rationnaire doit couvrir la semaine à partir du lundi suivant "
            "(les anciens classeurs de deux semaines restent acceptés)."
        )
    return unique


def _parse_xlsx(raw: bytes) -> list[dict]:
    try:
        workbook = load_workbook(io.BytesIO(raw), data_only=False, read_only=False, keep_links=False)
    except Exception as exc:
        raise ValueError("Classeur XLSX invalide ou illisible.") from exc
    if len(workbook.worksheets) not in (1, 2):
        raise ValueError("Le classeur doit contenir une ou deux feuilles hebdomadaires.")

    period_by_sheet = {}
    legacy = True
    for worksheet in workbook.worksheets:
        title = str(worksheet["B3"].value or "")
        match = DATE_RANGE_RE.search(title)
        if match:
            legacy = False
            try:
                start = datetime.strptime(match.group(1), "%d/%m/%Y").date()
                end = datetime.strptime(match.group(2), "%d/%m/%Y").date()
            except ValueError as exc:
                raise ValueError(f"Feuille {worksheet.title} : période invalide dans le titre.") from exc
            if start.weekday() != 0 or end != start + timedelta(days=6):
                raise ValueError(f"Feuille {worksheet.title} : la période doit être du lundi au dimanche.")
            period_by_sheet[worksheet.title] = start
    if legacy:
        starts = _legacy_sheet_periods(workbook)
        period_by_sheet = {
            sheet.title: starts[index]
            for index, sheet in enumerate(workbook.worksheets)
        }
    elif len(period_by_sheet) != len(workbook.worksheets):
        raise ValueError("Chaque feuille doit indiquer ses dates du lundi au dimanche.")

    ordered_starts = _validate_xlsx_weeks(list(period_by_sheet.values()))
    if len(period_by_sheet) != len(ordered_starts):
        raise ValueError("Chaque feuille doit représenter une semaine distincte.")
    if len(ordered_starts) == 2 and ordered_starts[1] - ordered_starts[0] != timedelta(days=7):
        raise ValueError("Les deux feuilles doivent représenter deux semaines consécutives.")

    rows = []
    for worksheet in workbook.worksheets:
        week_start = period_by_sheet[worksheet.title]
        formula_total_row = next(
            (
                row_number
                for row_number in range(ROSTER_START, worksheet.max_row + 1)
                if any(
                    isinstance(worksheet.cell(row_number, column).value, str)
                    and worksheet.cell(row_number, column).value.strip().upper().startswith("=SUM(")
                    for column in range(4, 18)
                )
            ),
            worksheet.max_row + 1,
        )
        for row_number in range(ROSTER_START, formula_total_row):
            grade = worksheet.cell(row_number, 2).value
            name = worksheet.cell(row_number, 3).value
            values = {
                key: worksheet.cell(row_number, 4 + index).value
                for index, key in enumerate(MEAL_HEADERS)
            }
            if not name and not grade and not any(value not in (None, "") for value in values.values()):
                continue
            meals = _meal_values(values, row_number)
            if not name:
                if any(value is not None for value in meals.values()):
                    raise ValueError(f"Feuille {worksheet.title}, ligne {row_number} : nom absent.")
                continue
            rows.append(
                {
                    "row": row_number,
                    "week_start": week_start,
                    "grade": str(grade or "").strip(),
                    "nom": str(name).strip(),
                    "meals": meals,
                }
            )
    return rows


def parse_rationnaire_upload(raw: bytes, filename: str) -> list[dict]:
    suffix = Path(filename).suffix.lower()
    if suffix == ".csv":
        rows = _parse_csv(raw)
        if rows:
            _validate_csv_weeks([row["week_start"] for row in rows])
    elif suffix == ".xlsx":
        rows = _parse_xlsx(raw)
    else:
        raise ValueError("Formats acceptés : .csv ou .xlsx.")
    if not rows:
        raise ValueError("Aucune ligne agent renseignée dans le fichier rationnaire.")
    return rows


def _load_agents(conn: sqlite3.Connection, agent_ids: list[int]) -> list[dict]:
    if not agent_ids:
        return []
    placeholders = ",".join("?" for _ in agent_ids)
    return [
        dict(row)
        for row in conn.execute(
            f"""SELECT a.id_agent,a.nom,a.prenom,g.code_grade,g.libelle AS grade_libelle
                FROM agents a LEFT JOIN grades g ON g.id_grade=a.id_grade
                WHERE a.id_agent IN ({placeholders}) AND COALESCE(a.actif,1)=1
                ORDER BY COALESCE(g.ordre_hierarchique,999),LOWER(a.nom),LOWER(a.prenom),a.id_agent""",
            agent_ids,
        ).fetchall()
    ]


def _resolve_agent(conn: sqlite3.Connection, row: dict) -> int:
    candidates = conn.execute(
        """SELECT a.id_agent,a.nom,g.code_grade,g.libelle AS grade_libelle
           FROM agents a LEFT JOIN grades g ON g.id_grade=a.id_grade
           WHERE COALESCE(a.actif,1)=1"""
    ).fetchall()
    matches = [
        agent
        for agent in candidates
        if _person_key(agent["nom"]) == _person_key(row["nom"])
        and (
            not row["grade"]
            or _norm(agent["code_grade"]) == _norm(row["grade"])
            or _norm(agent["grade_libelle"]) == _norm(row["grade"])
        )
    ]
    if len(matches) != 1:
        reason = "agent actif introuvable" if not matches else "nom/grade ambigus"
        raise ValueError(f"Ligne {row['row']} : {reason} ({row['nom']} {row['grade']}).")
    return int(matches[0]["id_agent"])


def stage_rationnaire_import(conn: sqlite3.Connection, rows: list[dict]) -> list[dict]:
    staged = []
    seen = set()
    for row in rows:
        agent_id = _resolve_agent(conn, row)
        week_key = (agent_id, row["week_start"])
        if week_key in seen:
            raise ValueError(f"Ligne {row['row']} : agent présent plusieurs fois dans la même semaine.")
        seen.add(week_key)
        daily = {}
        for day_index in range(7):
            lunch = row["meals"][MEAL_HEADERS[day_index * 2]]
            dinner = row["meals"][MEAL_HEADERS[day_index * 2 + 1]]
            if lunch is not None:
                day = row["week_start"] + timedelta(days=day_index)
                daily[day.isoformat()] = lunch
        staged.append({**row, "id_agent": agent_id, "daily": daily})
    return staged


def apply_rationnaire_import(
    conn: sqlite3.Connection, rows: list[dict], actor_id: int, filename: str
) -> dict:
    created = removed = unchanged = 0
    for row in rows:
        for day, eats in row["daily"].items():
            current = conn.execute(
                "SELECT id_exclusion,motif FROM repas_exclusions WHERE id_agent=? AND date_jour=?",
                (row["id_agent"], day),
            ).fetchone()
            if eats == 0 and current is None:
                cursor = conn.execute(
                    "INSERT INTO repas_exclusions(id_agent,date_jour,motif) VALUES(?,?,?)",
                    (row["id_agent"], day, f"Import rationnaire ({filename})"[:250]),
                )
                exclusion_id = int(cursor.lastrowid)
                after = {"id_agent": row["id_agent"], "date_jour": day, "non_mangeant": True}
                conn.execute(
                    """INSERT INTO historique_audit(id_auteur,type_action,cible_table,id_enregistrement_cible,
                       anciennes_valeurs,nouvelles_valeurs,details) VALUES(?, 'IMPORT_RATIONNAIRE',
                       'repas_exclusions', ?, NULL, ?, ?)""",
                    (actor_id, exclusion_id, json.dumps(after, ensure_ascii=False), f"Import rationnaire ({filename})."),
                )
                created += 1
            elif eats == 1 and current is not None:
                before = {"id_agent": row["id_agent"], "date_jour": day, "motif": current["motif"], "non_mangeant": True}
                conn.execute("DELETE FROM repas_exclusions WHERE id_exclusion=?", (current["id_exclusion"],))
                after = {"id_agent": row["id_agent"], "date_jour": day, "non_mangeant": False}
                conn.execute(
                    """INSERT INTO historique_audit(id_auteur,type_action,cible_table,id_enregistrement_cible,
                       anciennes_valeurs,nouvelles_valeurs,details) VALUES(?, 'IMPORT_RATIONNAIRE',
                       'repas_exclusions', ?, ?, ?, ?)""",
                    (actor_id, current["id_exclusion"], json.dumps(before, ensure_ascii=False),
                     json.dumps(after, ensure_ascii=False), f"Import rationnaire ({filename})."),
                )
                removed += 1
            else:
                unchanged += 1
    summary = {
        "agents_traites": len({row["id_agent"] for row in rows}),
        "exclusions_creees": created,
        "exclusions_retirees": removed,
        "jours_inchanges": unchanged,
    }
    conn.execute(
        """INSERT INTO historique_audit(id_auteur,type_action,cible_table,nouvelles_valeurs,details)
           VALUES(?, 'IMPORT_RATIONNAIRE', 'repas_exclusions', ?, ?)""",
        (actor_id, json.dumps(summary, ensure_ascii=False), f"Import rationnaire atomique ({filename})."),
    )
    return {"status": "ok", **summary}


def _scope_label(conn: sqlite3.Connection, agent_ids: list[int]) -> str:
    if not agent_ids:
        return "SANS-AGENT"
    placeholders = ",".join("?" for _ in agent_ids)
    rows = conn.execute(
        f"""SELECT DISTINCT COALESCE(NULLIF(TRIM(s.code_section),''),s.nom_service) AS label
            FROM agents a LEFT JOIN services s ON s.id_service=a.id_service
            WHERE a.id_agent IN ({placeholders}) AND COALESCE(a.actif,1)=1
              AND COALESCE(NULLIF(TRIM(s.code_section),''),s.nom_service,'')<>''
            ORDER BY label""",
        agent_ids,
    ).fetchall()
    labels = [str(row[0]).strip() for row in rows]
    if not labels:
        return "SANS-SECTION"
    return labels[0] if len(labels) == 1 else "MULTI"


def _agent_meal_data(conn: sqlite3.Connection, agent_ids: list[int], today: date) -> tuple[list[dict], list[date], dict, set]:
    conn.row_factory = sqlite3.Row
    agents = _load_agents(conn, agent_ids)
    start, _ = _two_week_period(today)
    days = [start + timedelta(days=offset) for offset in range(14)]
    eligible = _rationnaire_agents_by_day(conn, [int(agent["id_agent"]) for agent in agents], days[0], days[-1])
    excluded = set()
    if agents:
        ids = [int(agent["id_agent"]) for agent in agents]
        marks = ",".join("?" for _ in ids)
        rows = conn.execute(
            f"SELECT id_agent,date_jour FROM repas_exclusions WHERE id_agent IN ({marks}) AND date_jour BETWEEN ? AND ?",
            (*ids, days[0].isoformat(), days[-1].isoformat()),
        ).fetchall()
        excluded = {(int(row["id_agent"]), str(row["date_jour"])) for row in rows}
    return agents, days, eligible, excluded


def _sheet_week_title(start: date) -> str:
    return f"pour la semaine N°{start.isocalendar().week:02d} — du {start:%d/%m/%Y} au {(start + timedelta(days=6)):%d/%m/%Y}"


def _expand_sheet_for_agents(worksheet, agent_count: int) -> int:
    capacity = ROSTER_END - ROSTER_START + 1
    delta = max(0, agent_count - capacity)
    if delta:
        existing_merges = [str(rng) for rng in worksheet.merged_cells.ranges]
        worksheet.insert_rows(TOTAL_ROW, delta)
        for row_number in range(TOTAL_ROW, TOTAL_ROW + delta):
            worksheet.row_dimensions[row_number].height = worksheet.row_dimensions[ROSTER_END].height
            for column in range(2, 18):
                source = worksheet.cell(ROSTER_END, column)
                target = worksheet.cell(row_number, column)
                if not isinstance(target, MergedCell):
                    target._style = copy.copy(source._style)
        for merged_range in existing_merges:
            if merged_range == "S8:S19":
                worksheet.unmerge_cells(merged_range)
                worksheet.merge_cells(start_row=8, start_column=19, end_row=ROSTER_END + delta, end_column=19)
    last_row = ROSTER_END + delta
    total_row = TOTAL_ROW + delta
    for column in range(4, 18):
        letter = get_column_letter(column)
        worksheet.cell(total_row, column, f"=SUM({letter}{ROSTER_START}:{letter}{last_row})")
    return total_row


def export_rationnaire_csv(conn: sqlite3.Connection, agent_ids: list[int], today: date | None = None) -> bytes:
    reference = today or date.today()
    agents, days, eligible, excluded = _agent_meal_data(conn, agent_ids, reference)
    stream = io.StringIO(newline="")
    writer = csv.writer(stream, delimiter=";", lineterminator="\r\n")
    writer.writerow(["Grade", "Nom", "Semaine", *[header.replace("_", " ").title() for header in MEAL_HEADERS]])
    week_start = days[0]
    for agent in agents:
        agent_id = int(agent["id_agent"])
        values = []
        for offset in range(7):
            day = (week_start + timedelta(days=offset)).isoformat()
            eats = int(agent_id in eligible.get(day, set()) and (agent_id, day) not in excluded)
            values.extend((eats, eats))
        writer.writerow([agent.get("code_grade") or "", agent["nom"], _iso_week_label(week_start), *values])
    return ("\ufeff" + stream.getvalue()).encode("utf-8")


def export_rationnaire_xlsx(conn: sqlite3.Connection, agent_ids: list[int], scope: str, today: date | None = None) -> bytes:
    if not RATIONNAIRE_TEMPLATE.is_file():
        raise FileNotFoundError("Le modèle d’effectif rationnaire est absent du déploiement.")
    reference = today or date.today()
    agents, days, eligible, excluded = _agent_meal_data(conn, agent_ids, reference)
    workbook = load_workbook(RATIONNAIRE_TEMPLATE, keep_links=False)
    # Le modèle historique contient deux onglets : l'export courant n'en conserve qu'un.
    for extra_sheet in workbook.worksheets[1:]:
        workbook.remove(extra_sheet)
    worksheet = workbook.worksheets[0]
    week_start = days[0]
    worksheet.title = f"S{week_start.isocalendar().week:02d}"
    worksheet["H1"] = "DGF-CDT G7"
    worksheet["C2"] = reference
    worksheet["C2"].number_format = "dd/mm/yyyy"
    worksheet["B3"] = _sheet_week_title(week_start)
    worksheet["S8"] = scope
    total_row = _expand_sheet_for_agents(worksheet, len(agents))
    last_data_row = total_row - 1
    for row_number in range(ROSTER_START, last_data_row + 1):
        for column in range(2, 18):
            worksheet.cell(row_number, column).value = None
    for index_agent, agent in enumerate(agents):
        row_number = ROSTER_START + index_agent
        worksheet.cell(row_number, 2, agent.get("code_grade") or "")
        worksheet.cell(row_number, 3, agent["nom"])
        agent_id = int(agent["id_agent"])
        for day_offset in range(7):
            day = (week_start + timedelta(days=day_offset)).isoformat()
            value = int(agent_id in eligible.get(day, set()) and (agent_id, day) not in excluded)
            column = 4 + day_offset * 2
            worksheet.cell(row_number, column, value)
            worksheet.cell(row_number, column + 1, value)
    worksheet.sheet_view.showGridLines = False
    workbook.calculation.fullCalcOnLoad = True
    workbook.calculation.forceFullCalc = True
    workbook.calculation.calcMode = "auto"
    output = io.BytesIO()
    workbook.save(output)
    return output.getvalue()


def collect_rationnaire_export(
    conn: sqlite3.Connection,
    agent_ids: list[int],
    scope: str,
    fmt: str,
    today: date | None = None,
) -> tuple[bytes, str, str]:
    if fmt == "csv":
        return export_rationnaire_csv(conn, agent_ids, today), "text/csv; charset=utf-8", f"effectif-rationnaire-{scope.lower()}.csv"
    if fmt == "xlsx":
        return export_rationnaire_xlsx(conn, agent_ids, scope, today), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", f"effectif-rationnaire-{scope.lower()}.xlsx"
    raise ValueError("Format accepté : csv ou xlsx.")
