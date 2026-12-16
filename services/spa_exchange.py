"""Import/export helpers for the SPA personnel workbook."""

import csv
import io
import json
import re
import sqlite3
import unicodedata
from datetime import date, datetime
from pathlib import Path

from openpyxl import load_workbook
from openpyxl.styles import PatternFill
from openpyxl.utils.cell import range_boundaries


DEFAULT_GRADE_MAP = {
    "OFFICIER": "OFF",
    "SOUS_OFFICIER": "S/OFF",
    "MDR": "EVAT",
    "CIVIL": "CIVIL",
}
GRADE_MAP_KEY = "SPA_GRADE_CATEGORY_MAP"
SPA_COLUMNS = {
    "CONGE": (6, 7),
    "STAGE": (18, 19),
    "MISSION": (20, 21),
    "ABSENCE": (24, 25),
}
CSV_PERIODS = {
    "conge": "CONGE", "stage": "STAGE", "mission": "MISSION", "absence": "ABSENCE",
}
SPA_TEMPLATE = Path(__file__).resolve().parents[1] / "templates" / "SPA.xlsx"
EXPORTED_STATUSES = {"VALIDE", "VALIDÉ", "VALIDEE", "VALIDÉE", "EN_ATTENTE"}


def _norm(value) -> str:
    text = unicodedata.normalize("NFKD", str(value or ""))
    text = "".join(char for char in text if not unicodedata.combining(char))
    return re.sub(r"[^a-z0-9]+", "", text.casefold())


def _person_key(value) -> str:
    text = unicodedata.normalize("NFKD", str(value or ""))
    text = "".join(char for char in text if not unicodedata.combining(char))
    return " ".join(text.casefold().split())


def get_grade_map(conn: sqlite3.Connection) -> dict:
    row = conn.execute(
        "SELECT valeur_parametre FROM parametres_application WHERE cle_parametre=?",
        (GRADE_MAP_KEY,),
    ).fetchone()
    if row:
        try:
            value = json.loads(row[0])
            if isinstance(value, dict):
                return {**DEFAULT_GRADE_MAP, **{str(k): str(v) for k, v in value.items()}}
        except (TypeError, ValueError):
            pass
    return dict(DEFAULT_GRADE_MAP)


def save_grade_map(conn: sqlite3.Connection, value: dict, actor_id: int) -> dict:
    allowed = {"OFF", "S/OFF", "EVAT", "CIVIL"}
    if not isinstance(value, dict):
        raise ValueError("La correspondance des catégories doit être un objet.")
    result = {}
    for key in DEFAULT_GRADE_MAP:
        category = str(value.get(key, DEFAULT_GRADE_MAP[key])).strip().upper()
        if category not in allowed:
            raise ValueError(f"Catégorie SPA invalide pour {key} : {category}.")
        result[key] = category
    conn.execute(
        """INSERT INTO parametres_application(cle_parametre,valeur_parametre,type_donnee,description)
           VALUES(?,?, 'JSON', ?) ON CONFLICT(cle_parametre) DO UPDATE SET valeur_parametre=excluded.valeur_parametre""",
        (GRADE_MAP_KEY, json.dumps(result, ensure_ascii=False), "Correspondance catégorie de grade vers SPA"),
    )
    conn.execute(
        """INSERT INTO historique_audit(id_auteur,type_action,cible_table,nouvelles_valeurs,details)
           VALUES(?, 'MODIFICATION_PARAMETRE_SPA', 'parametres_application', ?, ?)""",
        (actor_id, json.dumps(result, ensure_ascii=False), "Modification de la correspondance des catégories SPA."),
    )
    return result


def _serialize_period(start: str, end: str, start_half: str, end_half: str) -> str:
    left = datetime.strptime(start, "%Y-%m-%d").strftime("%d/%m/%y")
    right = datetime.strptime(end, "%Y-%m-%d").strftime("%d/%m/%y")
    if start == end and (start_half == "APRES_MIDI" or end_half == "MATIN"):
        half = "MATIN" if start_half == "MATIN" else "APRES-MIDI"
        left = f"{left} {half}"
        right = left
    return f"{left} - {right}"


def _periods_for_scope(conn: sqlite3.Connection, agent_ids: list[int]) -> dict:
    if not agent_ids:
        return {}
    today = date.today().isoformat()
    placeholders = ",".join("?" for _ in agent_ids)
    rows = conn.execute(
        f"""SELECT p.id_position,p.id_agent,t.code_type,p.date_debut,p.date_fin,
                   p.demi_journee_debut,p.demi_journee_fin,p.motif,p.emplacement,p.statut_global
            FROM positions_administratives p
            JOIN types_positions t ON t.id_type_position=p.id_type_position
            WHERE p.id_agent IN ({placeholders}) AND p.date_fin>=?
              AND UPPER(TRIM(COALESCE(p.statut_global,''))) IN ({','.join('?' for _ in EXPORTED_STATUSES)})
            ORDER BY p.date_debut,p.date_fin,p.id_position""",
        (*agent_ids, today, *sorted(EXPORTED_STATUSES)),
    ).fetchall()
    result = {}
    for row in rows:
        code = str(row["code_type"] or "").strip().upper()
        mapped = "CONGE" if code in {"CONGE", "CONGÉ"} else ("ABSENCE" if code == "ABS_EXCEP" else code)
        if mapped not in SPA_COLUMNS:
            continue
        result.setdefault(int(row["id_agent"]), {}).setdefault(mapped, []).append(dict(row))
    return result


def _agent_rows(conn: sqlite3.Connection, agent_ids: list[int], grade_map: dict) -> list[dict]:
    if not agent_ids:
        return []
    placeholders = ",".join("?" for _ in agent_ids)
    rows = conn.execute(
        f"""SELECT a.id_agent,a.nom,a.prenom,g.code_grade,g.categorie
            FROM agents a LEFT JOIN grades g ON g.id_grade=a.id_grade
            WHERE a.id_agent IN ({placeholders}) AND COALESCE(a.actif,1)=1
            ORDER BY CASE COALESCE(g.categorie,'') WHEN 'OFFICIER' THEN 1 WHEN 'SOUS_OFFICIER' THEN 2 WHEN 'MDR' THEN 3 ELSE 4 END,
                     LOWER(a.nom),LOWER(a.prenom),a.id_agent""",
        agent_ids,
    ).fetchall()
    positions = _periods_for_scope(conn, [int(row["id_agent"]) for row in rows])
    output = []
    for row in rows:
        item = dict(row)
        item["categorie_spa"] = grade_map.get(str(row["categorie"] or ""), "")
        item["positions"] = positions.get(int(row["id_agent"]), {})
        output.append(item)
    return output


def export_spa_csv(agents: list[dict], scope: str, grade_map: dict) -> str:
    stream = io.StringIO(newline="")
    writer = csv.writer(stream, delimiter=";", lineterminator="\r\n")
    headers = ["categorie", "grade", "nom", "prenom", "conge_du_au", "stage_du_au", "mission_du_au", "absence_du_au", "observation"]
    writer.writerow(["titre", f"SPA DGF-CDT G7 - {scope}"])
    writer.writerow(headers)
    for agent in agents:
        item = [agent["categorie_spa"], agent.get("code_grade") or "", agent["nom"], agent["prenom"]]
        observation = []
        for key in CSV_PERIODS:
            code = CSV_PERIODS[key]
            positions = agent["positions"].get(code, [])
            item.append("\n".join(_serialize_period(p["date_debut"], p["date_fin"], p["demi_journee_debut"], p["demi_journee_fin"]) for p in positions))
            for position in positions:
                note = " — ".join(part for part in (position.get("motif"), position.get("emplacement")) if part)
                if code == "ABSENCE" and not note:
                    note = "Absence en cours"
                if note:
                    observation.append(note)
        item.append("\n".join(dict.fromkeys(observation)))
        writer.writerow(item)
    return "\ufeff" + stream.getvalue()


def export_spa_xlsx(conn: sqlite3.Connection, agent_ids: list[int], scope: str) -> bytes:
    if not SPA_TEMPLATE.is_file():
        raise FileNotFoundError("Le modèle SPA est absent du déploiement.")
    grade_map = get_grade_map(conn)
    agents = _agent_rows(conn, agent_ids, grade_map)
    wb = load_workbook(SPA_TEMPLATE, keep_links=False)
    ws = wb.active
    delta = max(0, len(agents) - 4)
    if delta:
        merged = [str(rng) for rng in ws.merged_cells.ranges]
        for merged_range in merged:
            ws.unmerge_cells(merged_range)
        ws.insert_rows(16, delta)
        for merged_range in merged:
            min_col, min_row, max_col, max_row = range_boundaries(merged_range)
            if min_row >= 16:
                min_row += delta
                max_row += delta
            elif max_row >= 16:
                max_row += delta
            ws.merge_cells(start_row=min_row, start_column=min_col, end_row=max_row, end_column=max_col)
    ws["I1"] = f"SPA DGF-CDT G7 - {scope}"
    ws["I2"] = "=TODAY()"
    first, last = 12, 11 + len(agents)
    for row in range(first, max(last, 14) + 1):
        for col in range(1, 27):
            cell = ws.cell(row, col)
            if row <= last:
                cell.value = None
    category_fills = {
        "OFF": "FFFF00", "S/OFF": "00B050", "EVAT": "F4B183", "CIVIL": "00B0F0",
    }
    for index, person in enumerate(agents):
        row = first + index
        ws.cell(row, 2, person["categorie_spa"] or None)
        ws.cell(row, 3, person.get("code_grade"))
        ws.cell(row, 4, person["nom"])
        ws.cell(row, 5, person["prenom"])
        fill = category_fills.get(person["categorie_spa"])
        if fill:
            ws.cell(row, 2).fill = PatternFill("solid", fgColor=fill)
        notes = []
        for code, positions in person["positions"].items():
            start_col, end_col = SPA_COLUMNS[code]
            starts, ends = [], []
            for position in positions:
                start = datetime.strptime(position["date_debut"], "%Y-%m-%d")
                end = datetime.strptime(position["date_fin"], "%Y-%m-%d")
                start_text = start.strftime("%d/%m/%y")
                end_text = end.strftime("%d/%m/%y")
                if start.date() == end.date() and (position["demi_journee_debut"] == "APRES_MIDI" or position["demi_journee_fin"] == "MATIN"):
                    suffix = "MATIN" if position["demi_journee_debut"] == "MATIN" else "APRES-MIDI"
                    start_text = end_text = f"{start_text} {suffix}"
                starts.append(start_text)
                ends.append(end_text)
                note = " — ".join(part for part in (position.get("motif"), position.get("emplacement")) if part)
                if code == "ABSENCE" and not note:
                    note = "Absence en cours"
                if note:
                    notes.append(note)
            ws.cell(row, start_col, "\n".join(starts) or None)
            ws.cell(row, end_col, "\n".join(ends) or None)
        ws.cell(row, 26, "\n".join(dict.fromkeys(notes)) or None)
    if agents:
        for col in range(2, 6):
            letter = ws.cell(4, col).column_letter
            ws.cell(5, col, f'=COUNTIF($B${first}:$B${last},{letter}$4)')
            ws.cell(6, col, f'=SUMPRODUCT(($B${first}:$B${last}={letter}$4)*((($F${first}:$F${last}<>"")+($X${first}:$X${last}<>""))>0))')
            ws.cell(7, col, f"={letter}5-{letter}6")
        ws["F5"] = "=SUM(B5:E5)"
        ws["F6"] = "=SUM(B6:E6)"
        ws["F7"] = "=SUM(B7:E7)"
    output = io.BytesIO()
    wb.calculation.fullCalcOnLoad = True
    wb.calculation.forceFullCalc = True
    wb.save(output)
    return output.getvalue()


def collect_spa_export(conn: sqlite3.Connection, agent_ids: list[int], scope: str, fmt: str) -> tuple[bytes, str, str]:
    grade_map = get_grade_map(conn)
    agents = _agent_rows(conn, agent_ids, grade_map)
    if fmt == "csv":
        return export_spa_csv(agents, scope, grade_map).encode("utf-8-sig"), "text/csv; charset=utf-8", "planning-spa.csv"
    return export_spa_xlsx(conn, agent_ids, scope), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "planning-spa.xlsx"


def _date_text(value) -> tuple[str, str]:
    if value in (None, ""):
        return "", ""
    if isinstance(value, datetime):
        return value.date().isoformat(), ""
    if isinstance(value, date):
        return value.isoformat(), ""
    raw = str(value).strip()
    half = "MATIN" if re.search(r"\bMATIN\b", raw, re.I) else ("APRES_MIDI" if re.search(r"APRES\s*[- ]?MIDI", raw, re.I) else "")
    raw = re.sub(r"\s*(MATIN|APRES\s*[- ]?MIDI)\s*", "", raw, flags=re.I).strip()
    for pattern in ("%d/%m/%Y", "%d/%m/%y", "%Y-%m-%d"):
        try:
            return datetime.strptime(raw, pattern).date().isoformat(), half
        except ValueError:
            continue
    raise ValueError(f"Date SPA invalide : {value}.")


def _parse_periods(start_value, end_value, row_no: int, code: str) -> list[dict]:
    if (start_value in (None, "")) != (end_value in (None, "")):
        raise ValueError(f"Ligne {row_no} : les deux dates de {code} sont requises.")
    if start_value in (None, ""):
        return []
    starts = str(start_value).splitlines() if isinstance(start_value, str) else [start_value]
    ends = str(end_value).splitlines() if isinstance(end_value, str) else [end_value]
    if len(starts) != len(ends):
        raise ValueError(f"Ligne {row_no} : le nombre de dates de début et fin diffère pour {code}.")
    periods = []
    for start_raw, end_raw in zip(starts, ends):
        start, start_half = _date_text(start_raw)
        end, end_half = _date_text(end_raw)
        if end < start:
            raise ValueError(f"Ligne {row_no} : la fin de {code} précède le début.")
        if start == end and start_half == "APRES_MIDI" and end_half == "MATIN":
            raise ValueError(f"Ligne {row_no} : la demi-journée de fin précède celle du début.")
        periods.append({"code": code, "start": start, "end": end,
                        "start_half": start_half or "MATIN", "end_half": end_half or "APRES_MIDI"})
    return periods


def parse_spa_upload(raw: bytes, filename: str) -> list[dict]:
    suffix = Path(filename).suffix.lower()
    if suffix == ".xlsx":
        try:
            wb = load_workbook(io.BytesIO(raw), data_only=True, read_only=True)
        except Exception as exc:
            raise ValueError("Classeur XLSX invalide ou illisible.") from exc
        ws = wb.active
        rows = []
        for row_no, values in enumerate(ws.iter_rows(min_row=12, values_only=True), start=12):
            if len(values) < 26:
                continue
            category, grade, name, first = values[1], values[2], values[3], values[4]
            if _norm(category) not in {"off", "soff", "evat", "civil"}:
                continue
            if not name and not first:
                continue
            periods = []
            pairs = [("CONGE",5,6),("STAGE",17,18),("MISSION",19,20),("ABSENCE",23,24)]
            for code, start_col, end_col in pairs:
                periods.extend(_parse_periods(values[start_col], values[end_col], row_no, code))
            # Unsupported template columns must be blank; silently dropping them would lose HR data.
            for code, start_col, end_col in (("MATERNITE",7,8),("MALADIE",9,10),("RECONVERSION",11,12),("REGULARISATION",13,14),("OPEX",15,16),("MANOEUVRE",21,22)):
                if values[start_col] not in (None, "") or values[end_col] not in (None, ""):
                    raise ValueError(f"Ligne {row_no} : la catégorie {code} n'est pas prise en charge par le mapping SPA.")
            rows.append({"row":row_no,"nom":str(name or "").strip(),"prenom":str(first or "").strip(),
                         "grade":str(grade or "").strip(),"observation":str(values[25] or "").strip(),"periods":periods})
        return rows
    if suffix != ".csv":
        raise ValueError("Formats acceptés : .csv ou .xlsx.")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError("Le CSV doit être encodé en UTF-8.") from exc
    parsed = list(csv.reader(io.StringIO(text), delimiter=";"))
    header_index = next((i for i,row in enumerate(parsed) if {"nom","prenom"}.issubset({_norm(v) for v in row})), None)
    if header_index is None:
        raise ValueError("Le CSV SPA doit contenir les colonnes nom et prenom.")
    headers = [_norm(v) for v in parsed[header_index]]
    output = []
    for line, values in enumerate(parsed[header_index+1:], start=header_index+2):
        row = {headers[i]: values[i].strip() if i < len(values) else "" for i in range(len(headers))}
        if not any(row.values()):
            continue
        periods = []
        aliases = {"conge": "CONGE", "stage":"STAGE", "mission":"MISSION", "absence":"ABSENCE"}
        for key, code in aliases.items():
            starts = row.get(key+"duau", "")
            ends = ""
            if starts:
                for interval in starts.splitlines():
                    match = re.match(r"\s*(.*?)\s+-\s+(.*?)\s*$", interval)
                    if not match:
                        raise ValueError(f"Ligne {line} : période {key} invalide.")
                    periods.extend(_parse_periods(match.group(1), match.group(2), line, code))
        output.append({"row":line,"nom":row.get("nom",""),"prenom":row.get("prenom",""),
                       "grade":row.get("grade",""),"observation":row.get("observation",""),"periods":periods})
    return output


def _lookup_agent(conn, nom: str, prenom: str) -> int:
    rows = [row for row in conn.execute(
        "SELECT id_agent,nom,prenom FROM agents WHERE COALESCE(actif,1)=1"
    ).fetchall() if _person_key(row["nom"]) == _person_key(nom) and _person_key(row["prenom"]) == _person_key(prenom)]
    if len(rows) != 1:
        raise ValueError("agent actif introuvable" if not rows else "nom/prénom ambigus")
    return int(rows[0][0])


def stage_spa_import(conn: sqlite3.Connection, rows: list[dict]) -> list[dict]:
    staged = []
    seen = set()
    places = [str(row[0]) for row in conn.execute(
        "SELECT libelle FROM lieux_autorises WHERE COALESCE(actif,1)=1"
    ).fetchall()]
    for row in rows:
        if not row["nom"] or not row["prenom"]:
            raise ValueError(f"Ligne {row['row']} : nom et prénom sont obligatoires.")
        try:
            agent_id = _lookup_agent(conn, row["nom"], row["prenom"])
        except ValueError as exc:
            raise ValueError(f"Ligne {row['row']} : {exc} ({row['nom']} {row['prenom']}).") from exc
        grade_id = None
        if row.get("grade"):
            grade = conn.execute("SELECT id_grade FROM grades WHERE lower(code_grade)=lower(?) OR lower(libelle)=lower(?)",(row["grade"],row["grade"])).fetchall()
            if len(grade) != 1:
                raise ValueError(f"Ligne {row['row']} : grade inconnu ou ambigu ({row['grade']}).")
            grade_id = int(grade[0][0])
        for period in row["periods"]:
            period["motif"] = row.get("observation", "")
            period["emplacement"] = None
            if period["code"] == "ABSENCE" and not period["motif"].strip():
                raise ValueError(f"Ligne {row['row']} : les observations sont obligatoires pour une absence ({row['nom']} {row['prenom']}).")
            if period["code"] in {"STAGE", "MISSION"}:
                normalized_observation = _norm(row.get("observation", ""))
                matching_places = [place for place in places if _norm(place) in normalized_observation]
                if len(matching_places) != 1:
                    raise ValueError(f"Ligne {row['row']} : indiquez dans les observations un lieu actif unique pour {period['code']} ({row['nom']} {row['prenom']}).")
                period["emplacement"] = matching_places[0]
                period["motif"] = re.sub(re.escape(matching_places[0]), "", row.get("observation", ""), flags=re.I).strip(" \t\r\n-–—,;:")
            key = (agent_id,period["code"],period["start"],period["end"],period["start_half"],period["end_half"])
            if key in seen:
                raise ValueError(f"Ligne {row['row']} : période dupliquée dans la sélection de fichiers.")
            seen.add(key)
            period["key"] = key
        staged.append({**row,"id_agent":agent_id,"id_grade":grade_id})
    return staged


def apply_spa_import(conn: sqlite3.Connection, rows: list[dict], actor_id: int, filename: str) -> dict:
    type_rows = {str(r["code_type"]).upper():int(r["id_type_position"]) for r in conn.execute("SELECT id_type_position,code_type FROM types_positions WHERE COALESCE(actif,1)=1")}
    inserted = updated = grade_updates = 0
    claimed_positions = set()
    for row in rows:
        if row["id_grade"] is not None:
            old_grade = conn.execute("SELECT id_grade FROM agents WHERE id_agent=?",(row["id_agent"],)).fetchone()[0]
            if old_grade != row["id_grade"]:
                conn.execute("UPDATE agents SET id_grade=? WHERE id_agent=?",(row["id_grade"],row["id_agent"]))
                old_code = conn.execute("SELECT code_grade FROM grades WHERE id_grade=?",(old_grade,)).fetchone() if old_grade is not None else None
                new_code = conn.execute("SELECT code_grade FROM grades WHERE id_grade=?",(row["id_grade"],)).fetchone()
                conn.execute(
                    """INSERT INTO historique_audit(id_auteur,type_action,cible_table,id_enregistrement_cible,
                       anciennes_valeurs,nouvelles_valeurs,details)
                       VALUES(?, 'IMPORT_SPA', 'agents', ?, ?, ?, ?)""",
                    (actor_id,row["id_agent"],json.dumps({"code_grade":old_code[0] if old_code else None}),
                     json.dumps({"code_grade":new_code[0] if new_code else None}),
                     f"Mise à jour du grade SPA pour {row['nom']} {row['prenom']} ({filename})."),
                )
                grade_updates += 1
        for period in row["periods"]:
            code = period["code"]
            candidates = ["ABSENCE", "ABS_EXCEP"] if code == "ABSENCE" else [code]
            ids = [type_rows.get(item) for item in candidates if type_rows.get(item)]
            if not ids:
                raise ValueError(f"Type de position {code} absent ou inactif.")
            marks = ",".join("?" for _ in ids)
            live_statuses = ("VALIDE", "VALIDÉ", "VALIDEE", "VALIDÉE", "EN_ATTENTE")
            status_marks = ",".join("?" for _ in live_statuses)
            existing = conn.execute(
                f"""SELECT p.* FROM positions_administratives p
                    WHERE p.id_agent=? AND p.id_type_position IN ({marks})
                      AND UPPER(TRIM(COALESCE(p.statut_global,''))) IN ({status_marks})
                    ORDER BY p.id_position""",
                (row["id_agent"],*ids,*live_statuses),
            ).fetchall()
            existing = [position for position in existing if int(position["id_position"]) not in claimed_positions]
            exact = [position for position in existing if
                     position["date_debut"] == period["start"] and
                     position["date_fin"] == period["end"] and
                     position["demi_journee_debut"] == period["start_half"] and
                     position["demi_journee_fin"] == period["end_half"]]
            if len(exact)>1:
                raise ValueError(f"Période déjà présente plusieurs fois pour {row['nom']} {row['prenom']}.")
            position_type = ids[0]
            if exact:
                target = exact[0]
            elif len(existing) == 1:
                # With a single live position of this mapped category, a changed
                # date range is an update. Multiple candidates are ambiguous and
                # must not silently create a duplicate.
                target = existing[0]
            elif len(existing) > 1:
                raise ValueError(f"Plusieurs positions {code} pourraient correspondre à {row['nom']} {row['prenom']} ; import annulé.")
            else:
                target = None
            if target is not None:
                position_id = int(target["id_position"])
                claimed_positions.add(position_id)
                old_values = {key: target[key] for key in (
                    "id_type_position", "date_debut", "demi_journee_debut", "date_fin",
                    "demi_journee_fin", "motif", "emplacement", "statut_global", "version",
                )}
                conn.execute(
                    """UPDATE positions_administratives SET date_debut=?,demi_journee_debut=?,
                       date_fin=?,demi_journee_fin=?,motif=COALESCE(NULLIF(?,''),motif),
                       emplacement=COALESCE(?,emplacement),version=version+1,
                       date_derniere_modif=CURRENT_TIMESTAMP WHERE id_position=?""",
                    (period["start"],period["start_half"],period["end"],period["end_half"],
                     period.get("motif"),period.get("emplacement"),position_id),
                )
                updated += 1
                new_values = {**old_values,"date_debut":period["start"],"demi_journee_debut":period["start_half"],
                              "date_fin":period["end"],"demi_journee_fin":period["end_half"],
                              "motif":period.get("motif") or old_values["motif"],
                              "emplacement":period.get("emplacement") or old_values["emplacement"],
                              "version":int(old_values["version"])+1}
            else:
                position_id = conn.execute(
                    """INSERT INTO positions_administratives
                       (id_agent,id_type_position,date_debut,demi_journee_debut,date_fin,demi_journee_fin,motif,emplacement,statut_global,saisi_par)
                       VALUES(?,?,?,?,?,?,?,?, 'VALIDE',?)""",
                    (row["id_agent"],position_type,period["start"],period["start_half"],period["end"],period["end_half"],period.get("motif") or None,period.get("emplacement"),actor_id),
                ).lastrowid
                claimed_positions.add(int(position_id))
                inserted += 1
            conn.execute(
                """INSERT INTO historique_audit(id_auteur,type_action,cible_table,id_enregistrement_cible,
                   anciennes_valeurs,nouvelles_valeurs,details)
                   VALUES(?, 'IMPORT_SPA', 'positions_administratives', ?, ?, ?, ?)""",
                (actor_id,position_id,json.dumps(old_values,ensure_ascii=False) if target is not None else None,
                 json.dumps(new_values if target is not None else period,ensure_ascii=False),
                 f"Import SPA ({filename}) pour {row['nom']} {row['prenom']}"),
            )
    conn.execute(
        """INSERT INTO historique_audit(id_auteur,type_action,cible_table,nouvelles_valeurs,details)
           VALUES(?, 'IMPORT_SPA', 'agents', ?, ?)""",
        (actor_id,json.dumps({"positions_creees":inserted,"positions_mises_a_jour":updated,"grades_mis_a_jour":grade_updates},ensure_ascii=False),f"Import SPA atomique ({filename})."),
    )
    return {"status":"ok","positions_created":inserted,"positions_updated":updated,"grades_updated":grade_updates,"agents_processed":len(rows)}
