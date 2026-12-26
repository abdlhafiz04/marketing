"""Home page, data overview, settings, and language switching."""
from urllib.parse import urlparse

from flask import Blueprint, flash, jsonify, make_response, redirect, render_template, request, session, url_for

from app.i18n import LANG_COOKIE_NAME, is_supported_language, translate
from app.models.database_models import get_db, list_datasets, update_customer_preferences
from app.utils.auth import get_current_customer, require_customer
from app.utils.helpers import get_active_data

bp = Blueprint("main", __name__)


def _safe_redirect_target():
    """Return a safe relative URL to redirect back to after switching language."""
    target = request.form.get("next") or request.args.get("next") or request.referrer
    if target:
        parsed = urlparse(target)
        # Only allow relative paths on the same site (prevents open-redirect issues)
        if not parsed.scheme and not parsed.netloc and parsed.path.startswith("/") and not parsed.path.startswith("//"):
            return f"{parsed.path}?{parsed.query}" if parsed.query else parsed.path
    return url_for("main.index")


def _apply_language(lang_code):
    """Save the chosen language in session, cookie, and DB (if signed in), then redirect back."""
    target = _safe_redirect_target()
    response = make_response(redirect(target))
    if is_supported_language(lang_code):
        session["lang"] = lang_code
        customer = get_current_customer()
        if customer:
            update_customer_preferences(customer["id"], preferred_lang=lang_code)
        response.set_cookie(LANG_COOKIE_NAME, lang_code, max_age=365 * 24 * 60 * 60, samesite="Lax")
        flash(translate("flash.language_changed", lang=lang_code), "success")
    return response


@bp.get("/")
def index():
    return render_template("index.html")


@bp.post("/language")
def set_language_post():
    lang_code = request.form.get("lang", "en")
    return _apply_language(lang_code)


@bp.get("/language/<lang_code>")
def set_language_get(lang_code):
    return _apply_language(lang_code)


@bp.get("/overview")
@require_customer
def overview():
    dataset, df = get_active_data()
    if df is None:
        flash(translate("flash.upload_first"), "info")
        return redirect(url_for("upload.upload_page"))

    preview = df.head(15).copy()
    preview["date"] = preview["date"].dt.strftime("%Y-%m-%d")
    preview = preview.astype(object).where(preview.notna(), "")
    mapping_rows = [
        (translate(f"field.{field}.label"), column)
        for field, column in dataset["column_mapping"].items()
        if column
    ]
    return render_template(
        "overview.html",
        dataset=dataset,
        report=dataset["cleaning_report"],
        mapping_rows=mapping_rows,
        columns=list(preview.columns),
        rows=preview.values.tolist(),
    )


@bp.get("/settings")
@require_customer
def settings():
    customer = get_current_customer()
    return render_template("settings.html", datasets=list_datasets(owner_id=customer["id"]))




@bp.post("/preferences")
@require_customer
def save_preferences():
    """Save customer currency (ETB default), display calendar (EC/GC), and business location."""
    customer = get_current_customer()
    currency = (request.form.get("currency") or "ETB").strip().upper()
    calendar = (request.form.get("calendar") or "GC").strip().upper()
    location = (request.form.get("business_location") or "Addis Ababa, Ethiopia").strip()[:120]
    if currency not in ("ETB", "USD", "EUR", "GBP", "KES", "SAR", "AED"):
        currency = "ETB"
    if calendar not in ("GC", "EC"):
        calendar = "GC"
    session["currency"] = currency
    session["calendar"] = calendar
    update_customer_preferences(
        customer["id"],
        preferred_currency=currency,
        preferred_calendar=calendar,
        business_location=location,
    )
    flash(f"Saved preferences: {currency}, {'Ethiopian Calendar (E.C.)' if calendar == 'EC' else 'Gregorian Calendar (G.C.)'}.", "success")
    return redirect(_safe_redirect_target())


@bp.get("/health")
def health():
    """Lightweight health check endpoint used by runall.py and hosting probes."""
    try:
        get_db().execute("SELECT 1").fetchone()
        db_ok = True
    except Exception:
        db_ok = False
    return jsonify({
        "status": "ok" if db_ok else "degraded",
        "database": "connected" if db_ok else "error",
        "version": "duoface7-ethiopian-final",
    }), (200 if db_ok else 503)
