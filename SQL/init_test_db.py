import os
import sqlite3
from datetime import date, timedelta
from pathlib import Path

# Définit les chemins vers ton BDD.sql existant et le fichier SQLite cible
BASE_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = BASE_DIR.parent
SCHEMA_PATH = Path(os.environ.get("APP_SCHEMA_PATH", PROJECT_ROOT / "SQL" / "BDD.sql"))
DB_PATH = Path(os.environ.get("APP_DB_PATH", PROJECT_ROOT / "SQL" / "fichier.sqlite"))


def read_sql_file(path: Path) -> str:
    # Lit le fichier SQL en UTF-8 puis se rabat sur Windows-1252 si nécessaire
    try:
        return path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return path.read_text(encoding="cp1252")


def build_and_seed_db() -> None:
    # Vérifie que BDD.sql est présent
    if not SCHEMA_PATH.exists():
        raise FileNotFoundError(f"Fichier BDD.sql introuvable : {SCHEMA_PATH}")

    # Crée le dossier parent du fichier SQLite si besoin
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    # Charge le contenu de BDD.sql
    schema_sql = read_sql_file(SCHEMA_PATH)

    # Ouvre la connexion SQLite et exécute BDD.sql
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.executescript(schema_sql)

        # Insère les rôles de base
        roles_data = [
            ("AGENT", "Agent", 0, 0, 0),
            ("MANAGER", "Responsable N+1 / N+2", 1, 0, 0),
            ("SECRETARIAT", "Secrétariat", 0, 1, 0),
            ("ADMIN", "Administrateur Système", 1, 1, 1),
        ]
        conn.executemany(
            """
            INSERT OR IGNORE INTO roles (code_role, libelle, peut_valider, vue_globale, acces_admin)
            VALUES (?, ?, ?, ?, ?);
            """,
            roles_data,
        )

        # Insère les services de test
        services_data = [
            ("Direction / Commandement", "DIR", None),
            ("Section Numérique et Innovation", "SNI", 1),
            ("Secrétariat Général", "SEC", 1),
        ]
        conn.executemany(
            """
            INSERT OR IGNORE INTO services (nom_service, code_section, id_service_parent)
            VALUES (?, ?, ?);
            """,
            services_data,
        )

        # Récupère les identifiants des rôles et services
        role_ids = dict(conn.execute("SELECT code_role, id_role FROM roles;").fetchall())
        service_ids = dict(
            conn.execute("SELECT nom_service, id_service FROM services;").fetchall()
        )

        # Insère les agents de test (sans solde_conges / solde_rtt)
        agents_data = [
            (
                "MAT001",
                "admin_tartenson",
                "TARTENSON",
                "Julien",
                "julien.tartenson@ecole-genie.local",
                role_ids["ADMIN"],
                service_ids["Section Numérique et Innovation"],
                None,
                1,
            ),
            (
                "MAT002",
                "p.martin",
                "MARTIN",
                "Paul",
                "paul.martin@ecole-genie.local",
                role_ids["MANAGER"],
                service_ids["Section Numérique et Innovation"],
                None,
                1,
            ),
            (
                "MAT003",
                "j.dupont",
                "DUPONT",
                "Jean",
                "jean.dupont@ecole-genie.local",
                role_ids["AGENT"],
                service_ids["Section Numérique et Innovation"],
                None,
                1,
            ),
            (
                "MAT004",
                "s.bernard",
                "BERNARD",
                "Sophie",
                "sophie.bernard@ecole-genie.local",
                role_ids["SECRETARIAT"],
                service_ids["Secrétariat Général"],
                None,
                1,
            ),
        ]
        conn.executemany(
            """
            INSERT OR IGNORE INTO agents (
                matricule, login_windows, nom, prenom, email,
                id_role, id_service, id_responsable_n1, actif
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?);
            """,
            agents_data,
        )

        # Rattache la hiérarchie N+1 / N+2
        agent_ids = dict(
            conn.execute("SELECT login_windows, id_agent FROM agents;").fetchall()
        )
        conn.execute(
            "UPDATE agents SET id_responsable_n1 = ? WHERE login_windows = ?;",
            (agent_ids["admin_tartenson"], "p.martin"),
        )
        conn.execute(
            "UPDATE agents SET id_responsable_n1 = ? WHERE login_windows = ?;",
            (agent_ids["p.martin"], "j.dupont"),
        )

        # Insère un workflow standard à 2 étapes si absent
        existing_wf = conn.execute(
            "SELECT id_workflow FROM workflows WHERE nom_workflow = ?;",
            ("Circuit Standard N+1 -> N+2",),
        ).fetchone()

        if not existing_wf:
            cursor = conn.execute(
                """
                INSERT INTO workflows (nom_workflow, description, actif)
                VALUES (?, ?, 1);
                """,
                ("Circuit Standard N+1 -> N+2", "Validation hiérarchique par N+1 puis N+2"),
            )
            workflow_id = cursor.lastrowid
            conn.executemany(
                """
                INSERT OR IGNORE INTO workflow_etapes (id_workflow, ordre_etape, type_valideur, id_role_cible)
                VALUES (?, ?, ?, ?);
                """,
                [
                    (workflow_id, 1, "N+1", None),
                    (workflow_id, 2, "N+2", None),
                ],
            )
        else:
            workflow_id = existing_wf[0]

        # Insère les types de positions / missions (sans CONGE)
        types_pos_data = [
            ("PRESENT", "Présent au poste", "PRESENCE", "#15803d", 1, 0, workflow_id, 1),
            ("MISSION", "Mission extérieure", "ACTIVITE_EXT", "#0369a1", 0, 0, None, 1),
            ("STAGE", "Stage", "ACTIVITE_EXT", "#7e22ce", 0, 0, None, 1),
            ("ABS_EXCEP", "Absence exceptionnelle", "ABSENCE_EXCEPTIONNELLE", "#e1000f", 0, 1, workflow_id, 1),
        ]
        conn.executemany(
            """
            INSERT OR IGNORE INTO types_positions (
                code_type, libelle, categorie, couleur_hex,
                compte_rationnaire, necessite_validation, id_workflow_defaut, actif
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?);
            """,
            types_pos_data,
        )

        # Insère les paramètres applicatifs initiaux
        params_data = [
            ("QUOTA_ABSENCE_ALERTE_PCT", "30", "FLOAT", "Seuil d'alerte de quota d'absence d'équipe en pourcentage"),
            ("COMPTER_EN_ATTENTE_RATIONNAIRE", "0", "BOOL", "Inclure ou non les positions EN_ATTENTE dans le calcul S+1"),
        ]
        conn.executemany(
            """
            INSERT OR IGNORE INTO parametres_application (cle_parametre, valeur_parametre, type_donnee, description)
            VALUES (?, ?, ?, ?);
            """,
            params_data,
        )

        # Insère des positions et missions de test pour tous les agents (uniquement si la table est vide)
        existing_positions_count = conn.execute(
            "SELECT COUNT(*) FROM positions_administratives;"
        ).fetchone()[0]

        if existing_positions_count == 0:
            type_ids = dict(
                conn.execute("SELECT code_type, id_type_position FROM types_positions;").fetchall()
            )
            today = date.today()
            month_start = today.replace(day=1)

            positions_data = [
                # Jean Dupont (j.dupont)
                (
                    agent_ids["j.dupont"],
                    type_ids["PRESENT"],
                    month_start.isoformat(),
                    "MATIN",
                    (month_start + timedelta(days=5)).isoformat(),
                    "APRES_MIDI",
                    "Présence normale au service",
                    "VALIDE",
                    1,
                    agent_ids["j.dupont"],
                ),
                (
                    agent_ids["j.dupont"],
                    type_ids["MISSION"],
                    (today + timedelta(days=1)).isoformat(),
                    "MATIN",
                    (today + timedelta(days=2)).isoformat(),
                    "APRES_MIDI",
                    "Mission reconnaissance terrain",
                    "VALIDE",
                    1,
                    agent_ids["p.martin"],
                ),
                (
                    agent_ids["j.dupont"],
                    type_ids["ABS_EXCEP"],
                    (today + timedelta(days=4)).isoformat(),
                    "MATIN",
                    (today + timedelta(days=4)).isoformat(),
                    "APRES_MIDI",
                    "Convocation administrative (1h30)",
                    "VALIDE",
                    2,
                    agent_ids["j.dupont"],
                ),
                # Paul Martin (p.martin)
                (
                    agent_ids["p.martin"],
                    type_ids["PRESENT"],
                    month_start.isoformat(),
                    "MATIN",
                    (month_start + timedelta(days=6)).isoformat(),
                    "APRES_MIDI",
                    "Encadrement Section Numérique et Innovation",
                    "VALIDE",
                    1,
                    agent_ids["p.martin"],
                ),
                (
                    agent_ids["p.martin"],
                    type_ids["MISSION"],
                    (today + timedelta(days=2)).isoformat(),
                    "MATIN",
                    (today + timedelta(days=3)).isoformat(),
                    "APRES_MIDI",
                    "Réunion de coordination technique",
                    "VALIDE",
                    1,
                    agent_ids["admin_tartenson"],
                ),
                # Julien Tartenson (admin_tartenson)
                (
                    agent_ids["admin_tartenson"],
                    type_ids["PRESENT"],
                    month_start.isoformat(),
                    "MATIN",
                    (month_start + timedelta(days=7)).isoformat(),
                    "APRES_MIDI",
                    "Administration système et suivi",
                    "VALIDE",
                    1,
                    agent_ids["admin_tartenson"],
                ),
                (
                    agent_ids["admin_tartenson"],
                    type_ids["STAGE"],
                    (today + timedelta(days=5)).isoformat(),
                    "MATIN",
                    (today + timedelta(days=6)).isoformat(),
                    "APRES_MIDI",
                    "Session perfectionnement technique",
                    "VALIDE",
                    1,
                    agent_ids["admin_tartenson"],
                ),
                # Sophie Bernard (s.bernard)
                (
                    agent_ids["s.bernard"],
                    type_ids["PRESENT"],
                    month_start.isoformat(),
                    "MATIN",
                    (month_start + timedelta(days=8)).isoformat(),
                    "APRES_MIDI",
                    "Accueil et gestion Secrétariat Général",
                    "VALIDE",
                    1,
                    agent_ids["s.bernard"],
                ),
                (
                    agent_ids["s.bernard"],
                    type_ids["MISSION"],
                    (today + timedelta(days=3)).isoformat(),
                    "MATIN",
                    (today + timedelta(days=3)).isoformat(),
                    "APRES_MIDI",
                    "Déplacement liaison administrative",
                    "VALIDE",
                    1,
                    agent_ids["s.bernard"],
                ),
            ]

            conn.executemany(
                """
                INSERT INTO positions_administratives (
                    id_agent, id_type_position, date_debut, demi_journee_debut,
                    date_fin, demi_journee_fin, motif, statut_global,
                    etape_courante, saisi_par
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                """,
                positions_data,
            )

        conn.commit()

    print(f"Base créée depuis BDD.sql et initialisée : {DB_PATH}")


if __name__ == "__main__":
    build_and_seed_db()