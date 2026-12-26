"""SQLite database access with versioned migrations (Schema v5), foreign keys, and strict ownership isolation.

Tables (Schema Version 5):
- admin_accounts           : persistent shared administrator credentials (hashed password, session_version, login audit).
- customers                : customer accounts (hashed passwords & recovery codes, theme/lang prefs, status, last_login_at).
- datasets                 : uploaded sales datasets linked to owner_id (with cached data quality score/report).
- inventory_uploads        : product-level inventory CSV/Excel attachments linked to customer_id and dataset_id.
- report_history           : generated Excel/PDF/CSV report records scoped to owner_id.
- app_settings             : persistent key-value preferences.
- admin_activity_logs      : audited administrator events (never stores credentials or recovery codes).
- notifications            : persistent per-user notifications center (sales changes, anomalies, reports, security).
- report_schedules         : persistent daily/weekly/monthly automated report schedules (idempotent restart-safe).
- ai_messages              : persistent per-user, per-dataset AI assistant conversation history.
- database_schema_versions : tracks applied schema migrations safely.

All queries use "?" placeholders to prevent SQL injection.
"""
import hashlib
import json
from pathlib import Path
import secrets
import shutil
import sqlite3
from contextlib import closing
from datetime import datetime, timezone

from flask import current_app, g

SCHEMA_VERSION = 6
REQUIRED_BACKUP_TABLES = {"customers", "datasets", "app_settings"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS database_schema_versions (
    version     INTEGER PRIMARY KEY,
    description TEXT    NOT NULL,
    applied_at  TEXT    NOT NULL
);

CREATE TABLE IF NOT EXISTS admin_accounts (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    email               TEXT    NOT NULL UNIQUE COLLATE NOCASE,
    password_hash       TEXT    NOT NULL,
    role                TEXT    NOT NULL DEFAULT 'admin',
    session_version     INTEGER NOT NULL DEFAULT 1,
    password_changed_at TEXT,
    last_login_at       TEXT,
    created_at          TEXT    NOT NULL
);

CREATE TABLE IF NOT EXISTS customers (
    id                    INTEGER PRIMARY KEY AUTOINCREMENT,
    full_name             TEXT    NOT NULL,
    business_name         TEXT    NOT NULL,
    business_size         TEXT    NOT NULL DEFAULT 'small',
    email                 TEXT    NOT NULL UNIQUE COLLATE NOCASE,
    phone                 TEXT,
    password_hash         TEXT    NOT NULL,
    recovery_code_hash    TEXT,
    preferred_lang        TEXT    NOT NULL DEFAULT 'en',
    preferred_theme       TEXT    NOT NULL DEFAULT 'dark',
    preferred_date_format TEXT    NOT NULL DEFAULT 'auto',
    account_status        TEXT    NOT NULL DEFAULT 'active',
    session_version       INTEGER NOT NULL DEFAULT 1,
    reset_token_hash      TEXT,
    reset_token_expires   TEXT,
    last_login_at         TEXT,
    created_at            TEXT    NOT NULL
);

CREATE TABLE IF NOT EXISTS datasets (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_id            INTEGER REFERENCES customers(id) ON DELETE CASCADE,
    original_filename   TEXT    NOT NULL,
    stored_filename     TEXT    NOT NULL,
    processed_filename  TEXT,
    status              TEXT    NOT NULL DEFAULT 'uploaded',
    is_active           INTEGER NOT NULL DEFAULT 0,
    is_sample           INTEGER NOT NULL DEFAULT 0,
    row_count           INTEGER,
    column_count        INTEGER,
    column_mapping      TEXT,
    cleaning_report     TEXT,
    quality_score       REAL,
    quality_report_json TEXT,
    uploaded_at         TEXT    NOT NULL
);

CREATE TABLE IF NOT EXISTS inventory_uploads (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    customer_id       INTEGER NOT NULL REFERENCES customers(id) ON DELETE CASCADE,
    dataset_id        INTEGER NOT NULL REFERENCES datasets(id) ON DELETE CASCADE,
    original_filename TEXT    NOT NULL,
    stored_filename   TEXT    NOT NULL,
    row_count         INTEGER NOT NULL DEFAULT 0,
    validation_status TEXT    NOT NULL DEFAULT 'valid',
    metadata_json     TEXT,
    uploaded_at       TEXT    NOT NULL
);

CREATE TABLE IF NOT EXISTS report_history (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_id    INTEGER NOT NULL REFERENCES customers(id) ON DELETE CASCADE,
    dataset_id  INTEGER REFERENCES datasets(id) ON DELETE SET NULL,
    report_type TEXT    NOT NULL,
    format      TEXT    NOT NULL,
    filename    TEXT    NOT NULL,
    created_at  TEXT    NOT NULL
);

CREATE TABLE IF NOT EXISTS app_settings (
    key        TEXT PRIMARY KEY,
    value      TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS admin_activity_logs (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    action      TEXT    NOT NULL,
    actor       TEXT    NOT NULL DEFAULT 'admin',
    target_type TEXT,
    target_id   TEXT,
    details     TEXT,
    created_at  TEXT    NOT NULL
);

CREATE TABLE IF NOT EXISTS notifications (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_id   INTEGER NOT NULL REFERENCES customers(id) ON DELETE CASCADE,
    category   TEXT    NOT NULL DEFAULT 'system',
    title      TEXT    NOT NULL,
    message    TEXT    NOT NULL,
    severity   TEXT    NOT NULL DEFAULT 'info',
    link       TEXT,
    is_read    INTEGER NOT NULL DEFAULT 0,
    created_at TEXT    NOT NULL
);

CREATE TABLE IF NOT EXISTS report_schedules (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_id    INTEGER NOT NULL REFERENCES customers(id) ON DELETE CASCADE,
    dataset_id  INTEGER REFERENCES datasets(id) ON DELETE SET NULL,
    report_type TEXT    NOT NULL DEFAULT 'summary',
    format      TEXT    NOT NULL DEFAULT 'pdf',
    frequency   TEXT    NOT NULL DEFAULT 'weekly',
    run_time    TEXT    NOT NULL DEFAULT '08:00',
    next_run_at TEXT,
    last_run_at TEXT,
    status      TEXT    NOT NULL DEFAULT 'active',
    created_at  TEXT    NOT NULL
);

CREATE TABLE IF NOT EXISTS ai_messages (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_id      INTEGER NOT NULL REFERENCES customers(id) ON DELETE CASCADE,
    dataset_id    INTEGER REFERENCES datasets(id) ON DELETE SET NULL,
    role          TEXT    NOT NULL,
    content       TEXT    NOT NULL,
    evidence_json TEXT,
    created_at    TEXT    NOT NULL
);
"""


def _now_utc():
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def _resolve_bootstrap_admin_hash(app):
    """Resolve the salted bootstrap hash for the single shared administrator account.

    Priority:
    1. ADMIN_PASSWORD_HASH env override (pre-hashed)
    2. ADMIN_PASSWORD env override (hashed securely via Werkzeug)
    3. DEFAULT_ADMIN_PASSWORD_HASH from Config (salted PBKDF2-SHA256 hash; never plaintext)
    """
    env_hash = (app.config.get("ADMIN_PASSWORD_HASH") or "").strip()
    if env_hash:
        return env_hash

    env_password = app.config.get("ADMIN_PASSWORD") or ""
    if env_password:
        try:
            from werkzeug.security import generate_password_hash
        except ImportError:
            app.logger.warning("Werkzeug not available; cannot hash ADMIN_PASSWORD override.")
            return None
        return generate_password_hash(env_password)

    default_hash = (app.config.get("DEFAULT_ADMIN_PASSWORD_HASH") or "").strip()
    if default_hash:
        return default_hash

    return None


def _seed_default_admin(connection, app):
    """Initialize the single shared administrator account automatically on first startup.

    - Fresh install: creates ONE shared admin account (default: yehya1hamza1@gmail.com)
      using a salted password hash. Never generates a random password or text file.
    - DuoFace19 safe migration: if an untouched auto-generated legacy account
      ('admin@marketmind.local', password_changed_at IS NULL, last_login_at IS NULL)
      is the only admin row, migrates it once to the configured shared admin identity
      and removes any stale instance/ADMIN_INITIAL_ACCESS.txt file.
    - Normal restart: never overwrites or resets an existing or changed administrator account.
    """
    admin_email = (
        app.config.get("ADMIN_EMAIL")
        or app.config.get("ADMIN_USERNAME")
        or app.config.get("DEFAULT_ADMIN_EMAIL")
        or "yehya1hamza1@gmail.com"
    ).strip().lower()
    now_ts = _now_utc()

    rows = connection.execute(
        "SELECT id, email, password_changed_at, last_login_at, session_version FROM admin_accounts"
    ).fetchall()

    if len(rows) > 0:
        # Check for untouched legacy DuoFace19 auto-generated admin account
        if len(rows) == 1:
            row_id, row_email, pw_changed_at, last_login_at, sess_ver = rows[0]
            if (
                (row_email or "").strip().lower() == "admin@marketmind.local"
                and pw_changed_at is None
                and last_login_at is None
            ):
                password_hash = _resolve_bootstrap_admin_hash(app)
                if not password_hash:
                    return
                connection.execute(
                    "UPDATE admin_accounts SET email = ?, password_hash = ?, "
                    "password_changed_at = ?, session_version = COALESCE(session_version, 1) + 1 "
                    "WHERE id = ?",
                    (admin_email, password_hash, now_ts, row_id),
                )
                stale_note = Path(app.config["DATABASE_PATH"]).parent / "ADMIN_INITIAL_ACCESS.txt"
                try:
                    if stale_note.exists():
                        stale_note.unlink()
                except Exception:
                    pass
                app.logger.info("Migrated untouched legacy admin account to configured shared administrator.")
        return

    password_hash = _resolve_bootstrap_admin_hash(app)
    if not password_hash:
        app.logger.warning("No bootstrap administrator password hash configured; skipping admin initialization.")
        return

    connection.execute(
        "INSERT OR IGNORE INTO admin_accounts "
        "(email, password_hash, role, session_version, password_changed_at, created_at) "
        "VALUES (?, ?, 'admin', 1, ?, ?)",
        (admin_email, password_hash, now_ts, now_ts),
    )

def init_db(app):
    """Create tables if missing, enforce foreign keys, seed first-run admin safely, and run non-destructive migrations."""
    db_path = Path(app.config["DATABASE_PATH"])
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(str(db_path))) as connection:
        connection.execute("PRAGMA foreign_keys = ON")
        connection.executescript(SCHEMA)

        # Safe non-destructive ALTER TABLE migrations for pre-existing databases
        d_cols = {row[1] for row in connection.execute("PRAGMA table_info(datasets)").fetchall()}
        if "owner_id" not in d_cols:
            connection.execute("ALTER TABLE datasets ADD COLUMN owner_id INTEGER REFERENCES customers(id)")
        if "quality_score" not in d_cols:
            connection.execute("ALTER TABLE datasets ADD COLUMN quality_score REAL")
        if "quality_report_json" not in d_cols:
            connection.execute("ALTER TABLE datasets ADD COLUMN quality_report_json TEXT")

        c_cols = {row[1] for row in connection.execute("PRAGMA table_info(customers)").fetchall()}
        if "recovery_code_hash" not in c_cols:
            connection.execute("ALTER TABLE customers ADD COLUMN recovery_code_hash TEXT")
        if "session_version" not in c_cols:
            connection.execute("ALTER TABLE customers ADD COLUMN session_version INTEGER NOT NULL DEFAULT 1")
        if "account_status" not in c_cols:
            connection.execute("ALTER TABLE customers ADD COLUMN account_status TEXT NOT NULL DEFAULT 'active'")
        if "last_login_at" not in c_cols:
            connection.execute("ALTER TABLE customers ADD COLUMN last_login_at TEXT")
        if "preferred_theme" not in c_cols:
            connection.execute("ALTER TABLE customers ADD COLUMN preferred_theme TEXT NOT NULL DEFAULT 'dark'")
        if "preferred_currency" not in c_cols:
            connection.execute("ALTER TABLE customers ADD COLUMN preferred_currency TEXT NOT NULL DEFAULT 'ETB'")
        if "preferred_calendar" not in c_cols:
            connection.execute("ALTER TABLE customers ADD COLUMN preferred_calendar TEXT NOT NULL DEFAULT 'GC'")
        if "business_location" not in c_cols:
            connection.execute("ALTER TABLE customers ADD COLUMN business_location TEXT NOT NULL DEFAULT 'Addis Ababa, Ethiopia'")
        # Enforce dark-mode-only compatibility for pre-existing accounts
        connection.execute("UPDATE customers SET preferred_theme = 'dark' WHERE preferred_theme != 'dark'")
        if "compare_dataset_a_id" not in c_cols:
            connection.execute("ALTER TABLE customers ADD COLUMN compare_dataset_a_id INTEGER")
        if "compare_dataset_b_id" not in c_cols:
            connection.execute("ALTER TABLE customers ADD COLUMN compare_dataset_b_id INTEGER")

        # Create indexes AFTER safe column migrations
        connection.executescript(
            """
            CREATE INDEX IF NOT EXISTS idx_datasets_owner ON datasets(owner_id);
            CREATE INDEX IF NOT EXISTS idx_datasets_owner_active ON datasets(owner_id, is_active, status);
            CREATE INDEX IF NOT EXISTS idx_datasets_sample ON datasets(is_sample);
            CREATE INDEX IF NOT EXISTS idx_inventory_owner_dataset ON inventory_uploads(customer_id, dataset_id);
            CREATE INDEX IF NOT EXISTS idx_reports_owner ON report_history(owner_id);
            CREATE INDEX IF NOT EXISTS idx_admin_logs_created ON admin_activity_logs(created_at);
            CREATE INDEX IF NOT EXISTS idx_customers_status ON customers(account_status);
            CREATE INDEX IF NOT EXISTS idx_customers_created ON customers(created_at);
            CREATE INDEX IF NOT EXISTS idx_notifications_owner ON notifications(owner_id, is_read, created_at);
            CREATE INDEX IF NOT EXISTS idx_schedules_owner ON report_schedules(owner_id, status, next_run_at);
            CREATE INDEX IF NOT EXISTS idx_ai_messages_owner_ds ON ai_messages(owner_id, dataset_id, created_at);
            """
        )

        _seed_default_admin(connection, app)

        existing_versions = {
            row[0] for row in connection.execute("SELECT version FROM database_schema_versions").fetchall()
        }
        migrations = [
            (1, "Initial datasets and app_settings tables"),
            (2, "Customer accounts, ownership isolation, report_history, recovery codes, session_version"),
            (3, "inventory_uploads, admin_activity_logs, account_status, database_schema_versions, indexes"),
            (4, "admin_accounts persistent auth table, customers.last_login_at, active dataset persistence index"),
            (5, "DuoFace 5: preferred_theme, dataset quality metadata, notifications, report_schedules, ai_messages"),
        ]
        for ver, desc in migrations:
            if ver not in existing_versions:
                connection.execute(
                    "INSERT INTO database_schema_versions (version, description, applied_at) VALUES (?, ?, ?)",
                    (ver, desc, _now_utc()),
                )
        connection.commit()


def get_schema_version():
    try:
        row = get_db().execute("SELECT MAX(version) AS v FROM database_schema_versions").fetchone()
        return int(row["v"]) if row and row["v"] is not None else 0
    except Exception:
        return 0


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(current_app.config["DATABASE_PATH"])
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


def close_db(_error=None):
    connection = g.pop("db", None)
    if connection is not None:
        connection.close()


def _to_dict(row):
    if row is None:
        return None
    record = dict(row)
    for key in ("column_mapping", "cleaning_report", "metadata_json", "quality_report_json", "evidence_json"):
        if key in record:
            record[key] = json.loads(record[key]) if record[key] else None
    return record


# ---------- Administrator Accounts ----------

def get_admin_account(email=None):
    db = get_db()
    if email:
        row = db.execute(
            "SELECT * FROM admin_accounts WHERE email = ? COLLATE NOCASE LIMIT 1",
            (email.strip().lower(),),
        ).fetchone()
    else:
        row = db.execute("SELECT * FROM admin_accounts ORDER BY id ASC LIMIT 1").fetchone()
    return dict(row) if row else None


def record_admin_login(admin_id):
    db = get_db()
    db.execute("UPDATE admin_accounts SET last_login_at = ? WHERE id = ?", (_now_utc(), admin_id))
    db.commit()


def update_admin_password(admin_id, new_password_hash):
    db = get_db()
    cursor = db.execute(
        "UPDATE admin_accounts SET password_hash = ?, password_changed_at = ?, "
        "session_version = COALESCE(session_version, 1) + 1 WHERE id = ?",
        (new_password_hash, _now_utc(), admin_id),
    )
    db.commit()
    return cursor.rowcount > 0


# ---------- Customer Accounts ----------

def is_admin_email(email):
    """Return True if the email (case-insensitive) belongs to an administrator account."""
    if not email:
        return False
    row = get_db().execute(
        "SELECT 1 FROM admin_accounts WHERE email = ? COLLATE NOCASE",
        (email.strip().lower(),),
    ).fetchone()
    return row is not None


def create_customer(full_name, business_name, business_size, email, password_hash, phone=None, recovery_code_hash=None):
    db = get_db()
    norm_email = email.strip().lower()
    if is_admin_email(norm_email):
        raise ValueError("This email address is reserved for administrator access.")
    try:
        cursor = db.execute(
            "INSERT INTO customers (full_name, business_name, business_size, email, phone, password_hash, "
            "recovery_code_hash, account_status, session_version, preferred_theme, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, 'active', 1, 'dark', ?)",
            (
                full_name.strip(),
                business_name.strip(),
                business_size.strip(),
                norm_email,
                (phone or "").strip() or None,
                password_hash,
                recovery_code_hash,
                _now_utc(),
            ),
        )
        db.commit()
        return cursor.lastrowid
    except sqlite3.IntegrityError as exc:
        db.rollback()
        raise ValueError("An account with this email address already exists.") from exc


def get_customer_by_email(email):
    row = get_db().execute(
        "SELECT * FROM customers WHERE email = ? COLLATE NOCASE",
        (email.strip().lower(),),
    ).fetchone()
    return dict(row) if row else None


def get_customer_by_id(customer_id):
    if customer_id is None:
        return None
    row = get_db().execute("SELECT * FROM customers WHERE id = ?", (customer_id,)).fetchone()
    return dict(row) if row else None


def record_customer_login(customer_id):
    db = get_db()
    db.execute("UPDATE customers SET last_login_at = ? WHERE id = ?", (_now_utc(), customer_id))
    db.commit()


def set_customer_status(customer_id, status):
    if status not in ("active", "disabled"):
        return False
    db = get_db()
    if status == "disabled":
        cursor = db.execute(
            "UPDATE customers SET account_status = ?, session_version = COALESCE(session_version, 1) + 1 WHERE id = ?",
            (status, customer_id),
        )
    else:
        cursor = db.execute(
            "UPDATE customers SET account_status = ? WHERE id = ?",
            (status, customer_id),
        )
    db.commit()
    return cursor.rowcount > 0


def list_customers():
    rows = get_db().execute(
        """
        SELECT c.id, c.full_name, c.business_name, c.business_size, c.email, c.phone,
               c.account_status, c.last_login_at, c.created_at,
               COUNT(d.id) AS dataset_count,
               COALESCE(SUM(d.row_count), 0) AS total_rows
        FROM customers c
        LEFT JOIN datasets d ON d.owner_id = c.id AND d.is_sample = 0
        GROUP BY c.id
        ORDER BY c.id DESC
        """
    ).fetchall()
    return [dict(r) for r in rows]


def list_customers_filtered(search="", sort="newest", page=1, per_page=15):
    search = (search or "").strip()
    page = max(1, int(page or 1))
    per_page = max(1, min(100, int(per_page or 15)))
    offset = (page - 1) * per_page
    order_map = {
        "newest": "c.id DESC",
        "oldest": "c.id ASC",
        "name": "c.full_name COLLATE NOCASE ASC",
        "business": "c.business_name COLLATE NOCASE ASC",
        "datasets": "dataset_count DESC, c.id DESC",
        "status": "c.account_status ASC, c.id DESC",
        "login": "c.last_login_at DESC, c.id DESC",
    }
    order_sql = order_map.get(sort, "c.id DESC")
    where_sql, params = "", []
    if search:
        like = f"%{search}%"
        where_sql = "WHERE (c.full_name LIKE ? OR c.business_name LIKE ? OR c.email LIKE ? OR c.account_status LIKE ?)"
        params.extend([like, like, like, like])

    db = get_db()
    total = db.execute(f"SELECT COUNT(*) FROM customers c {where_sql}", tuple(params)).fetchone()[0]
    rows = db.execute(
        f"""
        SELECT c.id, c.full_name, c.business_name, c.business_size, c.email, c.phone,
               c.account_status, c.last_login_at, c.created_at,
               COUNT(d.id) AS dataset_count,
               COALESCE(SUM(d.row_count), 0) AS total_rows
        FROM customers c
        LEFT JOIN datasets d ON d.owner_id = c.id AND d.is_sample = 0
        {where_sql}
        GROUP BY c.id
        ORDER BY {order_sql}
        LIMIT ? OFFSET ?
        """,
        tuple(params) + (per_page, offset),
    ).fetchall()
    total_pages = max(1, (total + per_page - 1) // per_page)
    return {
        "items": [dict(r) for r in rows],
        "total": total,
        "page": min(page, total_pages),
        "per_page": per_page,
        "total_pages": total_pages,
    }


def list_recent_logins(limit=10):
    rows = get_db().execute(
        "SELECT id, full_name, business_name, email, account_status, last_login_at "
        "FROM customers WHERE last_login_at IS NOT NULL ORDER BY last_login_at DESC LIMIT ?",
        (int(limit),),
    ).fetchall()
    return [dict(r) for r in rows]


def get_admin_summary_stats():
    db = get_db()
    cust = db.execute(
        """
        SELECT COUNT(*) AS total,
               SUM(CASE WHEN account_status = 'active' THEN 1 ELSE 0 END) AS active,
               SUM(CASE WHEN account_status = 'disabled' THEN 1 ELSE 0 END) AS disabled
        FROM customers
        """
    ).fetchone()
    ds = db.execute(
        """
        SELECT COUNT(*) AS total,
               SUM(CASE WHEN is_sample = 0 THEN 1 ELSE 0 END) AS customer_ds,
               SUM(CASE WHEN is_sample = 1 THEN 1 ELSE 0 END) AS sample_ds,
               COALESCE(SUM(CASE WHEN is_sample = 0 THEN row_count ELSE 0 END), 0) AS customer_rows,
               COALESCE(SUM(row_count), 0) AS total_rows
        FROM datasets
        """
    ).fetchone()
    return {
        "total_customers": cust["total"] or 0,
        "active_customers": cust["active"] or 0,
        "disabled_customers": cust["disabled"] or 0,
        "total_datasets": ds["total"] or 0,
        "customer_datasets": ds["customer_ds"] or 0,
        "sample_datasets": ds["sample_ds"] or 0,
        "customer_records": ds["customer_rows"] or 0,
        "total_records": ds["total_rows"] or 0,
    }


def update_customer_profile(customer_id, full_name, business_name, business_size, phone=None):
    db = get_db()
    db.execute(
        "UPDATE customers SET full_name = ?, business_name = ?, business_size = ?, phone = ? WHERE id = ?",
        (full_name.strip(), business_name.strip(), business_size.strip(), (phone or "").strip() or None, customer_id),
    )
    db.commit()


def update_customer_preferences(
    customer_id,
    preferred_lang=None,
    preferred_date_format=None,
    preferred_theme=None,
    preferred_currency=None,
    preferred_calendar=None,
    business_location=None,
):
    db = get_db()
    if preferred_lang is not None:
        db.execute("UPDATE customers SET preferred_lang = ? WHERE id = ?", (preferred_lang, customer_id))
    if preferred_date_format is not None:
        db.execute("UPDATE customers SET preferred_date_format = ? WHERE id = ?", (preferred_date_format, customer_id))
    # Dark mode only: always keep preferred_theme locked to 'dark'
    if preferred_theme is not None:
        db.execute("UPDATE customers SET preferred_theme = 'dark' WHERE id = ?", (customer_id,))
    if preferred_currency is not None and str(preferred_currency).upper() in ("ETB", "USD", "EUR", "GBP", "KES", "SAR", "AED"):
        db.execute("UPDATE customers SET preferred_currency = ? WHERE id = ?", (str(preferred_currency).upper(), customer_id))
    if preferred_calendar is not None and str(preferred_calendar).upper() in ("GC", "EC"):
        db.execute("UPDATE customers SET preferred_calendar = ? WHERE id = ?", (str(preferred_calendar).upper(), customer_id))
    if business_location is not None:
        db.execute("UPDATE customers SET business_location = ? WHERE id = ?", (str(business_location).strip()[:120], customer_id))
    db.commit()


def save_customer_comparison(customer_id, dataset_a_id, dataset_b_id):
    """Persist both Dataset Comparison selections independently for the authenticated customer."""
    db = get_db()
    db.execute(
        "UPDATE customers SET compare_dataset_a_id = ?, compare_dataset_b_id = ? WHERE id = ?",
        (dataset_a_id, dataset_b_id, customer_id),
    )
    db.commit()


def clear_customer_comparison(customer_id):
    """Reset persisted Dataset Comparison selections for the authenticated customer."""
    db = get_db()
    db.execute(
        "UPDATE customers SET compare_dataset_a_id = NULL, compare_dataset_b_id = NULL WHERE id = ?",
        (customer_id,),
    )
    db.commit()


def update_customer_password(customer_id, password_hash):
    db = get_db()
    db.execute(
        "UPDATE customers SET password_hash = ?, session_version = COALESCE(session_version, 1) + 1, "
        "reset_token_hash = NULL, reset_token_expires = NULL WHERE id = ?",
        (password_hash, customer_id),
    )
    db.commit()


def update_customer_recovery_and_password(customer_id, new_password_hash, new_recovery_code_hash):
    db = get_db()
    db.execute(
        "UPDATE customers SET password_hash = ?, recovery_code_hash = ?, "
        "session_version = COALESCE(session_version, 1) + 1, "
        "reset_token_hash = NULL, reset_token_expires = NULL WHERE id = ?",
        (new_password_hash, new_recovery_code_hash, customer_id),
    )
    db.commit()


def rotate_recovery_code(customer_id, new_recovery_code_hash, bump_session=True):
    db = get_db()
    if bump_session:
        cursor = db.execute(
            "UPDATE customers SET recovery_code_hash = ?, session_version = COALESCE(session_version, 1) + 1 WHERE id = ?",
            (new_recovery_code_hash, customer_id),
        )
    else:
        cursor = db.execute(
            "UPDATE customers SET recovery_code_hash = ? WHERE id = ?",
            (new_recovery_code_hash, customer_id),
        )
    db.commit()
    return cursor.rowcount > 0


def _hash_token(raw_token):
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def set_password_reset_token(customer_id, raw_token, expires_iso):
    db = get_db()
    db.execute(
        "UPDATE customers SET reset_token_hash = ?, reset_token_expires = ? WHERE id = ?",
        (_hash_token(raw_token), expires_iso, customer_id),
    )
    db.commit()


def get_customer_by_reset_token(raw_token):
    token_hash = _hash_token(raw_token)
    row = get_db().execute("SELECT * FROM customers WHERE reset_token_hash = ?", (token_hash,)).fetchone()
    if not row:
        return None
    cust = dict(row)
    expires = cust.get("reset_token_expires")
    if not expires or expires < datetime.now(timezone.utc).isoformat():
        return None
    return cust


def delete_customer_and_data(customer_id):
    db = get_db()
    datasets = list_datasets(owner_id=customer_id)
    inv_rows = list_inventory_uploads(customer_id=customer_id)
    for ds in datasets:
        db.execute("DELETE FROM app_settings WHERE key = ?", (f"inventory_file_{customer_id}_{ds['id']}",))
        db.execute("DELETE FROM app_settings WHERE key = ?", (f"inventory_file_{ds['id']}",))
    db.execute("DELETE FROM ai_messages WHERE owner_id = ?", (customer_id,))
    db.execute("DELETE FROM report_schedules WHERE owner_id = ?", (customer_id,))
    db.execute("DELETE FROM notifications WHERE owner_id = ?", (customer_id,))
    db.execute("DELETE FROM inventory_uploads WHERE customer_id = ?", (customer_id,))
    db.execute("DELETE FROM report_history WHERE owner_id = ?", (customer_id,))
    db.execute("DELETE FROM datasets WHERE owner_id = ?", (customer_id,))
    db.execute("DELETE FROM customers WHERE id = ?", (customer_id,))
    db.commit()
    for inv in inv_rows:
        datasets.append({"stored_filename": inv["stored_filename"], "processed_filename": None})
    return datasets


# ---------- Datasets (Ownership-Scoped & Persistent) ----------

def create_dataset(original_filename, stored_filename, row_count, column_count, is_sample=False, owner_id=None):
    db = get_db()
    cursor = db.execute(
        "INSERT INTO datasets (owner_id, original_filename, stored_filename, row_count, column_count, is_sample, uploaded_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (owner_id, original_filename, stored_filename, row_count, column_count, int(is_sample), _now_utc()),
    )
    db.commit()
    return cursor.lastrowid


def update_dataset_quality(dataset_id, owner_id, score, report_dict):
    db = get_db()
    db.execute(
        "UPDATE datasets SET quality_score = ?, quality_report_json = ? WHERE id = ? AND owner_id = ?",
        (float(score), json.dumps(report_dict), dataset_id, owner_id),
    )
    db.commit()


def get_dataset(dataset_id, owner_id=None, require_owner=False):
    if require_owner or owner_id is not None:
        row = get_db().execute("SELECT * FROM datasets WHERE id = ? AND owner_id = ?", (dataset_id, owner_id)).fetchone()
    else:
        row = get_db().execute("SELECT * FROM datasets WHERE id = ?", (dataset_id,)).fetchone()
    return _to_dict(row)


def list_datasets(owner_id=None, only_samples=False):
    db = get_db()
    if only_samples:
        rows = db.execute("SELECT * FROM datasets WHERE is_sample = 1 ORDER BY id DESC").fetchall()
    elif owner_id is not None:
        rows = db.execute(
            "SELECT * FROM datasets WHERE owner_id = ? AND is_sample = 0 ORDER BY id DESC",
            (owner_id,),
        ).fetchall()
    else:
        rows = db.execute("SELECT * FROM datasets ORDER BY id DESC").fetchall()
    return [_to_dict(row) for row in rows]


def get_active_dataset(owner_id=None, allow_sample=False):
    """Return the customer's active ready dataset, auto-recovering the latest ready dataset if needed."""
    db = get_db()
    if owner_id is not None:
        row = db.execute(
            "SELECT * FROM datasets WHERE owner_id = ? AND is_active = 1 AND status = 'ready' AND is_sample = 0 "
            "ORDER BY id DESC LIMIT 1",
            (owner_id,),
        ).fetchone()
        if row is not None:
            return _to_dict(row)
        fallback = db.execute(
            "SELECT * FROM datasets WHERE owner_id = ? AND status = 'ready' AND is_sample = 0 "
            "ORDER BY id DESC LIMIT 1",
            (owner_id,),
        ).fetchone()
        if fallback is not None:
            db.execute("UPDATE datasets SET is_active = 0 WHERE owner_id = ?", (owner_id,))
            db.execute("UPDATE datasets SET is_active = 1 WHERE id = ? AND owner_id = ?", (fallback["id"], owner_id))
            db.commit()
            return _to_dict(
                db.execute("SELECT * FROM datasets WHERE id = ? AND owner_id = ?", (fallback["id"], owner_id)).fetchone()
            )
        return None
    if allow_sample:
        row = db.execute(
            "SELECT * FROM datasets WHERE is_active = 1 AND status = 'ready' ORDER BY id DESC LIMIT 1"
        ).fetchone()
        return _to_dict(row)
    return None


def mark_processed(dataset_id, processed_filename, mapping, report, owner_id=None):
    db = get_db()
    if owner_id is not None:
        db.execute("UPDATE datasets SET is_active = 0 WHERE owner_id = ?", (owner_id,))
        db.execute(
            "UPDATE datasets SET processed_filename = ?, column_mapping = ?, cleaning_report = ?, "
            "status = 'ready', is_active = 1 WHERE id = ? AND owner_id = ?",
            (processed_filename, json.dumps(mapping), json.dumps(report), dataset_id, owner_id),
        )
    else:
        db.execute("UPDATE datasets SET is_active = 0 WHERE is_sample = 1")
        db.execute(
            "UPDATE datasets SET processed_filename = ?, column_mapping = ?, cleaning_report = ?, "
            "status = 'ready', is_active = 1 WHERE id = ?",
            (processed_filename, json.dumps(mapping), json.dumps(report), dataset_id),
        )
    db.commit()


def set_active(dataset_id, owner_id=None):
    dataset = get_dataset(dataset_id, owner_id=owner_id, require_owner=(owner_id is not None))
    if dataset is None or dataset["status"] != "ready":
        return False
    db = get_db()
    if owner_id is not None:
        db.execute("UPDATE datasets SET is_active = 0 WHERE owner_id = ?", (owner_id,))
        db.execute("UPDATE datasets SET is_active = 1 WHERE id = ? AND owner_id = ?", (dataset_id, owner_id))
    else:
        db.execute("UPDATE datasets SET is_active = 0 WHERE is_sample = 1")
        db.execute("UPDATE datasets SET is_active = 1 WHERE id = ?", (dataset_id,))
    db.commit()
    return True


def rename_dataset(dataset_id, new_name, owner_id=None):
    clean = (new_name or "").strip()[:140]
    if not clean:
        return False
    db = get_db()
    if owner_id is not None:
        cursor = db.execute("UPDATE datasets SET original_filename = ? WHERE id = ? AND owner_id = ?", (clean, dataset_id, owner_id))
    else:
        cursor = db.execute("UPDATE datasets SET original_filename = ? WHERE id = ?", (clean, dataset_id))
    db.commit()
    return cursor.rowcount > 0


def delete_dataset(dataset_id, owner_id=None):
    dataset = get_dataset(dataset_id, owner_id=owner_id, require_owner=(owner_id is not None))
    if dataset is None:
        return None
    was_active = bool(dataset.get("is_active"))
    db = get_db()
    if owner_id is not None:
        db.execute("DELETE FROM inventory_uploads WHERE customer_id = ? AND dataset_id = ?", (owner_id, dataset_id))
        db.execute("DELETE FROM app_settings WHERE key = ?", (f"inventory_file_{owner_id}_{dataset_id}",))
        db.execute("DELETE FROM datasets WHERE id = ? AND owner_id = ?", (dataset_id, owner_id))
        if was_active:
            next_ds = db.execute(
                "SELECT id FROM datasets WHERE owner_id = ? AND status = 'ready' AND is_sample = 0 ORDER BY id DESC LIMIT 1",
                (owner_id,),
            ).fetchone()
            if next_ds is not None:
                db.execute("UPDATE datasets SET is_active = 0 WHERE owner_id = ?", (owner_id,))
                db.execute("UPDATE datasets SET is_active = 1 WHERE id = ? AND owner_id = ?", (next_ds["id"], owner_id))
    else:
        db.execute("DELETE FROM inventory_uploads WHERE dataset_id = ?", (dataset_id,))
        db.execute("DELETE FROM app_settings WHERE key = ?", (f"inventory_file_{dataset_id}",))
        db.execute("DELETE FROM datasets WHERE id = ?", (dataset_id,))
    db.commit()
    return dataset


# ---------- Notifications Center ----------

def create_notification(owner_id, category, title, message, severity="info", link=None):
    db = get_db()
    cursor = db.execute(
        "INSERT INTO notifications (owner_id, category, title, message, severity, link, is_read, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, 0, ?)",
        (owner_id, str(category)[:40], str(title)[:140], str(message)[:500], str(severity)[:20], link, _now_utc()),
    )
    db.commit()
    return cursor.lastrowid


def list_notifications(owner_id, limit=50):
    rows = get_db().execute(
        "SELECT * FROM notifications WHERE owner_id = ? ORDER BY id DESC LIMIT ?",
        (owner_id, int(limit)),
    ).fetchall()
    return [dict(r) for r in rows]


def count_unread_notifications(owner_id):
    if owner_id is None:
        return 0
    row = get_db().execute(
        "SELECT COUNT(*) AS cnt FROM notifications WHERE owner_id = ? AND is_read = 0",
        (owner_id,),
    ).fetchone()
    return int(row["cnt"]) if row else 0


def mark_notification_read(owner_id, notification_id):
    db = get_db()
    cursor = db.execute("UPDATE notifications SET is_read = 1 WHERE id = ? AND owner_id = ?", (notification_id, owner_id))
    db.commit()
    return cursor.rowcount > 0


def mark_all_notifications_read(owner_id):
    db = get_db()
    db.execute("UPDATE notifications SET is_read = 1 WHERE owner_id = ?", (owner_id,))
    db.commit()


def delete_notification(owner_id, notification_id):
    db = get_db()
    cursor = db.execute("DELETE FROM notifications WHERE id = ? AND owner_id = ?", (notification_id, owner_id))
    db.commit()
    return cursor.rowcount > 0


# ---------- Report Scheduler ----------

def create_report_schedule(owner_id, dataset_id, report_type, fmt, frequency, run_time, next_run_at):
    db = get_db()
    cursor = db.execute(
        "INSERT INTO report_schedules (owner_id, dataset_id, report_type, format, frequency, run_time, next_run_at, status, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, 'active', ?)",
        (owner_id, dataset_id, report_type, fmt, frequency, run_time, next_run_at, _now_utc()),
    )
    db.commit()
    return cursor.lastrowid


def list_report_schedules(owner_id):
    rows = get_db().execute(
        "SELECT * FROM report_schedules WHERE owner_id = ? ORDER BY id DESC",
        (owner_id,),
    ).fetchall()
    return [dict(r) for r in rows]


def get_report_schedule(owner_id, schedule_id):
    row = get_db().execute(
        "SELECT * FROM report_schedules WHERE id = ? AND owner_id = ?",
        (schedule_id, owner_id),
    ).fetchone()
    return dict(row) if row else None


def toggle_report_schedule(owner_id, schedule_id):
    row = get_report_schedule(owner_id, schedule_id)
    if not row:
        return None
    new_status = "paused" if row["status"] == "active" else "active"
    db = get_db()
    db.execute("UPDATE report_schedules SET status = ? WHERE id = ? AND owner_id = ?", (new_status, schedule_id, owner_id))
    db.commit()
    return new_status


def mark_schedule_ran(schedule_id, next_run_at):
    db = get_db()
    db.execute(
        "UPDATE report_schedules SET last_run_at = ?, next_run_at = ? WHERE id = ?",
        (_now_utc(), next_run_at, schedule_id),
    )
    db.commit()


def delete_report_schedule(owner_id, schedule_id):
    db = get_db()
    cursor = db.execute("DELETE FROM report_schedules WHERE id = ? AND owner_id = ?", (schedule_id, owner_id))
    db.commit()
    return cursor.rowcount > 0


# ---------- AI Assistant Messages ----------

def save_ai_message(owner_id, dataset_id, role, content, evidence=None):
    db = get_db()
    cursor = db.execute(
        "INSERT INTO ai_messages (owner_id, dataset_id, role, content, evidence_json, created_at) VALUES (?, ?, ?, ?, ?, ?)",
        (owner_id, dataset_id, role, content, json.dumps(evidence) if evidence else None, _now_utc()),
    )
    db.commit()
    return cursor.lastrowid


def list_ai_messages(owner_id, dataset_id=None, limit=40):
    db = get_db()
    if dataset_id is not None:
        rows = db.execute(
            "SELECT * FROM ai_messages WHERE owner_id = ? AND dataset_id = ? ORDER BY id ASC LIMIT ?",
            (owner_id, dataset_id, int(limit)),
        ).fetchall()
    else:
        rows = db.execute(
            "SELECT * FROM ai_messages WHERE owner_id = ? ORDER BY id ASC LIMIT ?",
            (owner_id, int(limit)),
        ).fetchall()
    return [_to_dict(r) for r in rows]


def clear_ai_messages(owner_id, dataset_id=None):
    db = get_db()
    if dataset_id is not None:
        db.execute("DELETE FROM ai_messages WHERE owner_id = ? AND dataset_id = ?", (owner_id, dataset_id))
    else:
        db.execute("DELETE FROM ai_messages WHERE owner_id = ?", (owner_id,))
    db.commit()


# ---------- Inventory Uploads ----------

def record_inventory_upload(customer_id, dataset_id, original_filename, stored_filename, row_count=0, validation_status="valid", metadata=None):
    db = get_db()
    cursor = db.execute(
        "INSERT INTO inventory_uploads (customer_id, dataset_id, original_filename, stored_filename, "
        "row_count, validation_status, metadata_json, uploaded_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (
            customer_id,
            dataset_id,
            original_filename[:180],
            stored_filename,
            int(row_count),
            validation_status,
            json.dumps(metadata) if metadata is not None else None,
            _now_utc(),
        ),
    )
    db.commit()
    return cursor.lastrowid


def get_latest_inventory_upload(customer_id, dataset_id):
    row = get_db().execute(
        "SELECT * FROM inventory_uploads WHERE customer_id = ? AND dataset_id = ? ORDER BY id DESC LIMIT 1",
        (customer_id, dataset_id),
    ).fetchone()
    return _to_dict(row)


def list_inventory_uploads(customer_id):
    rows = get_db().execute("SELECT * FROM inventory_uploads WHERE customer_id = ? ORDER BY id DESC", (customer_id,)).fetchall()
    return [_to_dict(r) for r in rows]


# ---------- Report History ----------

def record_report(owner_id, dataset_id, report_type, fmt, filename):
    db = get_db()
    cursor = db.execute(
        "INSERT INTO report_history (owner_id, dataset_id, report_type, format, filename, created_at) VALUES (?, ?, ?, ?, ?, ?)",
        (owner_id, dataset_id, report_type, fmt, filename, _now_utc()),
    )
    db.commit()
    return cursor.lastrowid


def list_reports(owner_id, limit=30):
    rows = get_db().execute("SELECT * FROM report_history WHERE owner_id = ? ORDER BY id DESC LIMIT ?", (owner_id, limit)).fetchall()
    return [dict(r) for r in rows]


# ---------- Admin Activity Logs ----------

def log_admin_activity(action, actor="admin", target_type=None, target_id=None, details=None):
    db = get_db()
    db.execute(
        "INSERT INTO admin_activity_logs (action, actor, target_type, target_id, details, created_at) VALUES (?, ?, ?, ?, ?, ?)",
        (
            str(action)[:80],
            str(actor)[:80],
            str(target_type)[:40] if target_type is not None else None,
            str(target_id)[:60] if target_id is not None else None,
            str(details)[:400] if details is not None else None,
            _now_utc(),
        ),
    )
    db.commit()


def list_admin_activity_logs(limit=50):
    rows = get_db().execute("SELECT * FROM admin_activity_logs ORDER BY id DESC LIMIT ?", (int(limit),)).fetchall()
    return [dict(r) for r in rows]


# ---------- SQLite Backup & Restoration ----------

def backup_database(src_path, backup_dir):
    backup_dir = Path(backup_dir)
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    name = f"marketmind_backup_{stamp}_{secrets.token_hex(4)}.db"
    dest = backup_dir / name
    with closing(sqlite3.connect(str(src_path))) as src, closing(sqlite3.connect(str(dest))) as dst:
        src.backup(dst)
    return dest


def validate_sqlite_backup(candidate_path):
    p = Path(candidate_path)
    if not p.exists() or p.stat().st_size < 100:
        return False, "Backup file is empty or missing."
    try:
        with closing(sqlite3.connect(str(p))) as conn:
            check = conn.execute("PRAGMA integrity_check").fetchone()
            if not check or check[0] != "ok":
                return False, "SQLite integrity check failed."
            tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
            missing = REQUIRED_BACKUP_TABLES - tables
            if missing:
                return False, f"Missing required tables: {', '.join(sorted(missing))}"
    except sqlite3.DatabaseError:
        return False, "File is not a valid SQLite database."
    return True, "ok"


def restore_database(candidate_path, active_path, backup_dir):
    ok, msg = validate_sqlite_backup(candidate_path)
    if not ok:
        return False, msg, None
    safety_path = backup_database(active_path, backup_dir)
    old_conn = g.pop("db", None)
    if old_conn is not None:
        old_conn.close()
    tmp_path = Path(active_path).with_suffix(".restore_tmp")
    shutil.copyfile(candidate_path, tmp_path)
    with closing(sqlite3.connect(str(tmp_path))) as src, closing(sqlite3.connect(str(active_path))) as dst:
        src.backup(dst)
    tmp_path.unlink(missing_ok=True)
    return True, "ok", safety_path


# ---------- App Settings ----------

def get_setting(key, default=None):
    row = get_db().execute("SELECT value FROM app_settings WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else default


def set_setting(key, value):
    db = get_db()
    db.execute(
        "INSERT INTO app_settings (key, value, updated_at) VALUES (?, ?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
        (key, str(value), _now_utc()),
    )
    db.commit()
