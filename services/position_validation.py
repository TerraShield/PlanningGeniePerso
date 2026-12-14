"""Business validation for exceptional absence requests."""

import sqlite3
from datetime import date, timedelta
from typing import Optional

MAX_HEURES_ABS_EXCEPTIONNELLE_PAR_JOUR = 2.0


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
            f"La durée d'une absence exceptionnelle ne peut pas dépasser "
            f"{MAX_HEURES_ABS_EXCEPTIONNELLE_PAR_JOUR:g} h par jour."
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
                f"Cumul dépassé le {current_day.isoformat()} : maximum "
                f"{MAX_HEURES_ABS_EXCEPTIONNELLE_PAR_JOUR:g} h par jour "
                f"(2 × 1 h maximum), cumul demandé : {cumul_jour:g} h."
            )
        current_day += timedelta(days=1)
