from __future__ import annotations

import sqlite3
from pathlib import Path

from SQL.initialize_database import initialize_database


ROOT = Path(__file__).resolve().parents[1]
SCHEMA = ROOT / "SQL" / "BDD.sql"


def test_first_start_creates_and_migrates_database(tmp_path: Path) -> None:
    database = tmp_path / "data" / "fichier.sqlite"

    result = initialize_database(database, SCHEMA)

    assert result == "created"
    assert database.is_file()
    connection = sqlite3.connect(database)
    try:
        assert connection.execute("PRAGMA integrity_check;").fetchone()[0] == "ok"
        assert connection.execute("SELECT COUNT(*) FROM schema_migrations;").fetchone()[0] == 6
        assert connection.execute("SELECT COUNT(*) FROM agents;").fetchone()[0] == 0
        assert connection.execute("SELECT COUNT(*) FROM services;").fetchone()[0] == 0
    finally:
        connection.close()


def test_second_start_is_idempotent(tmp_path: Path) -> None:
    database = tmp_path / "fichier.sqlite"

    assert initialize_database(database, SCHEMA) == "created"
    assert initialize_database(database, SCHEMA) == "up-to-date"


def test_existing_database_is_backed_up_before_pending_migration(tmp_path: Path) -> None:
    database = tmp_path / "data" / "fichier.sqlite"
    backups = tmp_path / "backups"
    initialize_database(database, SCHEMA)

    connection = sqlite3.connect(database)
    try:
        connection.execute(
            "DELETE FROM schema_migrations WHERE version = ?;",
            ("0005_add_spa_grade_cba",),
        )
        connection.commit()
    finally:
        connection.close()

    result = initialize_database(database, SCHEMA, backups)

    assert result.startswith("migrated (backup:")
    backup_files = list(backups.glob("fichier-before-migrations-*.sqlite"))
    assert len(backup_files) == 1
    connection = sqlite3.connect(backup_files[0])
    try:
        versions = {
            row[0] for row in connection.execute("SELECT version FROM schema_migrations;")
        }
        assert "0005_add_spa_grade_cba" not in versions
        assert connection.execute("PRAGMA integrity_check;").fetchone()[0] == "ok"
    finally:
        connection.close()


def test_unrelated_or_incomplete_database_is_not_recreated(tmp_path: Path) -> None:
    database = tmp_path / "fichier.sqlite"
    connection = sqlite3.connect(database)
    try:
        connection.execute("CREATE TABLE unrelated (id INTEGER PRIMARY KEY);")
        connection.commit()
    finally:
        connection.close()

    try:
        initialize_database(database, SCHEMA)
    except RuntimeError as exc:
        assert "schéma PlanningGénie est incomplet" in str(exc)
    else:
        raise AssertionError("Une base sans schéma PlanningGénie aurait dû être refusée.")

    connection = sqlite3.connect(database)
    try:
        assert connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='unrelated';"
        ).fetchone()
    finally:
        connection.close()
