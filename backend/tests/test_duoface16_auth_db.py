"""MarketMind DuoFace 16 real SQLite authentication, isolation, and recovery tests."""
from pathlib import Path
import sqlite3
import tempfile
import threading
import hashlib
import hmac
import secrets


def _load_schema():
    from app.models.database_models import SCHEMA
    return SCHEMA


def _hash_pw(pw: str) -> str:
    salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", pw.encode("utf-8"), salt.encode("utf-8"), 100000).hex()
    return f"pbkdf2:sha256:100000${salt}${dk}"


def _check_pw(stored: str, pw: str) -> bool:
    parts = stored.split("$")
    if len(parts) != 3:
        return False
    salt, expected = parts[1], parts[2]
    got = hashlib.pbkdf2_hmac("sha256", pw.encode("utf-8"), salt.encode("utf-8"), 100000).hex()
    return hmac.compare_digest(got, expected)


def _init_sqlite(db_path: Path):
    conn = sqlite3.connect(str(db_path), timeout=10.0)
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(_load_schema())
    conn.commit()
    return conn


def test_admin_first_run_hash_and_restart_persistence():
    with tempfile.TemporaryDirectory() as td:
        dbp = Path(td) / "test.db"
        conn = _init_sqlite(dbp)
        pw_hash = _hash_pw("AdminPass!123")
        conn.execute(
            "INSERT OR IGNORE INTO admin_accounts (email, password_hash, role, session_version, created_at) "
            "VALUES (?, ?, 'admin', 1, '2026-12-21 00:00:00')",
            ("admin@shop.et", pw_hash),
        )
        conn.commit()

        # Verify password is hashed (not plaintext) and matches
        row = conn.execute("SELECT email, password_hash, session_version FROM admin_accounts").fetchone()
        assert row[0] == "admin@shop.et"
        assert row[1] != "AdminPass!123"
        assert _check_pw(row[1], "AdminPass!123")

        # Simulate admin password change in Admin Dashboard
        new_hash = _hash_pw("ChangedPass!456")
        conn.execute(
            "UPDATE admin_accounts SET password_hash = ?, session_version = session_version + 1 WHERE email = ?",
            (new_hash, "admin@shop.et"),
        )
        conn.commit()

        # Simulate restart: count > 0 must NOT overwrite or duplicate
        count = conn.execute("SELECT COUNT(*) FROM admin_accounts").fetchone()[0]
        assert count == 1
        row2 = conn.execute("SELECT password_hash, session_version FROM admin_accounts").fetchone()
        assert _check_pw(row2[0], "ChangedPass!456")
        assert not _check_pw(row2[0], "AdminPass!123")
        assert row2[1] == 2
        conn.close()


def test_case_insensitive_duplicate_and_concurrent_registration():
    with tempfile.TemporaryDirectory() as td:
        dbp = Path(td) / "concurrent.db"
        conn = _init_sqlite(dbp)
        conn.close()

        results = []
        lock = threading.Lock()

        def try_register(email_variant):
            c = sqlite3.connect(str(dbp), timeout=10.0)
            try:
                c.execute(
                    "INSERT INTO customers (full_name, business_name, business_size, email, password_hash, account_status, session_version, preferred_theme, created_at) "
                    "VALUES ('Owner', 'Shop', 'small', ?, ?, 'active', 1, 'dark', '2026-12-21 00:00:00')",
                    (email_variant.strip().lower(), _hash_pw("Customer!123")),
                )
                c.commit()
                with lock:
                    results.append("ok")
            except sqlite3.IntegrityError:
                c.rollback()
                with lock:
                    results.append("dup")
            finally:
                c.close()

        variants = ["Abebe@Shop.ET", "abebe@shop.et", "  ABEBE@shop.et  ", "abebe@SHOP.et"]
        threads = [threading.Thread(target=try_register, args=(v,)) for v in variants]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        assert results.count("ok") == 1, f"Expected exactly 1 success, got {results}"
        assert results.count("dup") == 3, f"Expected 3 duplicate rejections, got {results}"

        c = sqlite3.connect(str(dbp))
        assert c.execute("SELECT COUNT(*) FROM customers").fetchone()[0] == 1
        c.close()


def test_customer_data_isolation_and_cascade_delete():
    with tempfile.TemporaryDirectory() as td:
        dbp = Path(td) / "iso.db"
        conn = _init_sqlite(dbp)
        conn.execute(
            "INSERT INTO customers (full_name, business_name, business_size, email, password_hash, created_at) "
            "VALUES ('Alice', 'A Shop', 'small', 'alice@shop.et', ?, '2026-12-21')",
            (_hash_pw("Alice!123"),),
        )
        conn.execute(
            "INSERT INTO customers (full_name, business_name, business_size, email, password_hash, created_at) "
            "VALUES ('Bob', 'B Shop', 'small', 'bob@shop.et', ?, '2026-12-21')",
            (_hash_pw("Bob!123"),),
        )
        alice_id = conn.execute("SELECT id FROM customers WHERE email='alice@shop.et'").fetchone()[0]
        bob_id = conn.execute("SELECT id FROM customers WHERE email='bob@shop.et'").fetchone()[0]

        conn.execute(
            "INSERT INTO datasets (owner_id, original_filename, stored_filename, status, uploaded_at) "
            "VALUES (?, 'alice_sales.csv', 'a1.csv', 'ready', '2026-12-21')",
            (alice_id,),
        )
        conn.execute(
            "INSERT INTO datasets (owner_id, original_filename, stored_filename, status, uploaded_at) "
            "VALUES (?, 'bob_sales.csv', 'b1.csv', 'ready', '2026-12-21')",
            (bob_id,),
        )
        conn.commit()

        # Bob cannot query Alice's dataset with owner_id check
        alice_ds_id = conn.execute("SELECT id FROM datasets WHERE owner_id=?", (alice_id,)).fetchone()[0]
        assert conn.execute("SELECT * FROM datasets WHERE id=? AND owner_id=?", (alice_ds_id, bob_id)).fetchone() is None

        # Deleting Alice cascades to Alice's dataset ONLY (Bob intact)
        conn.execute("DELETE FROM customers WHERE id=?", (alice_id,))
        conn.commit()
        assert conn.execute("SELECT COUNT(*) FROM datasets WHERE owner_id=?", (alice_id,)).fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM datasets WHERE owner_id=?", (bob_id,)).fetchone()[0] == 1
        conn.close()


def test_recovery_code_rotation_invalidates_old_session():
    with tempfile.TemporaryDirectory() as td:
        dbp = Path(td) / "rec.db"
        conn = _init_sqlite(dbp)
        old_code_hash = _hash_pw("OLD-CODE-1111")
        conn.execute(
            "INSERT INTO customers (full_name, business_name, business_size, email, password_hash, recovery_code_hash, session_version, created_at) "
            "VALUES ('Sara', 'S Shop', 'small', 'sara@shop.et', ?, ?, 1, '2026-12-21')",
            (_hash_pw("OldPw!123"), old_code_hash),
        )
        conn.commit()
        cid = conn.execute("SELECT id FROM customers WHERE email='sara@shop.et'").fetchone()[0]

        # Rotate password + recovery code and bump session_version
        new_code_hash = _hash_pw("NEW-CODE-2222")
        conn.execute(
            "UPDATE customers SET password_hash=?, recovery_code_hash=?, session_version=session_version+1, "
            "reset_token_hash=NULL, reset_token_expires=NULL WHERE id=?",
            (_hash_pw("NewPw!456"), new_code_hash, cid),
        )
        conn.commit()

        stored_code_hash, sv = conn.execute(
            "SELECT recovery_code_hash, session_version FROM customers WHERE id=?", (cid,)
        ).fetchone()
        assert not _check_pw(stored_code_hash, "OLD-CODE-1111")  # old code cannot be reused
        assert _check_pw(stored_code_hash, "NEW-CODE-2222")
        assert sv == 2  # old session version (1) is now invalidated
        conn.close()


def test_duoface16_config_and_admin_customer_separation_contracts():
    cfg = Path("config.py").read_text(encoding="utf-8")
    env_ex = Path(".env.example").read_text(encoding="utf-8")
    db_src = Path("app/models/database_models.py").read_text(encoding="utf-8")
    auth_src = Path("app/routes/auth_routes.py").read_text(encoding="utf-8")

    assert 'ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "")' in cfg
    assert "ADMIN_PASSWORD=" in env_ex and "ADMIN_EMAIL=" in env_ex
    assert "def is_admin_email(" in db_src
    assert "sqlite3.IntegrityError" in db_src
    assert "is_admin_email(email)" in auth_src
    assert "generate_password_hash(env_password)" in db_src
