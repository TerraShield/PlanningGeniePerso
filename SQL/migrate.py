"""Apply ordered, versioned SQLite schema migrations.

Usage:
    python SQL/migrate.py
    python SQL/migrate.py --db "D:/path/to/fichier.sqlite"

The command deliberately refuses to create a missing database.
"""
import argparse
import os
import sqlite3
import sys
from pathlib import Path
from typing import Iterator

SQL_DIR = Path(__file__).resolve().parent
BASE_DIR = SQL_DIR.parent
PROJECT_ROOT = BASE_DIR.parent
MIGRATIONS_DIR = SQL_DIR / "migrations"
# Kept for callers/tests that refer to the first migration by name.
MIGRATION_VERSION = "0001_add_locking_and_versions"
DEFAULT_DB_PATH = Path(
    os.environ.get(
        "APP_DB_PATH",
        SQL_DIR / "fichier.sqlite"
        if (SQL_DIR / "fichier.sqlite").exists()
        else PROJECT_ROOT / "SQL" / "fichier.sqlite",
    )
)

# Columns are added conditionally here because SQLite versions used by the
# application do not provide ALTER TABLE ... ADD COLUMN IF NOT EXISTS.
_MIGRATION_COLUMNS = {
    "0001_add_locking_and_versions": {
        "positions_administratives": (
            "version",
            "INTEGER NOT NULL DEFAULT 1 CHECK (version >= 1)",
        ),
    },
    "0002_add_meal_exclusions_and_places": {
        "positions_administratives": ("emplacement", "TEXT"),
    },
    "0004_add_agent_grades": {
        "agents": ("id_grade", "INTEGER REFERENCES grades(id_grade) ON DELETE SET NULL"),
    },
}


def _iter_sql_statements(sql_text: str) -> Iterator[str]:
    """Yield complete SQL statements, preserving comments and quoted strings."""
    statement = ""
    for line in sql_text.splitlines():
        statement += line + "\n"
        if sqlite3.complete_statement(statement):
            if statement.strip():
                yield statement
            statement = ""
    if statement.strip():
        raise ValueError("Le fichier de migration contient une instruction SQL incomplète.")


def _table_columns(conn: sqlite3.Connection, table_name: str) -> set[str]:
    return {
        row["name"]
        for row in conn.execute(f"PRAGMA table_info({table_name});").fetchall()
    }


def _ensure_migration_columns(conn: sqlite3.Connection, version: str) -> None:
    if version == "0004_add_agent_grades":
        conn.execute(
            """CREATE TABLE IF NOT EXISTS grades (
                id_grade INTEGER PRIMARY KEY AUTOINCREMENT,
                code_grade TEXT NOT NULL UNIQUE,
                libelle TEXT NOT NULL,
                categorie TEXT NOT NULL,
                ordre_hierarchique INTEGER NOT NULL DEFAULT 0
            );"""
        )
    for table_name, (column_name, column_definition) in _MIGRATION_COLUMNS.get(version, {}).items():
        if table_name not in {
            row["name"]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table';"
            ).fetchall()
        }:
            raise RuntimeError(f"Schéma incompatible : table manquante : {table_name}")
        if column_name not in _table_columns(conn, table_name):
            conn.execute(
                f'ALTER TABLE "{table_name}" ADD COLUMN "{column_name}" {column_definition};'
            )


def run_migrations(db_path: Path) -> bool:
    """Apply every pending migration atomically; return True if any was applied."""
    db_path = Path(db_path)
    if not db_path.is_file():
        raise FileNotFoundError(
            f"Base SQLite introuvable : {db_path}. "
            "La migration ne crée volontairement pas une base vide."
        )
    migration_files = sorted(MIGRATIONS_DIR.glob("*.sql"))
    if not migration_files:
        raise FileNotFoundError(f"Aucun fichier de migration dans {MIGRATIONS_DIR}")

    conn = sqlite3.connect(db_path, timeout=15.0, isolation_level=None)
    conn.row_factory = sqlite3.Row
    applied_any = False
    try:
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.execute("PRAGMA busy_timeout = 15000;")
        current_mode = conn.execute("PRAGMA journal_mode;").fetchone()[0]
        if str(current_mode).upper() != "DELETE":
            resulting_mode = conn.execute("PRAGMA journal_mode = DELETE;").fetchone()[0]
            if str(resulting_mode).upper() != "DELETE":
                raise sqlite3.OperationalError(
                    f"Mode journal SQLite DELETE indisponible (mode obtenu : {resulting_mode})."
                )
        conn.execute("PRAGMA synchronous = FULL;")

        conn.execute("BEGIN IMMEDIATE;")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS schema_migrations (
                version TEXT PRIMARY KEY,
                applied_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            """
        )
        conn.commit()

        for migration_file in migration_files:
            version = migration_file.stem
            conn.execute("BEGIN IMMEDIATE;")
            already_applied = conn.execute(
                "SELECT 1 FROM schema_migrations WHERE version = ?;",
                (version,),
            ).fetchone()
            if already_applied:
                conn.commit()
                continue

            required_tables = {"agents", "positions_administratives"}
            existing_tables = {
                row["name"]
                for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table';"
                ).fetchall()
            }
            missing_tables = required_tables - existing_tables
            if missing_tables:
                raise RuntimeError(
                    "Schéma incompatible : tables manquantes : "
                    + ", ".join(sorted(missing_tables))
                )

            _ensure_migration_columns(conn, version)
            migration_sql = migration_file.read_text(encoding="utf-8")
            for statement in _iter_sql_statements(migration_sql):
                if "types_positions" in statement.lower() and "types_positions" not in existing_tables:
                    continue
                conn.execute(statement)

            violations = conn.execute("PRAGMA foreign_key_check;").fetchall()
            if violations:
                raise RuntimeError(
                    f"La migration {version} créerait {len(violations)} violation(s) de clé étrangère."
                )

            conn.execute(
                "INSERT INTO schema_migrations (version) VALUES (?);",
                (version,),
            )
            conn.commit()
            applied_any = True
            print(f"Migration appliquée : {version}")

        if not applied_any:
            print("Toutes les migrations sont déjà appliquées.")
        return applied_any
    except BaseException:
        if conn.in_transaction:
            conn.rollback()
        raise
    finally:
        conn.close()


def main() -> int:
    parser = argparse.ArgumentParser(description="Migrations du schéma PlanningGénie.")
    parser.add_argument(
        "--db",
        type=Path,
        default=DEFAULT_DB_PATH,
        help="Chemin de la base SQLite (défaut : APP_DB_PATH ou SQL/fichier.sqlite).",
    )
    args = parser.parse_args()
    try:
        run_migrations(args.db)
    except Exception as exc:
        print(f"Échec des migrations : {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
