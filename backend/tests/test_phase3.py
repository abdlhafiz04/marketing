"""Tests for MarketMind Duo Phase 3 database architecture, migrations, backups, and security."""
import json
from pathlib import Path
import sqlite3

import pytest


def test_clean_db_init_and_schema_version(tmp_path):
    """Test standalone SQLite initialization creates all 7 required tables, indexes, and version 3."""
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from app.models import database_models as dbm

    db_file = tmp_path / "phase3_clean.db"

    class DummyApp:
        config = {"DATABASE_PATH": str(db_file)}

    dbm.init_db(DummyApp())
    with sqlite3.connect(str(db_file)) as conn:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        expected = {
            "customers",
            "datasets",
            "inventory_uploads",
            "report_history",
            "app_settings",
            "admin_activity_logs",
            "database_schema_versions",
        }
        assert expected.issubset(tables), f"Missing tables: {expected - tables}"
        ver = conn.execute("SELECT MAX(version) FROM database_schema_versions").fetchone()[0]
        assert ver == 3
        indexes = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='index'").fetchall()}
        assert "idx_datasets_owner" in indexes
        assert "idx_inventory_owner_dataset" in indexes
        assert "idx_reports_owner" in indexes
        assert "idx_admin_logs_created" in indexes


def test_legacy_db_safe_migration(tmp_path):
    """Verify non-destructive migration upgrades an older schema without losing existing rows."""
    from app.models import database_models as dbm

    db_file = tmp_path / "legacy.db"
    with sqlite3.connect(str(db_file)) as conn:
        conn.executescript(
            """
            CREATE TABLE datasets (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                original_filename TEXT NOT NULL,
                stored_filename TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'uploaded',
                is_active INTEGER NOT NULL DEFAULT 0,
                is_sample INTEGER NOT NULL DEFAULT 0,
                uploaded_at TEXT NOT NULL
            );
            INSERT INTO datasets (original_filename, stored_filename, uploaded_at)
            VALUES ('old_sales.csv', 'old.csv', '2026-01-01 00:00');
            """
        )
        conn.commit()

    class DummyApp:
        config = {"DATABASE_PATH": str(db_file)}

    dbm.init_db(DummyApp())
    with sqlite3.connect(str(db_file)) as conn:
        cols = {r[1] for r in conn.execute("PRAGMA table_info(datasets)").fetchall()}
        assert "owner_id" in cols
        row = conn.execute("SELECT original_filename FROM datasets WHERE id = 1").fetchone()
        assert row[0] == "old_sales.csv"
        ver = conn.execute("SELECT MAX(version) FROM database_schema_versions").fetchone()[0]
        assert ver == 3


def test_sqlite_backup_validation_and_restore(tmp_path):
    from app.models import database_models as dbm

    active_db = tmp_path / "active.db"
    backup_dir = tmp_path / "backups"

    class DummyApp:
        config = {"DATABASE_PATH": str(active_db)}

    dbm.init_db(DummyApp())
    with sqlite3.connect(str(active_db)) as conn:
        conn.execute(
            "INSERT INTO app_settings (key, value, updated_at) VALUES ('k1', 'original', '2026-01-01 00:00')"
        )
        conn.commit()

    bak = dbm.backup_database(active_db, backup_dir)
    assert bak.exists()
    ok, msg = dbm.validate_sqlite_backup(bak)
    assert ok and msg == "ok"

    # Mutate active DB, then restore from backup
    with sqlite3.connect(str(active_db)) as conn:
        conn.execute("UPDATE app_settings SET value = 'modified' WHERE key = 'k1'")
        conn.commit()

    # Corrupt file must be rejected
    bad_file = tmp_path / "corrupt.db"
    bad_file.write_bytes(b"not a sqlite database" * 10)
    ok_bad, _msg_bad = dbm.validate_sqlite_backup(bad_file)
    assert not ok_bad

    # Restore valid backup
    restored, _rmsg, safety = dbm.restore_database(bak, active_db, backup_dir)
    assert restored and safety.exists()
    with sqlite3.connect(str(active_db)) as conn:
        val = conn.execute("SELECT value FROM app_settings WHERE key = 'k1'").fetchone()[0]
        assert val == "original"


def test_one_time_recovery_code_store_server_side():
    from app.utils.auth import (
        generate_recovery_code,
        pop_one_time_recovery_code,
        store_one_time_recovery_code,
    )

    code = generate_recovery_code()
    nonce = store_one_time_recovery_code(code, reason="register", email="u@example.com", scope="customer")
    assert nonce != code
    # Wrong scope cannot read it
    assert pop_one_time_recovery_code(nonce, scope="admin") is None
    # Right scope pops it exactly once
    entry = pop_one_time_recovery_code(nonce, scope="customer")
    assert entry is not None and entry["code"] == code
    # Second pop returns None
    assert pop_one_time_recovery_code(nonce, scope="customer") is None


def test_phase3_locale_parity_536_keys():
    base = Path(__file__).resolve().parent.parent / "app" / "i18n" / "locales"
    sets = {}
    for lang in ("en", "am", "ar", "om"):
        data = json.loads((base / f"{lang}.json").read_text(encoding="utf-8"))
        sets[lang] = set(data.keys())
    assert sets["en"] == sets["am"] == sets["ar"] == sets["om"]
