"""HTTP integration tests for weekly CSV and two-week XLSX rationnaire exchange."""

import csv
import io
import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path

from fastapi.testclient import TestClient
from openpyxl import load_workbook

from app import create_app
from db.connection import DatabaseConnectionManager
from services.rationnaire_exchange import (
    MEAL_HEADERS,
    RATIONNAIRE_TEMPLATE,
    ROSTER_START,
    _iso_week_label,
    _two_week_period,
)


class FakeIdentityProvider:
    def __init__(self, login):
        self.login = login

    def get_authenticated_login(self, request):
        return self.login


class RationnaireExchangeHttpTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp.name) / "rationnaire-exchange.sqlite"
        schema = Path(__file__).resolve().parents[1] / "SQL" / "BDD.sql"
        self.today = date.today()
        self.week1, self.period_end = _two_week_period(self.today)
        with closing(sqlite3.connect(self.db_path)) as conn:
            conn.execute("PRAGMA foreign_keys=ON")
            conn.executescript(schema.read_text(encoding="utf-8"))
            self.admin_role = conn.execute(
                "INSERT INTO roles(code_role,libelle,acces_admin) VALUES('ADMIN','Administrateur',1)"
            ).lastrowid
            self.manager_role = conn.execute(
                "INSERT INTO roles(code_role,libelle,peut_valider) VALUES('MANAGER','Manager',1)"
            ).lastrowid
            self.agent_role = conn.execute(
                "INSERT INTO roles(code_role,libelle) VALUES('AGENT','Agent')"
            ).lastrowid
            self.admin_id = conn.execute(
                "INSERT INTO agents(login_windows,nom,prenom,id_role) VALUES('meal.admin','Admin','Test',?)",
                (self.admin_role,),
            ).lastrowid
            self.manager_id = conn.execute(
                "INSERT INTO agents(login_windows,nom,prenom,id_role) VALUES('meal.manager','Manager','Test',?)",
                (self.manager_role,),
            ).lastrowid
            self.outside_manager_id = conn.execute(
                "INSERT INTO agents(login_windows,nom,prenom,id_role) VALUES('meal.other','Other','Manager',?)",
                (self.manager_role,),
            ).lastrowid
            self.service_id = conn.execute(
                "INSERT INTO services(nom_service,code_section) VALUES('Section Rationnaire','SR')"
            ).lastrowid
            self.cba_id = conn.execute("SELECT id_grade FROM grades WHERE code_grade='CBA'").fetchone()[0]
            self.present_type = conn.execute(
                "INSERT INTO types_positions(code_type,libelle,categorie) VALUES('PRESENT','Présent','PRESENCE')"
            ).lastrowid
            self.stage_type = conn.execute(
                "INSERT INTO types_positions(code_type,libelle,categorie) VALUES('STAGE','Stage','ACTIVITE_EXT')"
            ).lastrowid
            self.mission_type = conn.execute(
                "INSERT INTO types_positions(code_type,libelle,categorie) VALUES('MISSION','Mission','ACTIVITE_EXT')"
            ).lastrowid

            def add_agent(login, surname, given, manager_id):
                return conn.execute(
                    """INSERT INTO agents(login_windows,nom,prenom,id_role,id_responsable_n1,id_service,id_grade)
                       VALUES(?,?,?,?,?,?,?)""",
                    (login, surname, given, self.agent_role, manager_id, self.service_id, self.cba_id),
                ).lastrowid

            self.present_id = add_agent("meal.present", "DUPONT", "Alice", self.manager_id)
            self.stage_id = add_agent("meal.stage", "MARTIN", "Bruno", self.manager_id)
            self.mission_id = add_agent("meal.mission", "BERNARD", "Chloe", self.manager_id)
            self.excluded_id = add_agent("meal.excluded", "PETIT", "David", self.manager_id)
            self.outside_id = add_agent("meal.outside", "GARCIA", "Emma", self.outside_manager_id)
            self.inactive_id = add_agent("meal.inactive", "LEROY", "Fanny", self.manager_id)
            conn.execute("UPDATE agents SET actif=0 WHERE id_agent=?", (self.inactive_id,))

            def add_position(agent_id, type_id, start, end, location=None, status="VALIDE"):
                conn.execute(
                    """INSERT INTO positions_administratives
                       (id_agent,id_type_position,date_debut,date_fin,emplacement,statut_global,saisi_par)
                       VALUES(?,?,?,?,?,?,?)""",
                    (agent_id, type_id, start.isoformat(), end.isoformat(), location, status, self.admin_id),
                )

            last_day = self.week1 + timedelta(days=13)
            add_position(self.present_id, self.present_type, self.week1, last_day)
            add_position(self.stage_id, self.stage_type, self.week1, self.week1 + timedelta(days=6), "Angers (49000)")
            add_position(self.stage_id, self.stage_type, self.week1 + timedelta(days=7), last_day, "Nantes (44000)")
            add_position(self.mission_id, self.mission_type, self.week1, last_day, "Tours (37000)")
            add_position(self.excluded_id, self.present_type, self.week1, last_day)
            add_position(self.outside_id, self.present_type, self.week1, last_day)
            conn.execute(
                "INSERT INTO repas_exclusions(id_agent,date_jour,motif) VALUES(?,?,?)",
                (self.excluded_id, (self.week1 + timedelta(days=1)).isoformat(), "Test non-mangeant"),
            )
            conn.execute(
                "INSERT INTO repas_exclusions(id_agent,date_jour,motif) VALUES(?,?,?)",
                (self.present_id, (self.week1 + timedelta(days=1)).isoformat(), "À retirer au test"),
            )
            conn.commit()

    def tearDown(self):
        self.temp.cleanup()

    def client(self, login):
        app = create_app(
            db_manager_override=DatabaseConnectionManager(self.db_path),
            identity_provider=FakeIdentityProvider(login),
            public_origin_override="https://planning-genie.test",
        )
        return TestClient(
            app,
            base_url="https://planning-genie.test",
            headers={"Origin": "https://planning-genie.test"},
        )

    @staticmethod
    def login(client):
        response = client.post("/api/auth/login")
        if response.status_code != 200:
            raise AssertionError(response.text)
        return {"X-CSRF-Token": client.cookies.get("planning_genie_csrf")}

    def csv_bytes(self, rows):
        output = io.StringIO(newline="")
        writer = csv.writer(output, delimiter=";", lineterminator="\r\n")
        writer.writerow(["Grade", "Nom", "Semaine", *[header.replace("_", " ").title() for header in MEAL_HEADERS]])
        writer.writerows(rows)
        return ("\ufeff" + output.getvalue()).encode("utf-8")

    @staticmethod
    def row(grade, name, week, values=None):
        by_header = {header: "" for header in MEAL_HEADERS}
        by_header.update(values or {})
        return [grade, name, _iso_week_label(week), *[by_header[key] for key in MEAL_HEADERS]]

    def test_admin_csv_export_contains_only_next_week_and_all_fourteen_meal_slots(self):
        with self.client("meal.admin") as client:
            self.login(client)
            response = client.get("/api/admin/rationnaire/export?format=csv")
        self.assertEqual(response.status_code, 200, response.text)
        rows = list(csv.DictReader(io.StringIO(response.content.decode("utf-8-sig")), delimiter=";"))
        self.assertEqual(len(rows), 8)  # one row per active account
        self.assertEqual({row["Semaine"] for row in rows}, {_iso_week_label(self.week1)})
        present = next(row for row in rows if row["Nom"] == "DUPONT")
        expected_present = ["1"] * 14
        expected_present[2:4] = ["0", "0"]
        self.assertEqual([present[key.replace("_", " ").title()] for key in MEAL_HEADERS], expected_present)
        stage = next(row for row in rows if row["Nom"] == "MARTIN")
        self.assertEqual([stage[key.replace("_", " ").title()] for key in MEAL_HEADERS], ["1"] * 14)
        mission = next(row for row in rows if row["Nom"] == "BERNARD")
        self.assertEqual([mission[key.replace("_", " ").title()] for key in MEAL_HEADERS], ["0"] * 14)
        day_excluded = next(row for row in rows if row["Nom"] == "PETIT")
        self.assertEqual((day_excluded["Mardi Midi"], day_excluded["Mardi Soir"]), ("0", "0"))

    def test_single_week_csv_export_can_be_imported_again(self):
        with self.client("meal.admin") as client:
            csrf = self.login(client)
            exported = client.get("/api/admin/rationnaire/export?format=csv")
            self.assertEqual(exported.status_code, 200, exported.text)
            imported = client.post(
                "/api/admin/rationnaire/import",
                files={"file": ("rationnaire.csv", exported.content, "text/csv")},
                headers=csrf,
            )
        self.assertEqual(imported.status_code, 200, imported.text)
        self.assertEqual(imported.json()["agents_traites"], 8)

    def test_admin_can_import_multiple_single_week_csv_files_atomically(self):
        first = self.csv_bytes([self.row("CBA", "DUPONT", self.week1, {"lundi_midi": 0, "lundi_soir": 0})])
        second = self.csv_bytes([self.row("CBA", "PETIT", self.week1, {"mardi_midi": 0, "mardi_soir": 0})])
        with self.client("meal.admin") as client:
            csrf = self.login(client)
            response = client.post(
                "/api/admin/rationnaire/import",
                files=[
                    ("file", ("rationnaire-a.csv", first, "text/csv")),
                    ("file", ("rationnaire-b.csv", second, "text/csv")),
                ],
                headers=csrf,
            )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["agents_traites"], 2)
        self.assertEqual(response.json()["files_processed"], 2)
        with closing(sqlite3.connect(self.db_path)) as conn:
            exclusions = {
                (int(row["id_agent"]), str(row["date_jour"]))
                for row in conn.execute(
                    "SELECT id_agent,date_jour FROM repas_exclusions WHERE date_jour IN (?,?)",
                    (self.week1.isoformat(), (self.week1 + timedelta(days=1)).isoformat()),
                ).fetchall()
            }
            # Two exclusions already exist in the fixture; the import adds Monday for DUPONT.
            self.assertEqual(
                exclusions,
                {
                    (self.present_id, self.week1.isoformat()),
                    (self.present_id, (self.week1 + timedelta(days=1)).isoformat()),
                    (self.excluded_id, (self.week1 + timedelta(days=1)).isoformat()),
                },
            )

    def test_multiple_rationnaire_files_are_rejected_without_partial_changes(self):
        valid = self.csv_bytes([self.row("CBA", "DUPONT", self.week1, {"lundi_midi": 0, "lundi_soir": 0})])
        invalid = self.csv_bytes([self.row("CBA", "AGENT INCONNU", self.week1, {"mardi_midi": 0, "mardi_soir": 0})])
        with closing(sqlite3.connect(self.db_path)) as conn:
            before = conn.execute("SELECT COUNT(*) FROM repas_exclusions").fetchone()[0]
        with self.client("meal.admin") as client:
            csrf = self.login(client)
            response = client.post(
                "/api/admin/rationnaire/import",
                files=[
                    ("file", ("rationnaire-valide.csv", valid, "text/csv")),
                    ("file", ("rationnaire-invalide.csv", invalid, "text/csv")),
                ],
                headers=csrf,
            )
        self.assertEqual(response.status_code, 422, response.text)
        self.assertIn("rationnaire-invalide.csv", response.text)
        with closing(sqlite3.connect(self.db_path)) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM repas_exclusions").fetchone()[0], before)

    def test_admin_xlsx_export_uses_template_yellow_cells_and_formulas(self):
        with self.client("meal.admin") as client:
            self.login(client)
            response = client.get("/api/admin/rationnaire/export?format=xlsx")
        self.assertEqual(response.status_code, 200, response.text)
        workbook = load_workbook(io.BytesIO(response.content), data_only=False)
        self.assertEqual(len(workbook.worksheets), 2)
        self.assertEqual(workbook.worksheets[0].title, f"S{self.week1.isocalendar().week:02d}")
        for index, worksheet in enumerate(workbook.worksheets):
            expected_start = self.week1 + timedelta(days=index * 7)
            self.assertEqual(worksheet["H1"].value, "DGF-CDT G7")
            self.assertEqual(worksheet["S8"].value, "SR")
            self.assertIn(expected_start.strftime("%d/%m/%Y"), worksheet["B3"].value)
            roster_row = next(row for row in range(ROSTER_START, 20) if worksheet.cell(row, 3).value == "DUPONT")
            self.assertEqual(worksheet.cell(roster_row, 2).value, "CBA")
            self.assertEqual([worksheet.cell(roster_row, col).value for col in range(4, 18)][:2], [1, 1])
            self.assertTrue(worksheet["H1"].fill.fgColor.rgb.endswith("FFFF00"))
            self.assertTrue(worksheet["C2"].fill.fgColor.rgb.endswith("FFFF00"))
            self.assertTrue(worksheet["B3"].fill.fgColor.rgb.endswith("FFFF00"))
            self.assertTrue(worksheet["S8"].fill.fgColor.rgb.endswith("FFFF00"))
            self.assertTrue(str(worksheet["D20"].value).startswith("=SUM(D9:D19)"))
        self.assertNotIn("TARTENSON", {sheet.cell(row, 3).value for sheet in workbook.worksheets for row in range(9, 20)})

    def test_manager_export_is_limited_to_its_team(self):
        with self.client("meal.manager") as client:
            self.login(client)
            response = client.get("/api/manager/rationnaire/export?format=xlsx")
        self.assertEqual(response.status_code, 200, response.text)
        workbook = load_workbook(io.BytesIO(response.content), data_only=False)
        sheet = workbook.worksheets[0]
        names = {sheet.cell(row, 3).value for row in range(9, 20) if sheet.cell(row, 3).value}
        self.assertEqual(names, {"DUPONT", "MARTIN", "BERNARD", "PETIT"})
        self.assertNotIn("GARCIA", names)

    def test_xlsx_export_expands_roster_and_total_formula(self):
        with closing(sqlite3.connect(self.db_path)) as conn:
            for index in range(6):
                conn.execute(
                    """INSERT INTO agents(login_windows,nom,prenom,id_role,id_service,id_grade)
                       VALUES(?,?,?,?,?,?)""",
                    (f"meal.extra{index}", f"EXTRA{index}", "Test", self.agent_role, self.service_id, self.cba_id),
                )
            conn.commit()
        with self.client("meal.admin") as client:
            self.login(client)
            response = client.get("/api/admin/rationnaire/export?format=xlsx")
        self.assertEqual(response.status_code, 200, response.text)
        workbook = load_workbook(io.BytesIO(response.content), data_only=False)
        sheet = workbook.worksheets[0]
        names = [sheet.cell(row, 3).value for row in range(9, 23) if sheet.cell(row, 3).value]
        self.assertEqual(len(names), 14)
        self.assertEqual(sheet["D23"].value, "=SUM(D9:D22)")
        self.assertIn("S8:S22", {str(merged) for merged in sheet.merged_cells.ranges})

    def test_csv_import_rejects_periods_other_than_the_next_two_weeks(self):
        current_monday = self.today - timedelta(days=self.today.weekday())
        invalid_periods = (
            (current_monday, "semaine-courante.csv"),
            (self.week1 + timedelta(days=14), "semaines-trop-lointaines.csv"),
        )
        for first_week, filename in invalid_periods:
            with self.subTest(filename=filename):
                payload = self.csv_bytes([
                    self.row("CBA", "DUPONT", first_week),
                    self.row("CBA", "DUPONT", first_week + timedelta(days=7)),
                ])
                with self.client("meal.admin") as client:
                    csrf = self.login(client)
                    response = client.post(
                        "/api/admin/rationnaire/import",
                        files={"file": (filename, payload, "text/csv")},
                        headers=csrf,
                    )
                self.assertEqual(response.status_code, 422, response.text)
                self.assertIn("à partir du lundi suivant", response.text)

    def test_legacy_template_without_dates_imports_for_next_two_weeks(self):
        workbook = load_workbook(RATIONNAIRE_TEMPLATE)
        first = workbook.worksheets[0]
        first["B9"] = "CBA"
        first["C9"] = "DUPONT"
        first["D9"] = 0
        first["E9"] = 0
        payload = io.BytesIO()
        workbook.save(payload)
        with self.client("meal.admin") as client:
            csrf = self.login(client)
            response = client.post(
                "/api/admin/rationnaire/import",
                files={"file": ("modele-rationnaire.xlsx", payload.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
                headers=csrf,
            )
        self.assertEqual(response.status_code, 200, response.text)
        with closing(sqlite3.connect(self.db_path)) as conn:
            self.assertEqual(conn.execute(
                "SELECT COUNT(*) FROM repas_exclusions WHERE id_agent=? AND date_jour=?",
                (self.present_id, self.week1.isoformat()),
            ).fetchone()[0], 1)

    def test_csv_import_sets_and_removes_full_day_exclusions(self):
        first_day = self.week1
        second_day = self.week1 + timedelta(days=1)
        values = {"lundi_midi": "0", "lundi_soir": "0", "mardi_midi": "1", "mardi_soir": "1"}
        file_content = self.csv_bytes([
            self.row("CBA", "DUPONT", self.week1, values),
            self.row("CBA", "DUPONT", self.week1 + timedelta(days=7)),
        ])
        with self.client("meal.admin") as client:
            csrf = self.login(client)
            response = client.post(
                "/api/admin/rationnaire/import",
                files={"file": ("rationnaire.csv", file_content, "text/csv")},
                headers=csrf,
            )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["exclusions_creees"], 1)
        self.assertEqual(response.json()["exclusions_retirees"], 1)
        with closing(sqlite3.connect(self.db_path)) as conn:
            excluded = {row[0] for row in conn.execute(
                "SELECT date_jour FROM repas_exclusions WHERE id_agent=?", (self.present_id,)
            ).fetchall()}
            self.assertIn(first_day.isoformat(), excluded)
            self.assertNotIn(second_day.isoformat(), excluded)
            self.assertEqual(conn.execute(
                "SELECT COUNT(*) FROM historique_audit WHERE type_action='IMPORT_RATIONNAIRE'"
            ).fetchone()[0], 3)

    def test_xlsx_import_updates_exclusion_using_both_meals(self):
        with self.client("meal.admin") as client:
            csrf = self.login(client)
            exported = client.get("/api/admin/rationnaire/export?format=xlsx")
            self.assertEqual(exported.status_code, 200)
            workbook = load_workbook(io.BytesIO(exported.content))
            worksheet = workbook.worksheets[0]
            row = next(row for row in range(ROSTER_START, 20) if worksheet.cell(row, 3).value == "DUPONT")
            worksheet.cell(row, 4, 0)
            worksheet.cell(row, 5, 0)
            payload = io.BytesIO()
            workbook.save(payload)
            response = client.post(
                "/api/admin/rationnaire/import",
                files={"file": ("rationnaire.xlsx", payload.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
                headers=csrf,
            )
        self.assertEqual(response.status_code, 200, response.text)
        with closing(sqlite3.connect(self.db_path)) as conn:
            self.assertEqual(conn.execute(
                "SELECT COUNT(*) FROM repas_exclusions WHERE id_agent=? AND date_jour=?",
                (self.present_id, self.week1.isoformat()),
            ).fetchone()[0], 1)

    def test_contradictory_csv_pair_is_rejected_without_partial_changes(self):
        values = {"lundi_midi": "0", "lundi_soir": "1"}
        payload = self.csv_bytes([
            self.row("CBA", "DUPONT", self.week1, values),
            self.row("CBA", "DUPONT", self.week1 + timedelta(days=7)),
        ])
        with self.client("meal.admin") as client:
            csrf = self.login(client)
            response = client.post(
                "/api/admin/rationnaire/import",
                files={"file": ("contradictoire.csv", payload, "text/csv")},
                headers=csrf,
            )
        self.assertEqual(response.status_code, 422)
        with closing(sqlite3.connect(self.db_path)) as conn:
            self.assertEqual(conn.execute(
                "SELECT COUNT(*) FROM repas_exclusions WHERE id_agent=?",
                (self.present_id,),
            ).fetchone()[0], 1)
            self.assertEqual(conn.execute(
                "SELECT COUNT(*) FROM historique_audit WHERE type_action='IMPORT_RATIONNAIRE'"
            ).fetchone()[0], 0)

    def test_unknown_or_ambiguous_agent_rejects_whole_import(self):
        payload = self.csv_bytes([
            self.row("CBA", "ABSENT", self.week1, {"lundi_midi": "0", "lundi_soir": "0"}),
            self.row("CBA", "ABSENT", self.week1 + timedelta(days=7)),
        ])
        with self.client("meal.admin") as client:
            csrf = self.login(client)
            response = client.post("/api/admin/rationnaire/import", files={"file": ("absent.csv", payload, "text/csv")}, headers=csrf)
        self.assertEqual(response.status_code, 422)
        with closing(sqlite3.connect(self.db_path)) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM repas_exclusions").fetchone()[0], 2)
        with closing(sqlite3.connect(self.db_path)) as conn:
            conn.execute(
                "INSERT INTO agents(login_windows,nom,prenom,id_role,id_grade) VALUES('meal.same','DUPONT','Zoe',?,?)",
                (self.agent_role, self.cba_id),
            )
            conn.commit()
        ambiguous = self.csv_bytes([
            self.row("CBA", "DUPONT", self.week1, {"lundi_midi": "0", "lundi_soir": "0"}),
            self.row("CBA", "DUPONT", self.week1 + timedelta(days=7)),
        ])
        with self.client("meal.admin") as client:
            csrf = self.login(client)
            response = client.post("/api/admin/rationnaire/import", files={"file": ("ambigu.csv", ambiguous, "text/csv")}, headers=csrf)
        self.assertEqual(response.status_code, 422)
        with closing(sqlite3.connect(self.db_path)) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM repas_exclusions").fetchone()[0], 2)

    def test_import_is_admin_only_and_manager_export_requires_planning_right(self):
        payload = self.csv_bytes([
            self.row("CBA", "DUPONT", self.week1),
            self.row("CBA", "DUPONT", self.week1 + timedelta(days=7)),
        ])
        with self.client("meal.manager") as client:
            csrf = self.login(client)
            response = client.post("/api/admin/rationnaire/import", files={"file": ("r.csv", payload, "text/csv")}, headers=csrf)
            export = client.get("/api/manager/rationnaire/export?format=csv")
        self.assertEqual(response.status_code, 403)
        self.assertEqual(export.status_code, 200, export.text)
        with self.client("meal.present") as client:
            self.login(client)
            denied = client.get("/api/manager/rationnaire/export?format=csv")
        self.assertEqual(denied.status_code, 403)

    def test_manager_rationnaire_view_contains_export_buttons(self):
        with self.client("meal.manager") as client:
            self.login(client)
            response = client.get("/dashboard/manager")
            script = client.get("/html/manager/js/manager-views.js")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(script.status_code, 200)
        self.assertIn('data-manager-rationnaire-export="csv"', script.text)
        self.assertIn('data-manager-rationnaire-export="xlsx"', script.text)


if __name__ == "__main__":
    unittest.main()
