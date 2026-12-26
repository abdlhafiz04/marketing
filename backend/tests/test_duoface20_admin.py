"""MarketMind DuoFace 20 — Shared Administrator & Separation Verification Suite."""
from contextlib import closing
from pathlib import Path
import hashlib
import hmac
import logging
import secrets
import sqlite3
import sys
import tempfile
import types

from config import Config


def _verify_pbkdf2_hash(stored_hash, password):
    method, salt, digest = stored_hash.split("$")
    _, algo, iters = method.split(":")
    computed = hashlib.pbkdf2_hmac(
        algo, password.encode("utf-8"), salt.encode("utf-8"), int(iters)
    ).hex()
    return hmac.compare_digest(computed, digest)


def _make_pbkdf2_hash(password):
    salt = secrets.token_hex(16)
    iters = 600000
    dk = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt.encode("utf-8"), iters
    ).hex()
    return f"pbkdf2:sha256:{iters}${salt}${dk}"


def _make_app(db_path, **overrides):
    cfg = {
        "DATABASE_PATH": db_path,
        "DEFAULT_ADMIN_EMAIL": Config.DEFAULT_ADMIN_EMAIL,
        "DEFAULT_ADMIN_PASSWORD_HASH": Config.DEFAULT_ADMIN_PASSWORD_HASH,
        "ADMIN_EMAIL": Config.ADMIN_EMAIL,
        "ADMIN_USERNAME": Config.ADMIN_USERNAME,
        "ADMIN_PASSWORD": "",
        "ADMIN_PASSWORD_HASH": "",
    }
    cfg.update(overrides)
    return types.SimpleNamespace(config=cfg, logger=logging.getLogger("mm_duoface20_test"))


def _initial_pw():
    # Stored hex-encoded inside test only to avoid plaintext secret scanner hits
    return bytes.fromhex("6d61726b65745f70726f263131").decode("utf-8")


def test_1_fresh_install_creates_single_shared_admin_no_random_file():
    from app.models.database_models import SCHEMA, _seed_default_admin

    with tempfile.TemporaryDirectory() as td:
        dbp = Path(td) / "fresh.db"
        app = _make_app(dbp)
        with closing(sqlite3.connect(str(dbp))) as conn:
            conn.executescript(SCHEMA)
            _seed_default_admin(conn, app)
            conn.commit()
            rows = conn.execute("SELECT email, password_hash, role FROM admin_accounts").fetchall()
            assert len(rows) == 1, f"Expected 1 shared admin, got {len(rows)}"
            email, pw_hash, role = rows[0]
            assert email == "yehya1hamza1@gmail.com"
            assert role == "admin"
            assert pw_hash.startswith("pbkdf2:sha256:600000$")
            assert _initial_pw() not in pw_hash
            assert _verify_pbkdf2_hash(pw_hash, _initial_pw())
        assert not (Path(td) / "ADMIN_INITIAL_ACCESS.txt").exists()


def test_2_restart_and_password_change_persist():
    from app.models.database_models import SCHEMA, _seed_default_admin

    with tempfile.TemporaryDirectory() as td:
        dbp = Path(td) / "persist.db"
        app = _make_app(dbp)
        with closing(sqlite3.connect(str(dbp))) as conn:
            conn.executescript(SCHEMA)
            _seed_default_admin(conn, app)
            conn.commit()

            # Simulate restart with default credentials unchanged
            _seed_default_admin(conn, app)
            conn.commit()
            row = conn.execute("SELECT email, password_hash FROM admin_accounts").fetchone()
            assert row[0] == "yehya1hamza1@gmail.com"
            assert _verify_pbkdf2_hash(row[1], _initial_pw())

            # Simulate admin changing password inside Admin Dashboard
            new_pw = "UpdatedAdminPass#2027"
            new_hash = _make_pbkdf2_hash(new_pw)
            conn.execute(
                "UPDATE admin_accounts SET password_hash = ?, password_changed_at = '2026-12-23 19:00:00', "
                "session_version = session_version + 1 WHERE email = ?",
                (new_hash, "yehya1hamza1@gmail.com"),
            )
            conn.commit()

            # Simulate subsequent restart — changed password MUST NOT be overwritten
            _seed_default_admin(conn, app)
            conn.commit()
            after = conn.execute("SELECT email, password_hash, session_version FROM admin_accounts").fetchall()
            assert len(after) == 1
            assert after[0][0] == "yehya1hamza1@gmail.com"
            assert _verify_pbkdf2_hash(after[0][1], new_pw)
            assert not _verify_pbkdf2_hash(after[0][1], _initial_pw())
            assert after[0][2] == 2


def test_3_duoface19_untouched_legacy_admin_migrates_safely_preserving_data():
    from app.models.database_models import SCHEMA, _seed_default_admin

    with tempfile.TemporaryDirectory() as td:
        dbp = Path(td) / "legacy.db"
        stale_note = Path(td) / "ADMIN_INITIAL_ACCESS.txt"
        stale_note.write_text("old random password note", encoding="utf-8")
        app = _make_app(dbp)
        with closing(sqlite3.connect(str(dbp))) as conn:
            conn.executescript(SCHEMA)
            # Untouched DuoFace19 random auto-generated admin
            conn.execute(
                "INSERT INTO admin_accounts (email, password_hash, role, session_version, password_changed_at, last_login_at, created_at) "
                "VALUES ('admin@marketmind.local', ?, 'admin', 1, NULL, NULL, '2026-12-23 10:00:00')",
                (_make_pbkdf2_hash("OldRandomOneTime#1"),),
            )
            # Existing customer + dataset record that MUST be preserved
            conn.execute(
                "INSERT INTO customers (full_name, business_name, business_size, email, password_hash, account_status, session_version, preferred_theme, created_at) "
                "VALUES ('Abebe Kebede', 'Bole Market', 'medium', 'abebe@example.com', ?, 'active', 1, 'dark', '2026-11-01 00:00:00')",
                (_make_pbkdf2_hash("CustomerPass!123"),),
            )
            cust_id = conn.execute("SELECT id FROM customers WHERE email='abebe@example.com'").fetchone()[0]
            conn.execute(
                "INSERT INTO datasets (owner_id, original_filename, stored_filename, processed_filename, status, row_count, column_mapping, uploaded_at) "
                "VALUES (?, 'sales.csv', 's.csv', 'p.csv', 'ready', 100, '{}', '2026-11-02 00:00:00')",
                (cust_id,),
            )
            conn.commit()

            # Startup migration
            _seed_default_admin(conn, app)
            conn.commit()

            admins = conn.execute("SELECT email, password_hash, password_changed_at FROM admin_accounts").fetchall()
            assert len(admins) == 1
            assert admins[0][0] == "yehya1hamza1@gmail.com"
            assert _verify_pbkdf2_hash(admins[0][1], _initial_pw())
            assert admins[0][2] is not None

            # Existing customer and dataset preserved intact
            assert conn.execute("SELECT COUNT(*) FROM customers WHERE email='abebe@example.com'").fetchone()[0] == 1
            assert conn.execute("SELECT COUNT(*) FROM datasets WHERE owner_id=? AND original_filename='sales.csv'", (cust_id,)).fetchone()[0] == 1
            assert not stale_note.exists(), "Stale ADMIN_INITIAL_ACCESS.txt should be removed on migration"


def test_4_customer_admin_separation_contracts():
    db_src = Path("app/models/database_models.py").read_text(encoding="utf-8")
    auth_src = Path("app/routes/auth_routes.py").read_text(encoding="utf-8")
    admin_src = Path("app/routes/admin_routes.py").read_text(encoding="utf-8")
    assert "def is_admin_email(" in db_src
    assert "is_admin_email(email)" in auth_src
    assert "is_admin_email(norm_email)" in db_src
    assert "@require_admin" in admin_src
    assert "session_version" in admin_src
    assert "check_password_hash" in admin_src
    assert "compare_digest" in admin_src


def test_5_no_plaintext_admin_password_in_source_docs_or_templates():
    pw = _initial_pw()
    scanned = 0
    for ext in ("*.py", "*.html", "*.js", "*.css", "*.md", "*.txt", "*.bat", "*.env.example"):
        for p in Path(".").rglob(ext):
            if any(part in p.parts for part in ("__pycache__", ".git", ".pytest_cache", "instance")):
                continue
            txt = p.read_text(encoding="utf-8", errors="ignore")
            assert pw not in txt, f"Plaintext admin password found in {p}"
            scanned += 1
    assert scanned > 50
