"""Server-side customer session, ownership verification, and recovery-code helpers.

Security note:
- Plaintext recovery codes are NEVER stored in the Flask client-readable session cookie.
- One-time display uses an in-memory server-side store keyed by a random nonce with a 5-minute TTL.
"""
from functools import wraps
import secrets
import threading
import time

from flask import current_app, flash, jsonify, redirect, request, session, url_for

from app.i18n import translate
from app.models.database_models import get_customer_by_id

# Unambiguous uppercase alphanumeric alphabet (excludes 0/O, 1/I/L)
_RECOVERY_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
_ONE_TIME_TTL_SECONDS = 300
_ONE_TIME_LOCK = threading.Lock()
_ONE_TIME_CODES = {}


def generate_recovery_code():
    """Generate a cryptographically secure 20-character recovery code (XXXX-XXXX-XXXX-XXXX-XXXX)."""
    groups = ["".join(secrets.choice(_RECOVERY_ALPHABET) for _ in range(4)) for _ in range(5)]
    return "-".join(groups)


def normalize_recovery_code(raw_code):
    """Normalize a user-entered recovery code by stripping whitespace/hyphens and uppercasing."""
    if not raw_code:
        return ""
    return "".join(ch for ch in raw_code.upper() if ch.isalnum())


def _prune_one_time_codes(now=None):
    now = now or time.time()
    expired = [k for k, v in _ONE_TIME_CODES.items() if now - v["created_at"] > _ONE_TIME_TTL_SECONDS]
    for k in expired:
        _ONE_TIME_CODES.pop(k, None)


def store_one_time_recovery_code(code, reason="register", email="", full_name="", scope="customer"):
    """Store a plaintext recovery code server-side ONLY and return a random nonce for one-time retrieval."""
    nonce = secrets.token_urlsafe(24)
    with _ONE_TIME_LOCK:
        _prune_one_time_codes()
        _ONE_TIME_CODES[nonce] = {
            "code": code,
            "reason": reason,
            "email": email,
            "full_name": full_name,
            "scope": scope,
            "created_at": time.time(),
        }
    return nonce


def pop_one_time_recovery_code(nonce, scope="customer"):
    """Retrieve and immediately destroy a server-side one-time recovery code entry."""
    if not nonce:
        return None
    with _ONE_TIME_LOCK:
        _prune_one_time_codes()
        entry = _ONE_TIME_CODES.get(nonce)
        if not entry or entry.get("scope") != scope:
            return None
        return _ONE_TIME_CODES.pop(nonce, None)


def clear_customer_session():
    session.pop("customer_id", None)
    session.pop("customer_login_at", None)
    session.pop("customer_session_version", None)
    session.pop("recovery_nonce", None)


def get_current_customer():
    """Return the authenticated customer dict if session is valid, active, unexpired, and version matches."""
    cid = session.get("customer_id")
    login_at = session.get("customer_login_at")
    if cid is None or not isinstance(login_at, (int, float)):
        return None
    timeout_secs = current_app.config.get("CUSTOMER_SESSION_TIMEOUT_MINUTES", 60) * 60
    if time.time() - login_at > timeout_secs:
        clear_customer_session()
        return None
    customer = get_customer_by_id(cid)
    if customer is None or customer.get("account_status") == "disabled":
        clear_customer_session()
        return None
    sess_ver = session.get("customer_session_version", 1)
    db_ver = customer.get("session_version") or 1
    if sess_ver != db_ver:
        clear_customer_session()
        return None
    return customer


def require_customer(view_fn):
    """Server-side guard requiring an authenticated, unexpired customer session."""
    @wraps(view_fn)
    def wrapped(*args, **kwargs):
        customer = get_current_customer()
        if customer is None:
            if request.accept_mimetypes.best == "application/json" and not request.accept_mimetypes.accept_html:
                return jsonify({"error": "Customer sign-in required."}), 401
            flash(translate("auth.login_required"), "info")
            return redirect(url_for("auth.login"))
        return view_fn(*args, **kwargs)
    return wrapped
