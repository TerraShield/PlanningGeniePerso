"""Regenerate current-period rationnaire import examples for local testing."""

import csv
from datetime import date, timedelta
from pathlib import Path

from openpyxl import load_workbook


KIT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = KIT_DIR.parents[2]
TEMPLATE = PROJECT_ROOT / "templates" / "EffectifRationnaire.xlsx"
DAYS = ("Lundi", "Mardi", "Mercredi", "Jeudi", "Vendredi", "Samedi", "Dimanche")
MEALS = tuple(f"{day} {meal}" for day in DAYS for meal in ("Midi", "Soir"))


def period_start() -> date:
    today = date.today()
    return today + timedelta(days=7 - today.weekday())


def week_label(monday: date) -> str:
    year, week, _ = monday.isocalendar()
    return f"{year}-S{week:02d}"


def csv_row(week: date, overrides: dict[str, int], surname="MARCHAND", grade="CBA") -> list:
    values = [overrides.get(meal, "") for meal in MEALS]
    return [grade, surname, week_label(week), *values]


def write_csv(name: str, rows: list[list]) -> None:
    with (KIT_DIR / name).open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle, delimiter=";", lineterminator="\r\n")
        writer.writerow(["Grade", "Nom", "Semaine", *MEALS])
        writer.writerows(rows)


def write_xlsx(name: str, weeks: tuple[date, date], contradictory=False) -> None:
    workbook = load_workbook(TEMPLATE)
    for index, worksheet in enumerate(workbook.worksheets):
        monday = weeks[index]
        worksheet.title = f"S{monday.isocalendar().week:02d}"
        sunday = monday + timedelta(days=6)
        worksheet["B3"] = (
            f"pour la semaine N°{monday.isocalendar().week:02d} — "
            f"du {monday:%d/%m/%Y} au {sunday:%d/%m/%Y}"
        )
        worksheet["B9"] = "CBA"
        worksheet["C9"] = "MARCHAND"
        worksheet["D9"] = 0
        worksheet["E9"] = 1 if contradictory and index == 0 else 0
        worksheet["F9"] = 1
        worksheet["G9"] = 1
        for day_index in range(2, 7):
            worksheet.cell(9, 4 + day_index * 2, None)
            worksheet.cell(9, 5 + day_index * 2, None)
        for column in range(4, 18):
            letter = worksheet.cell(20, column).column_letter
            worksheet.cell(20, column, f"=SUM({letter}9:{letter}19)")
    workbook.calculation.fullCalcOnLoad = True
    workbook.calculation.forceFullCalc = True
    workbook.calculation.calcMode = "auto"
    workbook.save(KIT_DIR / name)


def main() -> None:
    start = period_start()
    weeks = (start, start + timedelta(days=7))
    lunch_out = {"Lundi Midi": 0, "Lundi Soir": 0, "Mardi Midi": 1, "Mardi Soir": 1}
    write_csv(
        "rationnaire-import-test.csv",
        [csv_row(weeks[0], lunch_out), csv_row(weeks[1], lunch_out)],
    )
    write_csv(
        "rationnaire-import-contradictoire.csv",
        [csv_row(weeks[0], {"Lundi Midi": 0, "Lundi Soir": 1}), csv_row(weeks[1], lunch_out)],
    )
    write_csv(
        "rationnaire-import-agent-inconnu.csv",
        [csv_row(weeks[0], lunch_out), csv_row(weeks[1], lunch_out, surname="INCONNU")],
    )
    write_xlsx("rationnaire-import-test.xlsx", weeks)
    write_xlsx("rationnaire-import-contradictoire.xlsx", weeks, contradictory=True)
    print(f"Fichiers rationnaire générés pour {week_label(weeks[0])} et {week_label(weeks[1])}.")


if __name__ == "__main__":
    main()
