"""Protected Administrator Interface (single shared administrator identity).

Security measures:
- Default demonstration admin account is automatically seeded in SQLite (admin_accounts)
  on first startup as a salted Werkzeug hash. Never hardcoded in plaintext or overwritten
  on subsequent startups. Environment variables (ADMIN_EMAIL / ADMIN_PASSWORD_HASH) are
  still honored when explicitly set (e.g., automated test fixtures or custom deployments).
- Passwords verified with Werkzeug check_password_hash() (salted scrypt/pbkdf2).
- Email verified with secrets.compare_digest() to prevent timing leaks.
- Per-IP login attempt rate limiting with automatic lockout window.
- Session expiration and session_version invalidation enforced server-side on every endpoint.
- Every admin endpoint enforces @require_admin server-side authorization.
- CSRF token rotated upon successful login.
- Administrators never inspect or expose raw customer uploaded dataset contents.
"""
from functools import wraps
from pathlib import Path
import re
import secrets
import shutil
import sys
import time

from flask import Blueprint, abort, current_app, flash, jsonify, redirect, render_template, request, send_file, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from app.i18n import translate
from app.models.database_models import (
    backup_database,
    create_dataset,
    delete_customer_and_data,
    delete_dataset,
    get_admin_account,
    get_admin_summary_stats,
    get_customer_by_id,
    get_db,
    get_schema_version,
    list_admin_activity_logs,
    list_customers,
    list_customers_filtered,
    list_datasets,
    list_recent_logins,
    log_admin_activity,
    record_admin_login,
    restore_database,
    rotate_recovery_code,
    set_customer_status,
    update_admin_password,
)
from app.routes.upload_routes import _process_and_activate, _remove_files
from app.services.data_loader import guess_column_mapping, read_dataset_file
from app.utils.auth import generate_recovery_code, normalize_recovery_code, pop_one_time_recovery_code, store_one_time_recovery_code
from app.utils.errors import DataError
from app.utils.helpers import new_stored_name

bp = Blueprint("admin", __name__, url_prefix="/admin")

MIN_ADMIN_PASSWORD_LEN = 8
_FAILED_ATTEMPTS = {}


def _client_ip():
    if current_app.config.get("TRUST_PROXY_HEADERS"):
        forwarded = request.headers.get("X-Forwarded-For", "")
        if forwarded:
            return forwarded.split(",")[0].strip()
    return request.remote_addr or "unknown"


def _prune_attempts(ip, window):
    now = time.time()
    recent = [ts for ts in _FAILED_ATTEMPTS.get(ip, []) if now - ts < window]
    if recent:
        _FAILED_ATTEMPTS[ip] = recent
    else:
        _FAILED_ATTEMPTS.pop(ip, None)
    return recent


def _is_locked_out(ip):
    window = current_app.config.get("ADMIN_LOCKOUT_SECONDS", 300)
    max_attempts = current_app.config.get("ADMIN_MAX_LOGIN_ATTEMPTS", 5)
    return len(_prune_attempts(ip, window)) >= max_attempts


def _record_failure(ip):
    window = current_app.config.get("ADMIN_LOCKOUT_SECONDS", 300)
    attempts = _prune_attempts(ip, window)
    attempts.append(time.time())
    _FAILED_ATTEMPTS[ip] = attempts


def _clear_failures(ip):
    _FAILED_ATTEMPTS.pop(ip, None)


def _resolve_admin_credentials():
    """Return dict with email, password_hash, source ('db'|'env'), id, session_version, password_changed_at.
    Checks SQLite first so password changes made inside the Admin Dashboard always persist across restarts.
    """
    row = get_admin_account()
    if row and row.get("email") and row.get("password_hash"):
        return {
            "id": row["id"],
            "email": (row["email"] or "").strip().lower(),
            "password_hash": row["password_hash"],
            "session_version": row.get("session_version") or 1,
            "password_changed_at": row.get("password_changed_at"),
            "source": "db",
        }
    env_email = (current_app.config.get("ADMIN_EMAIL") or current_app.config.get("ADMIN_USERNAME") or "").strip().lower()
    env_hash = (current_app.config.get("ADMIN_PASSWORD_HASH") or "").strip()
    if env_email and env_hash:
        return {
            "id": None,
            "email": env_email,
            "password_hash": env_hash,
            "session_version": 1,
            "password_changed_at": "env",
            "source": "env",
        }
    return None


def _admin_configured():
    return _resolve_admin_credentials() is not None


def _clear_admin_session():
    session.pop("is_admin", None)
    session.pop("admin_login_at", None)
    session.pop("admin_session_version", None)
    session.pop("admin_email", None)
    session.pop("admin_recovery_nonce", None)


def _is_admin_authenticated():
    if session.get("is_admin") is not True:
        return False
    login_at = session.get("admin_login_at")
    if not isinstance(login_at, (int, float)):
        _clear_admin_session()
        return False
    timeout_secs = current_app.config.get("ADMIN_SESSION_TIMEOUT_MINUTES", 30) * 60
    if time.time() - login_at > timeout_secs:
        _clear_admin_session()
        return False
    creds = _resolve_admin_credentials()
    if creds and creds["source"] == "db":
        if session.get("admin_session_version", 1) != creds["session_version"]:
            _clear_admin_session()
            return False
    return True


def require_admin(view_fn):
    """Server-side authorization guard applied to every protected admin endpoint."""
    @wraps(view_fn)
    def wrapped(*args, **kwargs):
        if not _is_admin_authenticated():
            if request.path.startswith("/admin/diagnostics"):
                return jsonify({"error": "Administrator authentication required."}), 401
            flash(translate("admin.auth_required"), "error")
            return redirect(url_for("admin.login"))
        return view_fn(*args, **kwargs)
    return wrapped


def _find_ready_sample_dataset():
    processed_folder = Path(current_app.config["PROCESSED_FOLDER"])
    for ds in list_datasets(only_samples=True):
        if ds.get("is_sample") and ds.get("status") == "ready" and ds.get("processed_filename"):
            if (processed_folder / ds["processed_filename"]).exists():
                return ds
    return None


def _read_log_tail(max_lines=100):
    log_path = Path(current_app.config["DATABASE_PATH"]).parent / "marketmind.log"
    if not log_path.exists():
        return []
    try:
        lines = log_path.read_text(encoding="utf-8", errors="replace").splitlines()
        return lines[-max_lines:]
    except Exception:
        return []


@bp.route("/login", methods=["GET", "POST"])
def login():
    if _is_admin_authenticated():
        return redirect(url_for("admin.dashboard"))

    creds = _resolve_admin_credentials()
    configured = creds is not None
    if request.method == "POST":
        if not configured:
            flash(translate("admin.not_configured"), "error")
            return render_template("admin_login.html", configured=False), 503

        ip = _client_ip()
        if _is_locked_out(ip):
            current_app.logger.warning("Admin login blocked (rate limit) from IP %s", ip)
            flash(translate("admin.rate_limited"), "error")
            return render_template("admin_login.html", configured=True), 429

        username = (request.form.get("username") or request.form.get("email") or "").strip().lower()
        password = request.form.get("password", "")

        user_ok = secrets.compare_digest(username.encode("utf-8"), creds["email"].encode("utf-8"))
        pass_ok = check_password_hash(creds["password_hash"], password)

        if user_ok and pass_ok:
            _clear_failures(ip)
            keep_lang = session.get("lang", "en")
            session.clear()
            session.permanent = True
            session["lang"] = keep_lang
            session["is_admin"] = True
            session["admin_login_at"] = time.time()
            session["admin_email"] = creds["email"]
            session["admin_session_version"] = creds["session_version"]
            session["csrf_token"] = secrets.token_hex(16)
            if creds["id"] is not None:
                record_admin_login(creds["id"])
            log_admin_activity("admin_login_success", actor=creds["email"], details=f"ip={ip}")
            current_app.logger.info("Administrator signed in from IP %s", ip)
            flash(translate("admin.login_success"), "success")
            return redirect(url_for("admin.dashboard"))

        _record_failure(ip)
        log_admin_activity("admin_login_failed", details=f"ip={ip}")
        current_app.logger.warning("Failed administrator login attempt from IP %s", ip)
        flash(translate("admin.login_failed"), "error")
        return render_template("admin_login.html", configured=True), 401

    return render_template("admin_login.html", configured=configured)


@bp.post("/logout")
def logout():
    _clear_admin_session()
    flash(translate("admin.logout_success"), "info")
    return redirect(url_for("main.index"))


@bp.get("")
@bp.get("/")
@require_admin
def dashboard():
    search = request.args.get("q", "").strip()
    sort = request.args.get("sort", "newest").strip()
    try:
        page = max(1, int(request.args.get("page", "1")))
    except ValueError:
        page = 1

    customer_page = list_customers_filtered(search=search, sort=sort, page=page, per_page=10)
    stats = get_admin_summary_stats()
    datasets = list_datasets()
    recent_logins = list_recent_logins(10)
    creds = _resolve_admin_credentials()
    sample_sales_exists = Path(current_app.config["SAMPLE_DATA_PATH"]).exists()
    sample_inv_exists = Path(current_app.config["SAMPLE_INVENTORY_PATH"]).exists()
    try:
        get_db().execute("SELECT 1").fetchone()
        db_ok = True
    except Exception:
        db_ok = False

    db_path_obj = Path(current_app.config["DATABASE_PATH"])
    db_size_kb = round(db_path_obj.stat().st_size / 1024, 1) if db_path_obj.exists() else 0

    diag = {
        "python_version": sys.version.split()[0],
        "db_ok": db_ok,
        "db_path": db_path_obj.name,
        "db_size_kb": db_size_kb,
        "total_datasets": stats["total_datasets"],
        "customer_datasets": stats["customer_datasets"],
        "total_customers": stats["total_customers"],
        "active_customers": stats["active_customers"],
        "disabled_customers": stats["disabled_customers"],
        "sample_datasets": stats["sample_datasets"],
        "customer_records": stats["customer_records"],
        "total_records": stats["total_records"],
        "sample_sales_exists": sample_sales_exists,
        "sample_inv_exists": sample_inv_exists,
        "cookie_secure": bool(current_app.config.get("SESSION_COOKIE_SECURE")),
        "cookie_httponly": bool(current_app.config.get("SESSION_COOKIE_HTTPONLY")),
        "csrf_enabled": bool(current_app.config.get("CSRF_ENABLED")),
        "timeout_minutes": current_app.config.get("ADMIN_SESSION_TIMEOUT_MINUTES", 30),
        "schema_version": get_schema_version(),
        "admin_email": creds["email"] if creds else "",
        "admin_source": creds["source"] if creds else "none",
        "needs_password_change": bool(creds and creds["source"] == "db" and not creds.get("password_changed_at")),
    }
    return render_template(
        "admin_dashboard.html",
        diag=diag,
        datasets=datasets,
        customers=customer_page["items"],
        customer_page=customer_page,
        search=search,
        sort=sort,
        recent_logins=recent_logins,
        log_lines=_read_log_tail(25),
        activity_logs=list_admin_activity_logs(40),
        backups=_list_backups(),
        assisted_recovery=pop_one_time_recovery_code(session.pop("admin_recovery_nonce", None), scope="admin"),
    )


@bp.post("/password")
@require_admin
def change_password():
    creds = _resolve_admin_credentials()
    if not creds or creds["source"] != "db":
        flash("Administrator password is managed by environment variables in this deployment.", "info")
        return redirect(url_for("admin.dashboard"))

    current_pw = request.form.get("current_password", "")
    new_pw = request.form.get("new_password", "")
    confirm_pw = request.form.get("confirm_password", "")

    if not check_password_hash(creds["password_hash"], current_pw):
        flash("Current administrator password is incorrect.", "error")
        return redirect(url_for("admin.dashboard"))
    if len(new_pw) < MIN_ADMIN_PASSWORD_LEN:
        flash(f"New password must be at least {MIN_ADMIN_PASSWORD_LEN} characters.", "error")
        return redirect(url_for("admin.dashboard"))
    if new_pw != confirm_pw:
        flash("New passwords do not match.", "error")
        return redirect(url_for("admin.dashboard"))

    update_admin_password(creds["id"], generate_password_hash(new_pw))
    session["admin_session_version"] = creds["session_version"] + 1
    log_admin_activity("admin_password_changed", actor=creds["email"])
    current_app.logger.info("Administrator changed password successfully.")
    flash("Administrator password updated successfully.", "success")
    return redirect(url_for("admin.dashboard"))


@bp.post("/customers/<int:customer_id>/status")
@require_admin
def toggle_customer_status(customer_id):
    customer = get_customer_by_id(customer_id)
    if customer is None:
        flash(translate("admin.customer_not_found"), "error")
        return redirect(url_for("admin.dashboard"))
    new_status = "disabled" if customer.get("account_status") == "active" else "active"
    set_customer_status(customer_id, new_status)
    log_admin_activity(
        f"customer_{new_status}",
        actor=session.get("admin_email", "admin"),
        target_type="customer",
        target_id=customer_id,
    )
    flash(f"Customer account #{customer_id} is now {new_status}.", "success")
    return redirect(url_for("admin.dashboard"))


@bp.post("/customers/<int:customer_id>/delete")
@require_admin
def delete_customer(customer_id):
    customer = get_customer_by_id(customer_id)
    if customer is None:
        flash(translate("admin.customer_not_found"), "error")
        return redirect(url_for("admin.dashboard"))
    datasets = delete_customer_and_data(customer_id)
    upload_dir = Path(current_app.config["UPLOAD_FOLDER"])
    proc_dir = Path(current_app.config["PROCESSED_FOLDER"])
    for ds in datasets:
        if ds.get("stored_filename"):
            (upload_dir / ds["stored_filename"]).unlink(missing_ok=True)
        if ds.get("processed_filename"):
            (proc_dir / ds["processed_filename"]).unlink(missing_ok=True)
    log_admin_activity(
        "customer_deleted",
        actor=session.get("admin_email", "admin"),
        target_type="customer",
        target_id=customer_id,
        details=f"removed_files={len(datasets)}",
    )
    current_app.logger.info("Administrator deleted customer account id=%s", customer_id)
    flash(f"Customer account #{customer_id} and associated files were deleted.", "success")
    return redirect(url_for("admin.dashboard"))


@bp.post("/sample/load")
@require_admin
def load_sample():
    """Load internal sample dataset (reuses existing ready sample to avoid duplicates)."""
    existing = _find_ready_sample_dataset()
    if existing is not None:
        from app.models.database_models import set_active
        set_active(existing["id"])
        flash(translate("flash.sample_reused"), "info")
        return redirect(url_for("admin.dashboard"))

    sample = Path(current_app.config["SAMPLE_DATA_PATH"])
    if not sample.exists():
        flash(translate("flash.sample_missing"), "error")
        return redirect(url_for("admin.dashboard"))

    stored_name = new_stored_name("csv")
    dest_path = Path(current_app.config["UPLOAD_FOLDER"]) / stored_name
    shutil.copyfile(sample, dest_path)
    try:
        raw = read_dataset_file(dest_path, "csv")
    except DataError as error:
        dest_path.unlink(missing_ok=True)
        flash(str(error), "error")
        return redirect(url_for("admin.dashboard"))

    dataset_id = create_dataset("sample_data.csv (synthetic)", stored_name, len(raw), raw.shape[1], is_sample=True)
    try:
        _process_and_activate(dataset_id, raw, guess_column_mapping(raw.columns), day_first=None)
    except DataError as error:
        deleted = delete_dataset(dataset_id)
        if deleted:
            _remove_files(deleted)
        else:
            dest_path.unlink(missing_ok=True)
        flash(str(error), "error")
        return redirect(url_for("admin.dashboard"))

    log_admin_activity("sample_loaded", actor=session.get("admin_email", "admin"), target_type="dataset", target_id=dataset_id)
    current_app.logger.info("Administrator loaded internal sample dataset (id=%s)", dataset_id)
    flash(translate("flash.sample_loaded"), "success")
    return redirect(url_for("admin.dashboard"))


@bp.post("/sample/reset")
@require_admin
def reset_sample():
    """Delete internal sample datasets without affecting customer datasets."""
    removed = 0
    for ds in list_datasets(only_samples=True):
        if ds.get("is_sample"):
            deleted = delete_dataset(ds["id"])
            if deleted:
                _remove_files(deleted)
                removed += 1
    log_admin_activity("sample_reset", actor=session.get("admin_email", "admin"), target_type="dataset", details=f"removed={removed}")
    current_app.logger.info("Administrator reset internal sample datasets (removed=%s)", removed)
    flash(translate("admin.sample_reset", count=removed), "success")
    return redirect(url_for("admin.dashboard"))


@bp.get("/logs")
@require_admin
def logs():
    return render_template("admin_logs.html", log_lines=_read_log_tail(150))


@bp.get("/diagnostics")
@require_admin
def diagnostics():
    stats = get_admin_summary_stats()
    try:
        get_db().execute("SELECT 1").fetchone()
        db_status = "connected"
    except Exception:
        db_status = "error"
    return jsonify({
        "status": "ok" if db_status == "connected" else "degraded",
        "database": db_status,
        "schema_version": get_schema_version(),
        "python_version": sys.version.split()[0],
        "datasets_total": stats["total_datasets"],
        "datasets_customer": stats["customer_datasets"],
        "datasets_sample": stats["sample_datasets"],
        "records_total": stats["total_records"],
        "customers_total": stats["total_customers"],
        "customers_active": stats["active_customers"],
        "customers_disabled": stats["disabled_customers"],
        "sample_files": {
            "sample_data_csv": Path(current_app.config["SAMPLE_DATA_PATH"]).exists(),
            "sample_inventory_csv": Path(current_app.config["SAMPLE_INVENTORY_PATH"]).exists(),
        },
        "security": {
            "csrf_enabled": bool(current_app.config.get("CSRF_ENABLED")),
            "session_cookie_httponly": bool(current_app.config.get("SESSION_COOKIE_HTTPONLY")),
            "session_cookie_samesite": current_app.config.get("SESSION_COOKIE_SAMESITE"),
            "session_cookie_secure": bool(current_app.config.get("SESSION_COOKIE_SECURE")),
        },
    })


@bp.post("/customers/<int:customer_id>/recovery-reset")
@require_admin
def assist_recovery(customer_id):
    """Generate a fresh one-time recovery code for a locked-out customer (invalidates old code and sessions)."""
    customer = get_customer_by_id(customer_id)
    if customer is None:
        flash(translate("admin.customer_not_found"), "error")
        return redirect(url_for("admin.dashboard"))
    new_code = generate_recovery_code()
    rotate_recovery_code(customer_id, generate_password_hash(normalize_recovery_code(new_code)))
    # Never write the plaintext recovery code to logs
    log_admin_activity("customer_recovery_issued", actor=session.get("admin_email", "admin"), target_type="customer", target_id=customer_id)
    current_app.logger.info("Administrator issued replacement recovery code for customer id=%s", customer_id)
    session["admin_recovery_nonce"] = store_one_time_recovery_code(
        new_code,
        reason="admin_reset",
        email=customer["email"],
        full_name=customer["full_name"],
        scope="admin",
    )
    flash(translate("admin.recovery_issued"), "success")
    return redirect(url_for("admin.dashboard"))


_BACKUP_NAME_RE = re.compile(r"^marketmind_backup_\d{8}_\d{6}_[0-9a-f]{8}\.db$")


def _backup_dir():
    return Path(current_app.config["DATABASE_PATH"]).parent / "backups"


def _list_backups():
    bdir = _backup_dir()
    if not bdir.exists():
        return []
    items = []
    for f in sorted(bdir.glob("marketmind_backup_*.db"), reverse=True):
        if _BACKUP_NAME_RE.match(f.name):
            items.append({"name": f.name, "size": f.stat().st_size})
    return items


@bp.post("/database/backup")
@require_admin
def db_backup():
    dest = backup_database(current_app.config["DATABASE_PATH"], _backup_dir())
    log_admin_activity("db_backup", actor=session.get("admin_email", "admin"), target_type="database", target_id=dest.name)
    flash(translate("admin.backup_created", name=dest.name), "success")
    return redirect(url_for("admin.dashboard"))


@bp.get("/database/backup/<filename>")
@require_admin
def db_backup_download(filename):
    if not _BACKUP_NAME_RE.match(filename):
        abort(404)
    path = (_backup_dir() / filename).resolve()
    if path.parent != _backup_dir().resolve() or not path.exists():
        abort(404)
    log_admin_activity("db_backup_download", actor=session.get("admin_email", "admin"), target_type="database", target_id=filename)
    return send_file(path, as_attachment=True, download_name=filename, mimetype="application/octet-stream")


@bp.post("/database/restore")
@require_admin
def db_restore():
    file = request.files.get("backup_file")
    if file is None or not file.filename:
        flash(translate("admin.restore_choose_file"), "error")
        return redirect(url_for("admin.dashboard"))
    if not file.filename.lower().endswith(".db"):
        flash(translate("admin.restore_invalid_ext"), "error")
        return redirect(url_for("admin.dashboard"))

    bdir = _backup_dir()
    bdir.mkdir(parents=True, exist_ok=True)
    tmp_upload = bdir / f"_upload_{secrets.token_hex(8)}.db"
    file.save(tmp_upload)
    try:
        ok, msg, safety = restore_database(tmp_upload, current_app.config["DATABASE_PATH"], bdir)
    finally:
        tmp_upload.unlink(missing_ok=True)

    if not ok:
        log_admin_activity("db_restore_failed", actor=session.get("admin_email", "admin"), target_type="database", details=msg)
        flash(translate("admin.restore_failed", error=msg), "error")
        return redirect(url_for("admin.dashboard"))

    log_admin_activity("db_restore_success", actor=session.get("admin_email", "admin"), target_type="database", target_id=(safety.name if safety else None))
    flash(translate("admin.restore_success"), "success")
    return redirect(url_for("admin.dashboard"))
