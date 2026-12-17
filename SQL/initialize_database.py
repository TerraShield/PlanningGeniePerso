"""Initialize a PlanningGenie SQLite database before application startup.

A missing database is built in a temporary file from BDD.sql, migrated, checked,
and atomically moved into place. Existing databases are never recreated; pending
migrations are preceded by a SQLite online backup.
"""
from __future__ import annotations

import argparse
import datetime as dt
import importlib
import os
import sqlite3
import sys
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

SQL_DIR = Path(__file__).resolve().parent
MIGRATIONS_DIR = SQL_DIR / "migrations"
REQUIRED_TABLES = {
    "roles", "services", "agents", "workflows",
    "workflow_etapes", "types_positions", "positions_administratives",
    "validations_suivi", "historique_audit",
}


@contextmanager
def _initialization_lock(database: Path) -> Iterator[None]:
    """Serialize initialization across processes on Windows and POSIX."""
    lock_path = database.with_name(database.name + ".init.lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("a+b") as lock_file:
        lock_file.seek(0, os.SEEK_END)
        if lock_file.tell() == 0:
            lock_file.write(b"\0")
            lock_file.flush()
        lock_file.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(lock_file.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            lock_file.seek(0)
            if os.name == "nt":
                msvcrt.locking(lock_file.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)


def _connect(path: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(path, timeout=30.0)
    connection.execute("PRAGMA foreign_keys = ON;")
    connection.execute("PRAGMA busy_timeout = 30000;")
    connection.execute("PRAGMA journal_mode = DELETE;")
    connection.execute("PRAGMA synchronous = FULL;")
    return connection


def _validate_database(path: Path, expected_migrations: set[str]) -> None:
    if not path.is_file() or path.stat().st_size == 0:
        raise RuntimeError(f"Base SQLite absente ou vide après initialisation : {path}")
    connection = _connect(path)
    try:
        integrity = connection.execute("PRAGMA integrity_check;").fetchone()[0]
        if integrity != "ok":
            raise RuntimeError(f"Échec integrity_check : {integrity}")
        violations = connection.execute("PRAGMA foreign_key_check;").fetchall()
        if violations:
            raise RuntimeError(f"{len(violations)} violation(s) de clé étrangère détectée(s).")
        tables = {
            row[0] for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table';"
            )
        }
        missing = (REQUIRED_TABLES | {"grades"}) - tables
        if missing:
            raise RuntimeError("Tables obligatoires absentes : " + ", ".join(sorted(missing)))
        if "schema_migrations" not in tables:
            raise RuntimeError("Table schema_migrations absente.")
        applied = {
            row[0] for row in connection.execute("SELECT version FROM schema_migrations;")
        }
        missing_migrations = expected_migrations - applied
        if missing_migrations:
            raise RuntimeError(
                "Migrations non enregistrées : " + ", ".join(sorted(missing_migrations))
            )
    finally:
        connection.close()


def _backup_database(source: Path, backup_dir: Path) -> Path:
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    backup = backup_dir / f"{source.stem}-before-migrations-{stamp}-{uuid.uuid4().hex[:8]}{source.suffix}"
    src = sqlite3.connect(source, timeout=30.0)
    dst = sqlite3.connect(backup)
    try:
        src.backup(dst)
        dst.commit()
    finally:
        dst.close()
        src.close()
    check = sqlite3.connect(backup)
    try:
        result = check.execute("PRAGMA integrity_check;").fetchone()[0]
        if result != "ok":
            raise RuntimeError(f"La sauvegarde SQLite est invalide : {result}")
    finally:
        check.close()
    return backup


def initialize_database(database: Path, schema_file: Path, backup_dir: Path | None = None) -> str:
    database = Path(database).resolve()
    schema_file = Path(schema_file).resolve()
    if not schema_file.is_file():
        raise FileNotFoundError(f"Schéma initial introuvable : {schema_file}")
    migration_files = sorted(MIGRATIONS_DIR.glob("*.sql"))
    if not migration_files:
        raise FileNotFoundError(f"Aucune migration SQL dans {MIGRATIONS_DIR}")
    expected_migrations = {path.stem for path in migration_files}
    backup_dir = Path(backup_dir).resolve() if backup_dir else database.parent.parent / "backups"

    # Import the existing migration engine; keep one authoritative migration path.
    if str(SQL_DIR) not in sys.path:
        sys.path.insert(0, str(SQL_DIR))
    migrate = importlib.import_module("migrate")

    database.parent.mkdir(parents=True, exist_ok=True)
    with _initialization_lock(database):
        if not database.exists():
            temporary = database.with_name(
                f".{database.name}.initializing-{uuid.uuid4().hex}.tmp"
            )
            try:
                connection = _connect(temporary)
                try:
                    schema_sql = schema_file.read_text(encoding="utf-8-sig")
                    connection.executescript("BEGIN IMMEDIATE;\n" + schema_sql + "\nCOMMIT;")
                except BaseException:
                    if connection.in_transaction:
                        connection.rollback()
                    raise
                finally:
                    connection.close()

                migrate.run_migrations(temporary)
                _validate_database(temporary, expected_migrations)
                os.replace(temporary, database)
                return "created"
            finally:
                for suffix in ("", "-journal", "-wal", "-shm"):
                    candidate = Path(str(temporary) + suffix)
                    if candidate.exists():
                        candidate.unlink()

        # Existing files must be valid PlanningGénie databases, never blank
        # SQLite files or unrelated databases that migrations might mutate.
        connection = _connect(database)
        try:
            integrity = connection.execute("PRAGMA integrity_check;").fetchone()[0]
            if integrity != "ok":
                raise RuntimeError(f"Base existante corrompue : {integrity}")
            tables = {
                row[0] for row in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type='table';"
                )
            }
            missing = REQUIRED_TABLES - tables
            if missing:
                raise RuntimeError(
                    "La base existe mais son schéma PlanningGénie est incomplet : "
                    + ", ".join(sorted(missing))
                )
            applied = (
                {row[0] for row in connection.execute("SELECT version FROM schema_migrations;")}
                if "schema_migrations" in tables else set()
            )
        finally:
            connection.close()

        pending = expected_migrations - applied
        backup = None
        if pending:
            backup = _backup_database(database, backup_dir)
        migrate.run_migrations(database)
        _validate_database(database, expected_migrations)
        return f"migrated (backup: {backup})" if backup else "up-to-date"


def main() -> int:
    parser = argparse.ArgumentParser(description="Initialisation et migrations de la base PlanningGénie.")
    parser.add_argument("--db", type=Path, required=True, help="Chemin de la base SQLite.")
    parser.add_argument("--schema", type=Path, default=SQL_DIR / "BDD.sql", help="Schéma SQL initial.")
    parser.add_argument("--backup-dir", type=Path, help="Dossier des sauvegardes avant migration.")
    args = parser.parse_args()
    try:
        result = initialize_database(args.db, args.schema, args.backup_dir)
        print(f"Base PlanningGénie prête : {result}")
        return 0
    except Exception as exc:
        print(f"Échec de l'initialisation de la base : {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
