"""Business rules and forecast calculation for the Manager meal headcount.

This module deliberately contains no HTTP dependencies. It operates on an
existing SQLite connection supplied by its caller.
"""

import sqlite3
from datetime import date, timedelta


def _is_rationnaire_position(row: sqlite3.Row) -> bool:
    """Apply the business rules used by the original Manager forecast."""
    code = str(row["code_type"] or "").strip().upper()
    if code == "PRESENT":
        return True
    if code == "STAGE":
        location = str(row["emplacement"] or "").strip().upper()
        return "ANGERS" in location or "BASE" in location
    return False


def _next_week_monday(today: date) -> date:
    """Return Monday of the calendar week following ``today``'s week."""
    return today + timedelta(days=7 - today.weekday())


def _rationnaire_agents_by_day(
    conn: sqlite3.Connection,
    agent_ids: list[int],
    start_day: date,
    end_day: date,
) -> dict[str, set[int]]:
    """Resolve which scoped agents count for meals on each day.

    This is the shared source of truth for the Manager forecast and file
    exchange. For overlapping positions, the latest position in the existing
    dashboard ordering wins.
    """
    days = [
        (start_day + timedelta(days=offset)).isoformat()
        for offset in range((end_day - start_day).days + 1)
    ]
    result = {day: set() for day in days}
    if not agent_ids:
        return result

    placeholders = ",".join("?" for _ in agent_ids)
    positions = conn.execute(
        f"""
        SELECT p.id_agent, p.date_debut, p.date_fin, p.emplacement,
               tp.code_type
        FROM positions_administratives p
        JOIN types_positions tp ON tp.id_type_position = p.id_type_position
        WHERE p.id_agent IN ({placeholders})
          AND p.date_debut <= ? AND p.date_fin >= ?
          AND UPPER(TRIM(COALESCE(p.statut_global, ''))) NOT IN
              ('REFUSE', 'REFUSÉ', 'REFUSEE', 'REFUSÉE', 'ANNULE', 'ANNULÉ')
        ORDER BY p.date_debut ASC, p.id_position ASC;
        """,
        (*agent_ids, end_day.isoformat(), start_day.isoformat()),
    ).fetchall()

    for day in days:
        latest_by_agent = {}
        for position in positions:
            if position["date_debut"] <= day <= position["date_fin"]:
                latest_by_agent[int(position["id_agent"])] = position
        result[day] = {
            agent_id
            for agent_id, position in latest_by_agent.items()
            if _is_rationnaire_position(position)
        }
    return result


def _build_rationnaire_forecast(
    conn: sqlite3.Connection,
    team_ids: list[int],
    today: date,
) -> list[dict]:
    """Forecast meals for the titular's active team, Monday-Friday of S+1."""
    next_monday = _next_week_monday(today)
    weekdays = ("Lundi", "Mardi", "Mercredi", "Jeudi", "Vendredi")
    forecast_dates = [
        (next_monday + timedelta(days=offset)).isoformat()
        for offset in range(5)
    ]
    total_team = len(team_ids)
    exclusions_by_day: dict[str, set[int]] = {}

    if team_ids:
        placeholders = ",".join("?" for _ in team_ids)
        exclusion_rows = conn.execute(
            f"""
            SELECT id_agent, date_jour
            FROM repas_exclusions
            WHERE id_agent IN ({placeholders})
              AND date_jour BETWEEN ? AND ?;
            """,
            (*team_ids, forecast_dates[0], forecast_dates[-1]),
        ).fetchall()
        for row in exclusion_rows:
            exclusions_by_day.setdefault(str(row["date_jour"]), set()).add(
                int(row["id_agent"])
            )

    meal_agents = _rationnaire_agents_by_day(
        conn, team_ids, date.fromisoformat(forecast_dates[0]),
        date.fromisoformat(forecast_dates[-1]),
    )
    result = []
    for label, day in zip(weekdays, forecast_dates):
        excluded_ids = exclusions_by_day.get(day, set())
        meals = sum(
            1
            for agent_id in meal_agents.get(day, set())
            if agent_id not in excluded_ids
        )
        result.append(
            {
                "jour": label,
                "date": day,
                "effectif_total": total_team,
                "taux_presence": round((meals / total_team) * 100) if total_team else 0,
                "repas_prevus": meals,
            }
        )
    return result
