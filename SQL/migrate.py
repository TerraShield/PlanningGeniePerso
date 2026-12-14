"""Apply versioned SQLite schema migrations before starting the application.

Usage:
    python SQL/migrate.py
    python SQL/migrate.py --db "D:/path/to/fichier.sqlite"

The command deliberately refuses to create a missing database.
"""
import argparse
import sqlite3
import sys
from pathlib import Path
from typing import Iterator

SQL_DIR = Path(__file__).resolve().parent
BASE_DIR = SQL_DIR.parent
PROJECT_ROOT = BASE_DIR.parent
MIGRATIONS_DIR = SQL_DIR / "migrations"
MIGRATION_VERSION = "0001_add_locking_and_versions"
MIGRATION_FILE = MIGRATIONS_DIR / f"{MIGRATION_VERSION}.sql"
DEFAULT_DB_PATH = Path(
    __import__("os").environ.get(
        "APP_DB_PATH",
        SQL_DIR / "fichier.sqlite"
        if (SQL_DIR / "fichier.sqlite").exists()
        else PROJECT_ROOT / "SQL" / "fichier.sqlite",
    )
)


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


def run_migrations(db_path: Path) -> bool:
    """Apply pending migrations atomically. Return True if one was applied."""
    db_path = Path(db_path)
    if not db_path.is_file():
        raise FileNotFoundError(
            f"Base SQLite introuvable : {db_path}. "
            "La migration ne crée volontairement pas une base vide."
        )
    if not MIGRATION_FILE.is_file():
        raise FileNotFoundError(f"Fichier de migration introuvable : {MIGRATION_FILE}")

    conn = sqlite3.connect(
        db_path,
        timeout=15.0,
        isolation_level=None,
    )
    conn.row_factory = sqlite3.Row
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

        already_applied = conn.execute(
            "SELECT 1 FROM schema_migrations WHERE version = ?;",
            (MIGRATION_VERSION,),
        ).fetchone()
        if already_applied:
            conn.commit()
            print(f"Migration déjà appliquée : {MIGRATION_VERSION}")
            return False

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

        if "version" not in _table_columns(conn, "positions_administratives"):
            conn.execute(
                """
                ALTER TABLE positions_administratives
                ADD COLUMN version INTEGER NOT NULL DEFAULT 1
                CHECK (version >= 1);
                """
            )

        migration_sql = MIGRATION_FILE.read_text(encoding="utf-8")
        for statement in _iter_sql_statements(migration_sql):
            conn.execute(statement)

        violations = conn.execute("PRAGMA foreign_key_check;").fetchall()
        if violations:
            raise RuntimeError(
                f"La migration créerait {len(violations)} violation(s) de clé étrangère."
            )

        conn.execute(
            "INSERT INTO schema_migrations (version) VALUES (?);",
            (MIGRATION_VERSION,),
        )
        conn.commit()
        print(f"Migration appliquée : {MIGRATION_VERSION}")
        return True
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
