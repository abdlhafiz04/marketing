"""Customer account registration, authentication, internal recovery-code system, workspace, and account management."""
from pathlib import Path
import re
import secrets
import time

from flask import Blueprint, current_app, flash, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from app.i18n import SUPPORTED_LANGUAGES, translate
from app.models.database_models import (
    create_customer,
    delete_customer_and_data,
    get_customer_by_email,
    is_admin_email,
    list_datasets,
    list_reports,
    record_customer_login,
    rotate_recovery_code,
    update_customer_password,
    update_customer_preferences,
    update_customer_profile,
    create_notification,
    update_customer_recovery_and_password,
)
from app.services.dataset_service import clear_session_active_dataset
from app.utils.auth import (
    clear_customer_session,
    generate_recovery_code,
    get_current_customer,
    normalize_recovery_code,
    pop_one_time_recovery_code,
    require_customer,
    store_one_time_recovery_code,
)

bp = Blueprint("auth", __name__)

BUSINESS_SIZES = ("micro", "small", "medium", "large")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
MIN_PASSWORD_LEN = 8
_LOGIN_FAILURES = {}


def _client_ip():
    if current_app.config.get("TRUST_PROXY_HEADERS"):
        forwarded = request.headers.get("X-Forwarded-For", "")
        if forwarded:
            return forwarded.split(",")[0].strip()
    return request.remote_addr or "unknown"


def _prune(ip, window):
    now = time.time()
    recent = [ts for ts in _LOGIN_FAILURES.get(ip, []) if now - ts < window]
    if recent:
        _LOGIN_FAILURES[ip] = recent
    else:
        _LOGIN_FAILURES.pop(ip, None)
    return recent


def _is_rate_limited(ip):
    window = current_app.config.get("ADMIN_LOCKOUT_SECONDS", 300)
    max_attempts = current_app.config.get("ADMIN_MAX_LOGIN_ATTEMPTS", 5)
    return len(_prune(ip, window)) >= max_attempts


def _record_login_failure(ip):
    window = current_app.config.get("ADMIN_LOCKOUT_SECONDS", 300)
    recent = _prune(ip, window)
    recent.append(time.time())
    _LOGIN_FAILURES[ip] = recent


def _start_customer_session(customer_id, preferred_lang="en", preferred_theme=None, session_version=1):
    """Regenerate session state cleanly on authentication (prevents session fixation)."""
    keep_lang = preferred_lang if preferred_lang in SUPPORTED_LANGUAGES else session.get("lang", "en")
    keep_theme = "dark"
    session.clear()
    session.permanent = True
    session["customer_id"] = customer_id
    session["customer_login_at"] = time.time()
    session["customer_session_version"] = session_version or 1
    session["lang"] = keep_lang
    session["theme"] = keep_theme
    session["csrf_token"] = secrets.token_hex(16)


@bp.route("/register", methods=["GET", "POST"])
def register():
    if get_current_customer() is not None:
        return redirect(url_for("auth.workspace"))

    if request.method == "POST":
        full_name = request.form.get("full_name", "").strip()
        business_name = request.form.get("business_name", "").strip()
        business_size = request.form.get("business_size", "small").strip().lower()
        email = request.form.get("email", "").strip().lower()
        phone = request.form.get("phone", "").strip()
        password = request.form.get("password", "")
        confirm = request.form.get("confirm_password", "")

        errors = []
        if not full_name:
            errors.append(translate("auth.err_full_name"))
        if not business_name:
            errors.append(translate("auth.err_business_name"))
        if business_size not in BUSINESS_SIZES:
            business_size = "small"
        if not EMAIL_RE.match(email):
            errors.append(translate("auth.err_email"))
        if len(password) < MIN_PASSWORD_LEN:
            errors.append(translate("auth.err_password_len", min_len=MIN_PASSWORD_LEN))
        if password != confirm:
            errors.append(translate("auth.err_password_match"))
        if email and is_admin_email(email):
            errors.append("This email address is reserved for administrator access.")
        elif email and get_customer_by_email(email) is not None:
            errors.append(translate("auth.err_email_exists"))

        if errors:
            for msg in errors:
                flash(msg, "error")
            return render_template("auth_register.html", business_sizes=BUSINESS_SIZES, form=request.form), 400

        pw_hash = generate_password_hash(password)
        raw_recovery_code = generate_recovery_code()
        recovery_hash = generate_password_hash(normalize_recovery_code(raw_recovery_code))

        try:
            customer_id = create_customer(
                full_name,
                business_name,
                business_size,
                email,
                pw_hash,
                phone=phone,
                recovery_code_hash=recovery_hash,
            )
        except ValueError as exc:
            flash(str(exc), "error")
            return render_template("auth_register.html", business_sizes=BUSINESS_SIZES, form=request.form), 400
        record_customer_login(customer_id)
        _start_customer_session(customer_id, preferred_lang=session.get("lang", "en"), session_version=1)
        # Keep plaintext code strictly server-side; only an opaque nonce enters the session cookie.
        session["recovery_nonce"] = store_one_time_recovery_code(
            raw_recovery_code, reason="register", email=email, scope="customer"
        )
        current_app.logger.info("New customer registered (id=%s)", customer_id)
        flash(translate("auth.register_success"), "success")
        return redirect(url_for("auth.recovery_code_once"))

    return render_template("auth_register.html", business_sizes=BUSINESS_SIZES, form={})


@bp.get("/recovery-code")
def recovery_code_once():
    """Display the newly generated recovery code exactly once, never again."""
    nonce = session.pop("recovery_nonce", None)
    entry = pop_one_time_recovery_code(nonce, scope="customer")
    if not entry:
        if get_current_customer() is not None:
            return redirect(url_for("auth.workspace"))
        return redirect(url_for("auth.login"))
    return render_template("auth_recovery_code.html", recovery_code=entry["code"], reason=entry["reason"], email=entry["email"])


@bp.route("/login", methods=["GET", "POST"])
def login():
    if get_current_customer() is not None:
        return redirect(url_for("auth.workspace"))

    if request.method == "POST":
        ip = _client_ip()
        if _is_rate_limited(ip):
            current_app.logger.warning("Customer login blocked (rate limit) from IP %s", ip)
            flash(translate("admin.rate_limited"), "error")
            return render_template("auth_login.html"), 429

        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        customer = get_customer_by_email(email) if email else None

        if customer and customer.get("account_status") == "disabled":
            _record_login_failure(ip)
            flash(translate("auth.login_failed"), "error")
            return render_template("auth_login.html"), 401

        if customer and check_password_hash(customer["password_hash"], password):
            _LOGIN_FAILURES.pop(ip, None)
            record_customer_login(customer["id"])
            _start_customer_session(
                customer["id"],
                preferred_lang=customer.get("preferred_lang", "en"),
                preferred_theme=customer.get("preferred_theme"),
                session_version=customer.get("session_version") or 1,
            )
            current_app.logger.info("Customer signed in (id=%s)", customer["id"])
            flash(translate("auth.login_success"), "success")
            return redirect(url_for("auth.workspace"))

        _record_login_failure(ip)
        flash(translate("auth.login_failed"), "error")
        return render_template("auth_login.html"), 401

    return render_template("auth_login.html")


@bp.post("/logout")
def logout():
    clear_session_active_dataset()
    clear_customer_session()
    session.pop("recovery_nonce", None)
    flash(translate("auth.logout_success"), "info")
    return redirect(url_for("main.index"))


@bp.route("/forgot-password", methods=["GET", "POST"])
def forgot_password():
    """Offline password recovery using email + private recovery code (never reveals email existence)."""
    if request.method == "POST":
        ip = _client_ip()
        if _is_rate_limited(ip):
            current_app.logger.warning("Password recovery blocked (rate limit) from IP %s", ip)
            flash(translate("admin.rate_limited"), "error")
            return render_template("auth_forgot.html"), 429

        email = request.form.get("email", "").strip().lower()
        raw_code = request.form.get("recovery_code", "")
        new_password = request.form.get("password", "")
        confirm = request.form.get("confirm_password", "")

        if len(new_password) < MIN_PASSWORD_LEN:
            flash(translate("auth.err_password_len", min_len=MIN_PASSWORD_LEN), "error")
            return render_template("auth_forgot.html"), 400
        if new_password != confirm:
            flash(translate("auth.err_password_match"), "error")
            return render_template("auth_forgot.html"), 400

        norm_code = normalize_recovery_code(raw_code)
        customer = get_customer_by_email(email) if EMAIL_RE.match(email) else None
        stored_hash = customer.get("recovery_code_hash") if customer else None

        if customer and stored_hash and norm_code and check_password_hash(stored_hash, norm_code):
            _LOGIN_FAILURES.pop(ip, None)
            replacement_code = generate_recovery_code()
            update_customer_recovery_and_password(
                customer["id"],
                generate_password_hash(new_password),
                generate_password_hash(normalize_recovery_code(replacement_code)),
            )
            current_app.logger.info("Customer completed recovery-code password reset (id=%s)", customer["id"])
            clear_customer_session()
            session["csrf_token"] = secrets.token_hex(16)
            session["recovery_nonce"] = store_one_time_recovery_code(
                replacement_code, reason="reset", email=email, scope="customer"
            )
            flash(translate("auth.reset_success"), "success")
            return redirect(url_for("auth.recovery_code_once"))

        _record_login_failure(ip)
        flash(translate("auth.reset_invalid"), "error")
        return render_template("auth_forgot.html"), 401

    return render_template("auth_forgot.html")


@bp.get("/workspace")
@require_customer
def workspace():
    customer = get_current_customer()
    datasets = list_datasets(owner_id=customer["id"])
    reports = list_reports(owner_id=customer["id"], limit=15)
    return render_template(
        "workspace.html",
        customer=customer,
        datasets=datasets,
        reports=reports,
    )


@bp.route("/account", methods=["GET", "POST"])
@require_customer
def account():
    customer = get_current_customer()
    if request.method == "POST":
        action = request.form.get("action", "preferences")
        if action == "profile":
            full_name = request.form.get("full_name", "").strip()
            business_name = request.form.get("business_name", "").strip()
            business_size = request.form.get("business_size", "small").strip().lower()
            phone = request.form.get("phone", "").strip()
            if not full_name:
                flash(translate("auth.err_full_name"), "error")
            elif not business_name:
                flash(translate("auth.err_business_name"), "error")
            else:
                if business_size not in BUSINESS_SIZES:
                    business_size = "small"
                update_customer_profile(customer["id"], full_name, business_name, business_size, phone=phone)
                flash(translate("auth.prefs_saved"), "success")
        elif action == "preferences":
            # Language is controlled strictly via the single global topbar selector.
            date_fmt = request.form.get("preferred_date_format", "auto")
            if date_fmt not in ("auto", "day_first", "month_first"):
                date_fmt = "auto"
            update_customer_preferences(customer["id"], preferred_date_format=date_fmt)
            flash(translate("auth.prefs_saved"), "success")
        elif action == "password":
            current_pw = request.form.get("current_password", "")
            new_pw = request.form.get("new_password", "")
            confirm_pw = request.form.get("confirm_password", "")
            if not check_password_hash(customer["password_hash"], current_pw):
                flash(translate("auth.err_current_pw"), "error")
            elif len(new_pw) < MIN_PASSWORD_LEN:
                flash(translate("auth.err_password_len", min_len=MIN_PASSWORD_LEN), "error")
            elif new_pw != confirm_pw:
                flash(translate("auth.err_password_match"), "error")
            else:
                update_customer_password(customer["id"], generate_password_hash(new_pw))
                session["customer_session_version"] = (customer.get("session_version") or 1) + 1
                create_notification(customer["id"], "security", "Password updated", "Your account password was changed successfully.", severity="info")
                flash(translate("auth.pw_changed"), "success")
        return redirect(url_for("auth.account"))

    datasets = list_datasets(owner_id=customer["id"])
    return render_template(
        "account.html",
        customer=customer,
        business_sizes=BUSINESS_SIZES,
        datasets=datasets,
    )


@bp.post("/account/recovery-regenerate")
@require_customer
def regenerate_recovery_code():
    """Generate a brand new one-time recovery code after authenticating with current password."""
    customer = get_current_customer()
    current_pw = request.form.get("current_password", "")
    if not check_password_hash(customer["password_hash"], current_pw):
        flash(translate("auth.err_current_pw"), "error")
        return redirect(url_for("auth.account"))

    new_code = generate_recovery_code()
    rotate_recovery_code(customer["id"], generate_password_hash(normalize_recovery_code(new_code)), bump_session=False)
    create_notification(customer["id"], "security", "Recovery code regenerated", "A new one-time recovery code was generated for your account.", severity="warning")
    session["recovery_nonce"] = store_one_time_recovery_code(
        new_code, reason="regenerate", email=customer["email"], scope="customer"
    )
    current_app.logger.info("Customer regenerated recovery code (id=%s)", customer["id"])
    flash("A new recovery code was generated. Save it safely—it is shown only once.", "success")
    return redirect(url_for("auth.recovery_code_once"))


@bp.post("/account/delete")
@require_customer
def delete_account():
    customer = get_current_customer()
    confirm_pw = request.form.get("password") or request.form.get("confirm_password", "")
    if not check_password_hash(customer["password_hash"], confirm_pw):
        flash(translate("auth.err_current_pw"), "error")
        return redirect(url_for("auth.account"))

    cid = customer["id"]
    datasets = delete_customer_and_data(cid)
    upload_dir = Path(current_app.config["UPLOAD_FOLDER"])
    proc_dir = Path(current_app.config["PROCESSED_FOLDER"])
    for ds in datasets:
        if ds.get("stored_filename"):
            (upload_dir / ds["stored_filename"]).unlink(missing_ok=True)
        if ds.get("processed_filename"):
            (proc_dir / ds["processed_filename"]).unlink(missing_ok=True)

    current_app.logger.info("Customer deleted account and associated data (id=%s)", cid)
    clear_customer_session()
    flash(translate("auth.account_deleted"), "info")
    return redirect(url_for("main.index"))
