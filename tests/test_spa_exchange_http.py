"""Synthetic end-to-end coverage for SPA CSV/XLSX imports and exports."""

import io
import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import date, datetime, timedelta
from pathlib import Path

from fastapi.testclient import TestClient
from openpyxl import load_workbook

from app import create_app
from db.connection import DatabaseConnectionManager


class FakeIdentityProvider:
    def __init__(self, login):
        self.login = login

    def get_authenticated_login(self, request):
        return self.login


class SpaExchangeHttpTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp.name) / "spa.sqlite"
        schema = Path(__file__).resolve().parents[1] / "SQL" / "BDD.sql"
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
                "INSERT INTO agents(login_windows,nom,prenom,id_role) VALUES('spa.admin','Admin','Test',?)",
                (self.admin_role,),
            ).lastrowid
            self.manager_id = conn.execute(
                "INSERT INTO agents(login_windows,nom,prenom,id_role) VALUES('spa.manager','Manager','Test',?)",
                (self.manager_role,),
            ).lastrowid
            service_id = conn.execute(
                "INSERT INTO services(nom_service,code_section) VALUES('Section test','ST')"
            ).lastrowid
            self.agent_id = conn.execute(
                """INSERT INTO agents(login_windows,nom,prenom,id_role,id_responsable_n1,id_service)
                   VALUES('spa.agent','Dupont','Élodie',?,?,?)""",
                (self.agent_role,self.manager_id,service_id),
            ).lastrowid
            self.cba_id = conn.execute("SELECT id_grade FROM grades WHERE code_grade='CBA'").fetchone()[0]
            self.cdt_id = conn.execute("SELECT id_grade FROM grades WHERE code_grade='CDT'").fetchone()[0]
            self.conge_id = conn.execute(
                "INSERT INTO types_positions(code_type,libelle,categorie) VALUES('CONGE','Congé','AUTRE')"
            ).lastrowid
            self.mission_id = conn.execute(
                "INSERT INTO types_positions(code_type,libelle,categorie) VALUES('MISSION','Mission','ACTIVITE_EXT')"
            ).lastrowid
            self.stage_id = conn.execute(
                "INSERT INTO types_positions(code_type,libelle,categorie) VALUES('STAGE','Stage','ACTIVITE_EXT')"
            ).lastrowid
            self.absence_id = conn.execute(
                "INSERT INTO types_positions(code_type,libelle,categorie) VALUES('ABSENCE','Absence','AUTRE')"
            ).lastrowid
            self.abs_excep_id = conn.execute(
                "INSERT INTO types_positions(code_type,libelle,categorie) VALUES('ABS_EXCEP','Absence exceptionnelle','AUTRE')"
            ).lastrowid
            conn.commit()
        self.future = (date.today() + timedelta(days=30)).isoformat()

    def tearDown(self):
        self.temp.cleanup()

    def client(self, login):
        app = create_app(
            db_manager_override=DatabaseConnectionManager(self.db_path),
            identity_provider=FakeIdentityProvider(login),
            public_origin_override="https://planning-genie.test",
        )
        return TestClient(app, base_url="https://planning-genie.test",
                          headers={"Origin":"https://planning-genie.test"})

    @staticmethod
    def login(client):
        response = client.post("/api/auth/login")
        if response.status_code != 200:
            raise AssertionError(response.text)

    @staticmethod
    def csrf(client):
        return {"X-CSRF-Token": client.cookies.get("planning_genie_csrf")}

    def add_position(self, code_id, code, offset=30, status="VALIDE", motif="Test"):
        start = (date.today() + timedelta(days=offset)).isoformat()
        end = (date.today() + timedelta(days=offset+1)).isoformat()
        with closing(sqlite3.connect(self.db_path)) as conn:
            conn.execute(
                """INSERT INTO positions_administratives
                   (id_agent,id_type_position,date_debut,date_fin,motif,emplacement,statut_global,saisi_par)
                   VALUES(?,?,?,?,?,?,?,?)""",
                (self.agent_id,code_id,start,end,motif,"Angers (49000)" if code in {"STAGE","MISSION"} else None,status,self.admin_id),
            )
            conn.execute("UPDATE agents SET id_grade=? WHERE id_agent=?",(self.cba_id,self.agent_id))
            conn.commit()
        return start, end

    def test_admin_spa_xlsx_export_uses_template_and_current_positions(self):
        start, end = self.add_position(self.conge_id,"CONGE")
        with self.client("spa.admin") as client:
            self.login(client)
            response = client.get("/api/admin/spa/export?format=xlsx")
        self.assertEqual(response.status_code,200,response.text)
        workbook = load_workbook(io.BytesIO(response.content),data_only=False)
        sheet = workbook.active
        self.assertTrue(sheet["I1"].value.startswith("SPA DGF-CDT G7"))
        agent_row=next(row for row in range(12,sheet.max_row+1) if sheet.cell(row,4).value=="Dupont")
        self.assertEqual(sheet.cell(agent_row,2).value,"OFF")
        self.assertEqual(sheet.cell(agent_row,3).value,"CBA")
        self.assertEqual(sheet.cell(agent_row,5).value,"Élodie")
        self.assertEqual(sheet.cell(agent_row,6).value,datetime.strptime(start,"%Y-%m-%d").strftime("%d/%m/%y"))
        self.assertEqual(sheet.cell(agent_row,7).value,datetime.strptime(end,"%Y-%m-%d").strftime("%d/%m/%y"))
        self.assertIn("COUNTIF",sheet["B5"].value)
        self.assertNotEqual(sheet.cell(agent_row,4).value,"TARTENSON")

    def test_spa_csv_export_import_round_trip_updates_without_duplicate(self):
        start, end = self.add_position(self.conge_id,"CONGE")
        with self.client("spa.admin") as client:
            self.login(client)
            exported = client.get("/api/admin/spa/export?format=csv")
            self.assertEqual(exported.status_code,200,exported.text)
            imported = client.post("/api/admin/spa/import",files={
                "file":("spa.csv",exported.content,"text/csv")},headers=self.csrf(client))
        self.assertEqual(imported.status_code,200,imported.text)
        self.assertEqual(imported.json()["positions_created"],0)
        with closing(sqlite3.connect(self.db_path)) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM positions_administratives WHERE id_agent=?",(self.agent_id,)).fetchone()[0],1)
            self.assertEqual(conn.execute("SELECT id_grade FROM agents WHERE id_agent=?",(self.agent_id,)).fetchone()[0],self.cba_id)
            self.assertEqual(conn.execute("SELECT date_debut,date_fin FROM positions_administratives WHERE id_agent=?",(self.agent_id,)).fetchone(),(start,end))

    def test_spa_import_accepts_multiple_files_atomically(self):
        with closing(sqlite3.connect(self.db_path)) as conn:
            conn.execute(
                "INSERT INTO agents(login_windows,nom,prenom,id_role) VALUES('spa.other','Martin','Alice',?)",
                (self.agent_role,),
            )
            conn.commit()
        second_date = (date.today() + timedelta(days=40)).isoformat()
        header = "categorie;grade;nom;prenom;conge_du_au\n"
        first = (header + f"OFF;CBA;Dupont;Élodie;{self.future} - {self.future}\n").encode("utf-8-sig")
        second = (header + f"OFF;CDT;Martin;Alice;{second_date} - {second_date}\n").encode("utf-8-sig")
        with self.client("spa.admin") as client:
            self.login(client)
            response = client.post(
                "/api/admin/spa/import",
                files=[
                    ("file", ("spa-a.csv", first, "text/csv")),
                    ("file", ("spa-b.csv", second, "text/csv")),
                ],
                headers=self.csrf(client),
            )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["positions_created"], 2)
        self.assertEqual(response.json()["files_processed"], 2)
        with closing(sqlite3.connect(self.db_path)) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM positions_administratives").fetchone()[0], 2)

    def test_spa_multi_file_import_rejects_all_files_when_one_agent_is_unknown(self):
        header = "categorie;grade;nom;prenom;conge_du_au\n"
        valid = (header + f"OFF;CBA;Dupont;Élodie;{self.future} - {self.future}\n").encode("utf-8-sig")
        invalid = (header + f"OFF;CDT;Absent;Inconnu;{self.future} - {self.future}\n").encode("utf-8-sig")
        with self.client("spa.admin") as client:
            self.login(client)
            response = client.post(
                "/api/admin/spa/import",
                files=[
                    ("file", ("spa-valide.csv", valid, "text/csv")),
                    ("file", ("spa-invalide.csv", invalid, "text/csv")),
                ],
                headers=self.csrf(client),
            )
        self.assertEqual(response.status_code, 422, response.text)
        self.assertIn("spa-invalide.csv", response.text)
        with closing(sqlite3.connect(self.db_path)) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM positions_administratives").fetchone()[0], 0)

    def test_spa_xlsx_export_can_be_reimported(self):
        self.add_position(self.conge_id,"CONGE")
        with self.client("spa.admin") as client:
            self.login(client)
            exported=client.get("/api/admin/spa/export?format=xlsx")
            self.assertEqual(exported.status_code,200,exported.text)
            imported=client.post("/api/admin/spa/import",files={"file":("spa.xlsx",exported.content,"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},headers=self.csrf(client))
        self.assertEqual(imported.status_code,200,imported.text)
        self.assertEqual(imported.json()["positions_created"],0)
        with closing(sqlite3.connect(self.db_path)) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM positions_administratives WHERE id_agent=?",(self.agent_id,)).fetchone()[0],1)

    def test_xlsx_export_expands_roster_without_overwriting_instructions(self):
        with closing(sqlite3.connect(self.db_path)) as conn:
            for index in range(3):
                conn.execute("INSERT INTO agents(login_windows,nom,prenom,id_role) VALUES(?,?,?,?)",(f"spa.extra{index}",f"Extra{index}","Test",self.agent_role))
            conn.commit()
        with self.client("spa.admin") as client:
            self.login(client)
            response=client.get("/api/admin/spa/export?format=xlsx")
        self.assertEqual(response.status_code,200,response.text)
        sheet=load_workbook(io.BytesIO(response.content),data_only=False).active
        self.assertEqual(sum(bool(sheet.cell(row,4).value) for row in range(12,18)),6)
        self.assertIn("ATTENTION",str(sheet["H5"].value).upper())
        self.assertIn("A18:Z18",{str(item) for item in sheet.merged_cells.ranges})

    def test_spa_csv_import_creates_position_and_updates_grade(self):
        csv_text = "titre;SPA DGF-CDT G7\n" + "categorie;grade;nom;prenom;conge_du_au;stage_du_au;mission_du_au;absence_du_au;observation\n" + f"OFF;CDT;Dupont;Élodie;{self.future} - {self.future};;;;"
        with self.client("spa.admin") as client:
            self.login(client)
            response = client.post("/api/admin/spa/import",files={"file":("spa.csv",csv_text.encode("utf-8-sig"),"text/csv")},headers=self.csrf(client))
        self.assertEqual(response.status_code,200,response.text)
        self.assertEqual(response.json()["positions_created"],1)
        with closing(sqlite3.connect(self.db_path)) as conn:
            row=conn.execute("SELECT p.statut_global,p.date_debut,g.code_grade FROM positions_administratives p JOIN agents a ON a.id_agent=p.id_agent JOIN grades g ON g.id_grade=a.id_grade WHERE a.id_agent=?",(self.agent_id,)).fetchone()
        self.assertEqual(row,("VALIDE",self.future,"CDT"))

    def test_spa_import_updates_single_matching_period_and_keeps_status(self):
        old_start, _ = self.add_position(self.conge_id,"CONGE",offset=30,status="EN_ATTENTE")
        new_start = (date.today()+timedelta(days=45)).isoformat()
        with self.client("spa.admin") as client:
            self.login(client)
            response=client.post("/api/admin/spa/import",files={
                "file":("spa.csv",f"categorie;grade;nom;prenom;conge_du_au\nOFF;CBA;Dupont;Élodie;{new_start} - {new_start}\n","text/csv")
            },headers=self.csrf(client))
        self.assertEqual(response.status_code,200,response.text)
        self.assertEqual(response.json()["positions_updated"],1)
        with closing(sqlite3.connect(self.db_path)) as conn:
            row=conn.execute("SELECT id_position,date_debut,statut_global,version FROM positions_administratives WHERE id_agent=?",(self.agent_id,)).fetchone()
            audits=conn.execute("SELECT COUNT(*) FROM historique_audit WHERE type_action='IMPORT_SPA' AND anciennes_valeurs IS NOT NULL").fetchone()[0]
        self.assertEqual(row[1:],(new_start,"EN_ATTENTE",2))
        self.assertEqual(audits,1)

    def test_spa_import_resolves_mission_place_from_observation(self):
        csv_text=("categorie;grade;nom;prenom;mission_du_au;observation\n"
                  f"OFF;CBA;Dupont;Élodie;{self.future} - {self.future};Reconnaissance — Angers (49000)\n")
        with self.client("spa.admin") as client:
            self.login(client)
            response=client.post("/api/admin/spa/import",files={"file":("spa.csv",csv_text,"text/csv")},headers=self.csrf(client))
        self.assertEqual(response.status_code,200,response.text)
        with closing(sqlite3.connect(self.db_path)) as conn:
            row=conn.execute("SELECT p.motif,p.emplacement FROM positions_administratives p WHERE p.id_agent=?",(self.agent_id,)).fetchone()
        self.assertEqual(row,("Reconnaissance","Angers (49000)"))

    def test_spa_import_requires_observation_for_absence(self):
        csv_text=("categorie;grade;nom;prenom;absence_du_au;observation\n"
                  f"OFF;CBA;Dupont;Élodie;{self.future} - {self.future};\n")
        with self.client("spa.admin") as client:
            self.login(client)
            response=client.post("/api/admin/spa/import",files={"file":("spa.csv",csv_text,"text/csv")},headers=self.csrf(client))
        self.assertEqual(response.status_code,422,response.text)
        with closing(sqlite3.connect(self.db_path)) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM positions_administratives").fetchone()[0],0)

    def test_spa_import_missing_agent_is_atomic(self):
        csv_text = "categorie;grade;nom;prenom;conge_du_au\nOFF;CDT;Absent;Inconnu;"+self.future+" - "+self.future+"\n"
        with self.client("spa.admin") as client:
            self.login(client)
            response=client.post("/api/admin/spa/import",files={"file":("spa.csv",csv_text,"text/csv")},headers=self.csrf(client))
        self.assertEqual(response.status_code,422,response.text)
        with closing(sqlite3.connect(self.db_path)) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM positions_administratives").fetchone()[0],0)
            self.assertIsNone(conn.execute("SELECT id_grade FROM agents WHERE id_agent=?",(self.agent_id,)).fetchone()[0])

    def test_spa_import_is_admin_only(self):
        with self.client("spa.agent") as client:
            self.login(client)
            response=client.post("/api/admin/spa/import",files={"file":("spa.csv","nom;prenom\nDupont;Élodie\n","text/csv")},headers=self.csrf(client))
        self.assertEqual(response.status_code,403)

    def test_manager_spa_export_is_limited_to_direct_team(self):
        with closing(sqlite3.connect(self.db_path)) as conn:
            conn.execute("INSERT INTO agents(login_windows,nom,prenom,id_role) VALUES('spa.outside','Hors','Equipe',?)",(self.agent_role,))
            conn.commit()
        with self.client("spa.manager") as client:
            self.login(client)
            response=client.get("/api/manager/spa/export?format=csv")
        self.assertEqual(response.status_code,200,response.text)
        self.assertIn("Dupont",response.content.decode("utf-8-sig"))
        self.assertNotIn("Hors",response.content.decode("utf-8-sig"))

    def test_spa_grade_mapping_is_admin_configurable_and_audited(self):
        with self.client("spa.admin") as client:
            self.login(client)
            response=client.put("/api/admin/spa/grade-map",json={"grade_map":{"OFFICIER":"CIVIL","SOUS_OFFICIER":"S/OFF","MDR":"EVAT","CIVIL":"OFF"}},headers=self.csrf(client))
        self.assertEqual(response.status_code,200,response.text)
        self.assertEqual(response.json()["grade_map"]["OFFICIER"],"CIVIL")
        with closing(sqlite3.connect(self.db_path)) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM historique_audit WHERE type_action='MODIFICATION_PARAMETRE_SPA'").fetchone()[0],1)

    def test_application_serves_spa_controls_for_admin_and_manager(self):
        with self.client("spa.admin") as client:
            admin_page=client.get("/admin")
            admin_script=client.get("/html/admin/js/admin-spa.js")
            manager_tools=client.get("/html/manager/partials/tools.html")
        self.assertEqual(admin_page.status_code,200)
        self.assertIn('id="btn-import-spa"',admin_page.text)
        self.assertIn('id="admin-spa-file-input" type="file" accept=".csv,.xlsx" multiple',admin_page.text)
        self.assertIn('id="btn-export-spa-xlsx"',admin_page.text)
        self.assertEqual(admin_script.status_code,200)
        self.assertIn("/api/admin/spa/import",admin_script.text)
        self.assertEqual(manager_tools.status_code,200)
        self.assertIn('id="btn-manager-spa-xlsx"',manager_tools.text)


if __name__ == "__main__":
    unittest.main()
