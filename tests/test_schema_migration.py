import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from SQL.migrate import MIGRATION_VERSION, run_migrations


class SchemaMigrationTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "legacy.sqlite"
        with closing(sqlite3.connect(self.db_path)) as conn:
            with conn:
                conn.execute("PRAGMA foreign_keys = ON;")
                conn.execute(
                    """
                    CREATE TABLE agents (
                        id_agent INTEGER PRIMARY KEY
                    );
                    """
                )
                conn.execute(
                    """
                    CREATE TABLE positions_administratives (
                        id_position INTEGER PRIMARY KEY
                    );
                    """
                )

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_migration_adds_version_and_lock_tables_to_legacy_database(self):
        self.assertTrue(run_migrations(self.db_path))

        with closing(sqlite3.connect(self.db_path)) as conn:
            columns = {
                row[1] for row in conn.execute(
                    "PRAGMA table_info(positions_administratives);"
                )
            }
            self.assertIn("version", columns)
            self.assertIn("emplacement", columns)
            agent_columns = {
                row[1] for row in conn.execute("PRAGMA table_info(agents);")
            }
            self.assertIn("id_grade", agent_columns)
            self.assertEqual(
                conn.execute("SELECT libelle FROM grades WHERE code_grade='CPL';").fetchone()[0],
                "Caporal",
            )
            conn.execute(
                "INSERT INTO positions_administratives (id_position) VALUES (7);"
            )
            self.assertEqual(
                conn.execute(
                    "SELECT version FROM positions_administratives WHERE id_position = 7;"
                ).fetchone()[0],
                1,
            )
            tables = {
                row[0] for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table';"
                )
            }
            self.assertIn("auth_sessions", tables)
            self.assertIn("active_edit_locks", tables)
            self.assertIn("lieux_autorises", tables)
            self.assertIn("repas_exclusions", tables)
            places = {
                row[0] for row in conn.execute(
                    "SELECT libelle FROM lieux_autorises ORDER BY libelle;"
                )
            }
            self.assertEqual(
                places,
                {
                    "Angers (49000)",
                    "Tours (37000)",
                    "Le Mans (72000)",
                    "Nantes (44000)",
                    "Saumur (49400)",
                },
            )
            versions = {
                row[0] for row in conn.execute(
                    "SELECT version FROM schema_migrations ORDER BY version;"
                )
            }
            self.assertEqual(
                versions,
                {MIGRATION_VERSION, "0002_add_meal_exclusions_and_places", "0003_seed_default_places", "0004_add_agent_grades", "0005_add_spa_grade_cba", "0006_add_system_mail_config"},
            )

    def test_migration_is_idempotent(self):
        self.assertTrue(run_migrations(self.db_path))
        self.assertFalse(run_migrations(self.db_path))

    def test_default_places_do_not_overwrite_a_configured_list(self):
        with closing(sqlite3.connect(self.db_path)) as conn:
            conn.execute(
                """
                CREATE TABLE lieux_autorises (
                    id_lieu INTEGER PRIMARY KEY AUTOINCREMENT,
                    libelle TEXT NOT NULL UNIQUE,
                    actif INTEGER NOT NULL DEFAULT 1
                );
                """
            )
            conn.execute(
                "INSERT INTO lieux_autorises (libelle, actif) VALUES ('Site personnalisé', 1);"
            )
            conn.commit()

        run_migrations(self.db_path)
        with closing(sqlite3.connect(self.db_path)) as conn:
            places = conn.execute(
                "SELECT libelle FROM lieux_autorises ORDER BY libelle;"
            ).fetchall()
        self.assertEqual(places, [("Site personnalisé",)])

    def test_lock_constraints_enforce_agent_and_position_uniqueness(self):
        run_migrations(self.db_path)

        with closing(sqlite3.connect(self.db_path)) as conn:
            with conn:
                conn.execute("PRAGMA foreign_keys = ON;")
                conn.execute("INSERT INTO agents (id_agent) VALUES (1), (2);")
                conn.execute(
                    "INSERT INTO positions_administratives (id_position) VALUES (10), (20);"
                )
                conn.execute(
                    """
                    INSERT INTO auth_sessions (session_id_hash, id_agent, expires_at)
                    VALUES (?, 1, '2099-01-01 00:00:00');
                    """,
                    ("a" * 64,),
                )
                conn.execute(
                    """
                    INSERT INTO active_edit_locks
                        (id_agent, id_position, session_id_hash, expires_at)
                    VALUES (1, 10, ?, '2099-01-01 00:05:00');
                    """,
                    ("a" * 64,),
                )

            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute(
                    """
                    INSERT INTO active_edit_locks
                        (id_agent, id_position, session_id_hash, expires_at)
                    VALUES (1, 20, ?, '2099-01-01 00:05:00');
                    """,
                    ("a" * 64,),
                )

            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute(
                    """
                    INSERT INTO active_edit_locks
                        (id_agent, id_position, session_id_hash, expires_at)
                    VALUES (2, 20, ?, '2099-01-01 00:05:00');
                    """,
                    ("a" * 64,),
                )


if __name__ == "__main__":
    unittest.main()
