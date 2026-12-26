"""MarketMind DuoFace 17 administrator setup, migration, and security tests."""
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


def _ensure_werkzeug_shim():
    if "werkzeug.security" in sys.modules:
        return
    try:
        import werkzeug.security  # noqa: F401
        return
    except ImportError:
        pass
    wk = types.ModuleType("werkzeug")
    ws = types.ModuleType("werkzeug.security")

    def generate_password_hash(pw: str) -> str:
        salt = secrets.token_hex(16)
        dk = hashlib.pbkdf2_hmac("sha256", pw.encode("utf-8"), salt.encode("utf-8"), 100000).hex()
        return f"pbkdf2:sha256:100000${salt}${dk}"

    def check_password_hash(stored: str, pw: str) -> bool:
        parts = stored.split("$")
        if len(parts) != 3:
            return False
        salt, expected = parts[1], parts[2]
        got = hashlib.pbkdf2_hmac("sha256", pw.encode("utf-8"), salt.encode("utf-8"), 100000).hex()
        return hmac.compare_digest(got, expected)

    ws.generate_password_hash = generate_password_hash
    ws.check_password_hash = check_password_hash
    sys.modules["werkzeug"] = wk
    sys.modules["werkzeug.security"] = ws


def _make_fake_app(db_path: Path, email=None, password=None, pw_hash=None):
    cfg = {
        "DATABASE_PATH": db_path,
        "ADMIN_EMAIL": email if email is not None else "admin-test@example.com",
        "ADMIN_USERNAME": email if email is not None else "admin-test@example.com",
        "ADMIN_PASSWORD": password if password is not None else "TestEnvPass!987",
        "ADMIN_PASSWORD_HASH": pw_hash or "",
    }
    return types.SimpleNamespace(config=cfg, logger=logging.getLogger("mm_test"))


def test_fresh_install_creates_configured_admin_hashed():
    _ensure_werkzeug_shim()
    from werkzeug.security import check_password_hash
    from app.models.database_models import SCHEMA, _seed_default_admin

    with tempfile.TemporaryDirectory() as td:
        dbp = Path(td) / "fresh.db"
        app = _make_fake_app(dbp)
        with closing(sqlite3.connect(str(dbp))) as conn:
            conn.executescript(SCHEMA)
            _seed_default_admin(conn, app)
            conn.commit()
            rows = conn.execute("SELECT email, password_hash, password_changed_at FROM admin_accounts").fetchall()
            assert len(rows) == 1
            email, stored_hash, changed_at = rows[0]
            assert email == "admin-test@example.com"
            assert stored_hash != "TestEnvPass!987"
            assert check_password_hash(stored_hash, "TestEnvPass!987")
            assert not check_password_hash(stored_hash, "wrong_password")
            assert changed_at is not None
        assert not (Path(td) / "ADMIN_INITIAL_ACCESS.txt").exists()


def test_restart_preserves_changed_admin_password():
    _ensure_werkzeug_shim()
    from werkzeug.security import check_password_hash, generate_password_hash
    from app.models.database_models import SCHEMA, _seed_default_admin

    with tempfile.TemporaryDirectory() as td:
        dbp = Path(td) / "restart.db"
        app = _make_fake_app(dbp)
        with closing(sqlite3.connect(str(dbp))) as conn:
            conn.executescript(SCHEMA)
            _seed_default_admin(conn, app)
            conn.execute(
                "UPDATE admin_accounts SET password_hash = ?, session_version = session_version + 1 WHERE email = ?",
                (generate_password_hash("NewStrong!999"), "admin-test@example.com"),
            )
            conn.commit()
            # Simulate second startup
            _seed_default_admin(conn, app)
            conn.commit()
            rows = conn.execute("SELECT email, password_hash, session_version FROM admin_accounts").fetchall()
            assert len(rows) == 1
            assert check_password_hash(rows[0][1], "NewStrong!999")
            assert not check_password_hash(rows[0][1], "TestEnvPass!987")
            assert rows[0][2] == 2


def test_existing_admin_never_overwritten_on_restart():
    _ensure_werkzeug_shim()
    from werkzeug.security import check_password_hash, generate_password_hash
    from app.models.database_models import SCHEMA, _seed_default_admin

    with tempfile.TemporaryDirectory() as td:
        dbp = Path(td) / "used.db"
        app = _make_fake_app(dbp)
        with closing(sqlite3.connect(str(dbp))) as conn:
            conn.executescript(SCHEMA)
            conn.execute(
                "INSERT INTO admin_accounts (email, password_hash, role, session_version, password_changed_at, last_login_at, created_at) "
                "VALUES ('admin@marketmind.local', ?, 'admin', 1, '2026-06-01 10:00:00', '2026-06-01 10:00:00', '2026-01-01 00:00:00')",
                (generate_password_hash("UserUsedPw!1"),),
            )
            conn.commit()
            _seed_default_admin(conn, app)
            conn.commit()
            adm = conn.execute("SELECT email, password_hash FROM admin_accounts").fetchone()
            assert adm[0] == "admin@marketmind.local"
            assert check_password_hash(adm[1], "UserUsedPw!1")


def test_no_hardcoded_credentials_in_config_templates_or_js():
    cfg = Path("config.py").read_text(encoding="utf-8")
    assert 'ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "")' in cfg
    assert 'os.environ.get("ADMIN_EMAIL")' in cfg and "ADMIN_EMAIL =" in cfg
    for p in list(Path("templates").rglob("*.html")) + list(Path("static/js").rglob("*.js")):
        txt = p.read_text(encoding="utf-8", errors="ignore")
        assert "TestEnvPass!987" not in txt
