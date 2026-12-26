"""REST JSON API blueprint for the MarketMind Vite frontend (/api/*).

Reuses the existing MarketMind services, SQLite database, and session auth
without modifying or breaking the existing Jinja template routes.
"""
from datetime import date, datetime
from functools import wraps
import math
from pathlib import Path

import numpy as np
import pandas as pd
from flask import Blueprint, current_app, jsonify, request, send_file, session
from werkzeug.security import check_password_hash, generate_password_hash

from app.i18n import SUPPORTED_LANGUAGES, get_direction, get_language, is_supported_language, translate
from app.models import database_models
from app.routes.auth_routes import (
    BUSINESS_SIZES,
    EMAIL_RE,
    MIN_PASSWORD_LEN,
    _client_ip,
    _is_rate_limited,
    _record_login_failure,
    _start_customer_session,
)
from app.routes.bi_routes import _inventory_setting_key, _resolve_inventory_for_dataset, export_report as _bi_export_report
from app.routes.duof5_routes import _ref_csv_path
from app.routes.upload_routes import _can_auto_process, _folder, _parse_day_first, _process_and_activate, _remove_files
from app.services.anomaly_detection import detect_anomalies
from app.services.business_insights import generate_insights
from app.services.customer_segmentation import DEFAULT_K, MAX_K, SEGMENT_RULES, elbow_table, run_segmentation
from app.services.data_loader import STANDARD_FIELDS, guess_column_mapping, load_processed, profile_dataframe, read_dataset_file
from app.services.data_quality import analyze_data_quality
from app.services.dataset_comparison import compare_datasets
from app.services.dataset_service import (
    clear_session_active_dataset,
    get_active_dataset_for_customer,
    get_dataset_dataframe,
    invalidate_dataset_cache,
    switch_active_dataset,
)
from app.services.ethiopian_market_ref import compare_uploaded_prices_to_reference, load_market_reference_csv
from app.services.export_center import EXPORT_GROUPS, EXPORT_TYPES, generate_export_bytes, get_export_availability
from app.services.file_converter import dataframe_to_csv_bytes, dataframe_to_excel_bytes
from app.services.inventory_analyzer import analyze_inventory, load_inventory_file
from app.services.market_basket import analyze_market_basket
from app.services.profitability_analyzer import analyze_profitability
from app.services.report_exporter import build_excel_report
from app.services.rfm_analyzer import compute_rfm
from app.services.sales_analyzer import (
    apply_filters,
    compute_kpis,
    filter_options,
    orders_per_customer,
    revenue_by_period,
    top_items,
    transaction_values,
    weekday_revenue,
)
from app.services.sales_forecasting import SETTINGS as FORECAST_SETTINGS, forecast_sales
from app.services.scheduler_service import compute_next_run, run_schedule_now
from app.services.whatif_simulator import run_simulation
from app.utils.auth import clear_customer_session, generate_recovery_code, get_current_customer, normalize_recovery_code
from app.utils.currency import DEFAULT_CURRENCY, DEFAULT_LOCATION, DEFAULT_TIMEZONE, SUPPORTED_CURRENCIES, normalize_currency_code
from app.utils.errors import DataError
from app.utils.helpers import clamp_int, format_money, get_active_data, new_stored_name, parse_filters
from app.utils.validators import get_extension, is_allowed_extension, safe_display_name, validate_mapping, validate_saved_file

bp = Blueprint("api", __name__, url_prefix="/api")

_PRIVATE_CUSTOMER_FIELDS = {"password_hash", "recovery_code_hash", "reset_token_hash", "reset_token_expires_at"}


def _json_safe(value):
    """Recursively convert pandas/numpy/date/non-finite objects into strict JSON-safe types."""
    if value is None:
        return None
    if isinstance(value, (bool, np.bool_)):
        return bool(value)
    if isinstance(value, (int, np.integer)):
        return int(value)
    if isinstance(value, (float, np.floating)):
        v = float(value)
        return None if (math.isnan(v) or math.isinf(v)) else v
    if isinstance(value, (pd.Timestamp, datetime, date)):
        return value.isoformat()[:10] if not isinstance(value, datetime) else value.isoformat()
    if isinstance(value, pd.Period):
        return str(value)
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, pd.DataFrame):
        return [_json_safe(row) for row in value.to_dict(orient="records")]
    if isinstance(value, pd.Series):
        return [{"label": _json_safe(idx), "value": _json_safe(val)} for idx, val in value.items()]
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_json_safe(v) for v in value]
    if isinstance(value, np.ndarray):
        return [_json_safe(v) for v in value.tolist()]
    if isinstance(value, str):
        return value
    try:
        if pd.isna(value):
            return None
    except Exception:
        pass
    return str(value)


def _public_customer(customer):
    if not customer:
        return None
    return {k: _json_safe(v) for k, v in customer.items() if k not in _PRIVATE_CUSTOMER_FIELDS}


def _public_dataset(dataset):
    if not dataset:
        return None
    return {k: _json_safe(v) for k, v in dataset.items() if k != "stored_filename"}


def _api_require_customer(view_fn):
    @wraps(view_fn)
    def wrapped(*args, **kwargs):
        customer = get_current_customer()
        if customer is None:
            return jsonify({"error": "Authentication required.", "code": "UNAUTHORIZED"}), 401
        return view_fn(*args, **kwargs)
    return wrapped


def _json_body():
    return request.get_json(silent=True) or {}


def _series_points(series, fmt="%Y-%m-%d"):
    if series is None or len(series) == 0:
        return []
    points = []
    for idx, val in series.items():
        if hasattr(idx, "strftime"):
            label = idx.strftime(fmt)
        else:
            label = str(idx)
        points.append({"label": label, "value": _json_safe(round(float(val), 2)) if pd.notna(val) else 0.0})
    return points


def _histogram_bins(series, bins=16):
    vals = pd.to_numeric(series, errors="coerce").dropna()
    if len(vals) == 0:
        return []
    counts, edges = np.histogram(vals.to_numpy(), bins=min(bins, max(4, int(math.sqrt(len(vals))))))
    out = []
    for i in range(len(counts)):
        out.append({
            "label": f"{edges[i]:,.0f}–{edges[i + 1]:,.0f}",
            "min": round(float(edges[i]), 2),
            "max": round(float(edges[i + 1]), 2),
            "count": int(counts[i]),
        })
    return out


def _no_dataset_response():
    return jsonify({
        "needs_dataset": True,
        "message": "No active dataset yet. Upload a sales file or load the sample Ethiopian supermarket dataset.",
    })


def _current_preferences(customer=None):
    code = session.get("currency") or (customer.get("preferred_currency") if customer else None) or DEFAULT_CURRENCY
    cal = session.get("calendar") or (customer.get("preferred_calendar") if customer else None) or "GC"
    lang = get_language()
    location = (customer.get("business_location") if customer else None) or DEFAULT_LOCATION
    return {
        "currency": normalize_currency_code(code),
        "calendar": "EC" if str(cal).upper() == "EC" else "GC",
        "language": lang,
        "direction": get_direction(lang),
        "timezone": DEFAULT_TIMEZONE,
        "location": location,
        "supported_currencies": list(SUPPORTED_CURRENCIES.values()),
        "languages": {k: v for k, v in SUPPORTED_LANGUAGES.items()},
    }


# ---------- Health & Auth ----------

@bp.get("/health")
def health():
    try:
        database_models.get_db().execute("SELECT 1").fetchone()
        db_ok = True
    except Exception:
        db_ok = False
    return jsonify({
        "ok": db_ok,
        "service": "MarketMind DuoFace 21 API",
        "db_ok": db_ok,
    }), 200 if db_ok else 503


@bp.get("/auth/me")
def auth_me():
    customer = get_current_customer()
    active_ds = get_active_dataset_for_customer(customer["id"]) if customer else None
    unread = database_models.count_unread_notifications(customer["id"]) if customer else 0
    return jsonify({
        "authenticated": customer is not None,
        "customer": _public_customer(customer),
        "active_dataset": _public_dataset(active_ds),
        "unread_notifications": int(unread),
        "preferences": _current_preferences(customer),
        "business_sizes": list(BUSINESS_SIZES),
        "max_upload_mb": current_app.config["MAX_UPLOAD_MB"],
        "allowed_extensions": sorted(current_app.config["ALLOWED_EXTENSIONS"]),
    })


@bp.post("/auth/login")
def auth_login():
    ip = _client_ip()
    if _is_rate_limited(ip):
        return jsonify({"error": "Too many failed login attempts. Please wait a few minutes and try again."}), 429

    data = _json_body()
    email = str(data.get("email") or "").strip().lower()
    password = str(data.get("password") or "")
    customer = database_models.get_customer_by_email(email) if email else None
    if customer is None or not check_password_hash(customer["password_hash"], password):
        _record_login_failure(ip)
        return jsonify({"error": translate("auth.err_invalid_login")}), 401
    if customer.get("account_status") == "disabled":
        return jsonify({"error": translate("auth.err_account_disabled")}), 403

    database_models.record_customer_login(customer["id"])
    _start_customer_session(
        customer["id"],
        preferred_lang=customer.get("preferred_lang") or "en",
        session_version=customer.get("session_version") or 1,
    )
    fresh = database_models.get_customer_by_id(customer["id"])
    active_ds = get_active_dataset_for_customer(customer["id"])
    unread = database_models.count_unread_notifications(customer["id"])
    return jsonify({
        "authenticated": True,
        "customer": _public_customer(fresh),
        "active_dataset": _public_dataset(active_ds),
        "unread_notifications": int(unread),
        "preferences": _current_preferences(fresh),
    })


@bp.post("/auth/register")
def auth_register():
    data = _json_body()
    full_name = str(data.get("full_name") or "").strip()
    business_name = str(data.get("business_name") or "").strip()
    business_size = str(data.get("business_size") or "small").strip().lower()
    email = str(data.get("email") or "").strip().lower()
    phone = str(data.get("phone") or "").strip()
    password = str(data.get("password") or "")
    confirm = str(data.get("confirm_password") or password)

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
    if email and database_models.is_admin_email(email):
        errors.append("This email address is reserved for administrator access.")
    elif email and database_models.get_customer_by_email(email) is not None:
        errors.append(translate("auth.err_email_exists"))
    if errors:
        return jsonify({"error": errors[0], "errors": errors}), 400

    pw_hash = generate_password_hash(password)
    raw_recovery_code = generate_recovery_code()
    recovery_hash = generate_password_hash(normalize_recovery_code(raw_recovery_code))
    try:
        customer_id = database_models.create_customer(
            full_name,
            business_name,
            business_size,
            email,
            pw_hash,
            phone=phone,
            recovery_code_hash=recovery_hash,
        )
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    database_models.record_customer_login(customer_id)
    _start_customer_session(customer_id, preferred_lang=session.get("lang", "en"), session_version=1)
    fresh = database_models.get_customer_by_id(customer_id)
    return jsonify({
        "authenticated": True,
        "customer": _public_customer(fresh),
        "active_dataset": None,
        "unread_notifications": 0,
        "recovery_code": raw_recovery_code,
        "preferences": _current_preferences(fresh),
    }), 201


@bp.post("/auth/logout")
def auth_logout():
    clear_session_active_dataset()
    clear_customer_session()
    return jsonify({"ok": True})


@bp.post("/auth/forgot")
def auth_forgot():
    data = _json_body()
    email = str(data.get("email") or "").strip().lower()
    raw_code = str(data.get("recovery_code") or "")
    new_password = str(data.get("new_password") or "")
    confirm = str(data.get("confirm_password") or new_password)

    if not EMAIL_RE.match(email) or not raw_code:
        return jsonify({"error": "Please enter your email address and recovery code."}), 400
    if len(new_password) < MIN_PASSWORD_LEN:
        return jsonify({"error": translate("auth.err_password_len", min_len=MIN_PASSWORD_LEN)}), 400
    if new_password != confirm:
        return jsonify({"error": translate("auth.err_password_match")}), 400

    customer = database_models.get_customer_by_email(email)
    norm_code = normalize_recovery_code(raw_code)
    if not customer or not customer.get("recovery_code_hash") or not check_password_hash(customer["recovery_code_hash"], norm_code):
        return jsonify({"error": "Invalid email address or recovery code."}), 400

    next_code = generate_recovery_code()
    database_models.update_customer_recovery_and_password(
        customer["id"],
        generate_password_hash(new_password),
        generate_password_hash(normalize_recovery_code(next_code)),
    )
    return jsonify({"ok": True, "recovery_code": next_code, "message": "Password reset successfully. Save your new recovery code."})


@bp.put("/auth/profile")
@_api_require_customer
def auth_update_profile():
    customer = get_current_customer()
    data = _json_body()
    full_name = str(data.get("full_name") or customer.get("full_name") or "").strip()
    business_name = str(data.get("business_name") or customer.get("business_name") or "").strip()
    business_size = str(data.get("business_size") or customer.get("business_size") or "small").strip().lower()
    phone = str(data.get("phone") if "phone" in data else (customer.get("phone") or "")).strip()
    if not full_name or not business_name:
        return jsonify({"error": "Full name and business name are required."}), 400
    if business_size not in BUSINESS_SIZES:
        business_size = "small"
    database_models.update_customer_profile(customer["id"], full_name, business_name, business_size, phone=phone)
    fresh = database_models.get_customer_by_id(customer["id"])
    return jsonify({"ok": True, "customer": _public_customer(fresh)})


@bp.put("/auth/preferences")
@_api_require_customer
def auth_update_preferences():
    customer = get_current_customer()
    data = _json_body()
    currency = str(data.get("currency") or customer.get("preferred_currency") or "ETB").strip().upper()
    calendar = str(data.get("calendar") or customer.get("preferred_calendar") or "GC").strip().upper()
    language = str(data.get("language") or session.get("lang") or "en").strip().lower()
    location = str(data.get("business_location") or customer.get("business_location") or DEFAULT_LOCATION).strip()[:120]

    if currency not in ("ETB", "USD", "EUR", "GBP", "KES", "SAR", "AED"):
        currency = "ETB"
    if calendar not in ("GC", "EC"):
        calendar = "GC"
    if not is_supported_language(language):
        language = "en"

    session["currency"] = currency
    session["calendar"] = calendar
    session["lang"] = language
    database_models.update_customer_preferences(
        customer["id"],
        preferred_currency=currency,
        preferred_calendar=calendar,
        preferred_lang=language,
        business_location=location,
    )
    fresh = database_models.get_customer_by_id(customer["id"])
    return jsonify({"ok": True, "customer": _public_customer(fresh), "preferences": _current_preferences(fresh)})


# ---------- Datasets & Upload ----------

@bp.get("/datasets")
@_api_require_customer
def list_customer_datasets():
    customer = get_current_customer()
    active_ds = get_active_dataset_for_customer(customer["id"])
    datasets = [_public_dataset(d) for d in database_models.list_datasets(owner_id=customer["id"])]
    return jsonify({
        "datasets": datasets,
        "active_dataset_id": active_ds["id"] if active_ds else None,
        "fields": list(STANDARD_FIELDS),
        "allowed_extensions": sorted(current_app.config["ALLOWED_EXTENSIONS"]),
        "max_upload_mb": current_app.config["MAX_UPLOAD_MB"],
    })


@bp.post("/datasets/load-sample")
@_api_require_customer
def load_sample_dataset():
    customer = get_current_customer()
    sample_path = Path(current_app.config.get("SAMPLE_ETHIOPIA_DATA_PATH") or current_app.config["SAMPLE_DATA_PATH"])
    if not sample_path.exists():
        return jsonify({"error": "Sample dataset file was not found on the server."}), 404

    stored_name = new_stored_name("csv")
    dest = _folder("UPLOAD_FOLDER") / stored_name
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(sample_path.read_bytes())

    try:
        raw, _meta = read_dataset_file(dest, "csv", return_meta=True)
        guessed = guess_column_mapping(raw.columns)
        dataset_id = database_models.create_dataset(
            "Sample Ethiopia Supermarket (Synthetic)",
            stored_name,
            len(raw),
            raw.shape[1],
            is_sample=True,
            owner_id=customer["id"],
        )
        report = _process_and_activate(
            dataset_id,
            raw,
            guessed,
            owner_id=customer["id"],
            calendar_mode="gc",
            default_currency=customer.get("preferred_currency") or "ETB",
        )
    except Exception as exc:
        dest.unlink(missing_ok=True)
        return jsonify({"error": f"Failed to load sample dataset: {exc}"}), 500

    dataset = database_models.get_dataset(dataset_id, owner_id=customer["id"], require_owner=True)
    return jsonify({
        "ok": True,
        "dataset": _public_dataset(dataset),
        "report": _json_safe(report),
    }), 201


@bp.post("/datasets/upload")
@_api_require_customer
def upload_dataset():
    file = request.files.get("dataset")
    if file is None or not file.filename:
        return jsonify({"error": translate("flash.choose_file_first")}), 400
    if not is_allowed_extension(file.filename, current_app.config["ALLOWED_EXTENSIONS"]):
        return jsonify({"error": "Supported file types: CSV, XLSX, XLS, TXT, JSON, PDF tables, and clear PNG/JPG images."}), 400

    extension = get_extension(file.filename)
    stored_name = new_stored_name(extension)
    path = _folder("UPLOAD_FOLDER") / stored_name
    file.save(path)
    try:
        validate_saved_file(path, extension)
        raw, meta = read_dataset_file(path, extension, return_meta=True)
    except DataError as error:
        path.unlink(missing_ok=True)
        return jsonify({"error": str(error)}), 422

    customer = get_current_customer()
    display_name = safe_display_name(file.filename)
    guessed = guess_column_mapping(raw.columns)
    profile = profile_dataframe(raw, guessed_mapping=guessed)
    can_auto, cal_mode, reasons = _can_auto_process(extension, meta, guessed, profile)

    try:
        dataset_id = database_models.create_dataset(display_name, stored_name, len(raw), raw.shape[1], owner_id=customer["id"])
    except Exception:
        path.unlink(missing_ok=True)
        return jsonify({"error": "We could not save your upload right now. Please try again in a moment."}), 500

    if can_auto:
        try:
            date_pref = customer.get("preferred_date_format") or "auto"
            report = _process_and_activate(
                dataset_id,
                raw,
                guessed,
                day_first=_parse_day_first(date_pref),
                owner_id=customer["id"],
                calendar_mode=cal_mode,
                default_currency=customer.get("preferred_currency") or "ETB",
            )
            dataset = database_models.get_dataset(dataset_id, owner_id=customer["id"], require_owner=True)
            return jsonify({
                "ok": True,
                "auto_processed": True,
                "needs_mapping": False,
                "dataset": _public_dataset(dataset),
                "report": _json_safe(report),
                "warnings": _json_safe(meta.get("warnings", [])),
            }), 201
        except DataError as error:
            reasons.append(str(error))

    preview = raw.head(10).astype(object).where(raw.head(10).notna(), "")
    dataset = database_models.get_dataset(dataset_id, owner_id=customer["id"], require_owner=True)
    return jsonify({
        "ok": True,
        "auto_processed": False,
        "needs_mapping": True,
        "reasons": _json_safe(reasons),
        "dataset": _public_dataset(dataset),
        "fields": list(STANDARD_FIELDS),
        "columns": [str(c) for c in raw.columns],
        "guessed_mapping": _json_safe(guessed),
        "calendar_mode": cal_mode,
        "profile": _json_safe(profile),
        "warnings": _json_safe(meta.get("warnings", [])),
        "preview_rows": _json_safe(preview.values.tolist()),
    }), 201


@bp.get("/datasets/<int:dataset_id>/mapping")
@_api_require_customer
def get_dataset_mapping(dataset_id):
    customer = get_current_customer()
    dataset = database_models.get_dataset(dataset_id, owner_id=customer["id"], require_owner=True)
    if dataset is None:
        return jsonify({"error": "Dataset not found."}), 404
    path = _folder("UPLOAD_FOLDER") / dataset["stored_filename"]
    if not path.exists():
        return jsonify({"error": "Original uploaded file not found."}), 404

    raw, meta = read_dataset_file(path, get_extension(dataset["stored_filename"]), return_meta=True)
    selected = dataset["column_mapping"] or guess_column_mapping(raw.columns)
    profile = profile_dataframe(raw, guessed_mapping=selected)
    detected_cal = (profile.get("calendar_hint") or {}).get("detected")
    detected_conf = (profile.get("calendar_hint") or {}).get("confidence")
    calendar_mode = (customer.get("preferred_calendar") or "GC").lower()
    if detected_cal in ("ec", "gc") and detected_conf in ("high", "medium"):
        calendar_mode = detected_cal

    preview = raw.head(10).astype(object).where(raw.head(10).notna(), "")
    return jsonify({
        "dataset": _public_dataset(dataset),
        "fields": list(STANDARD_FIELDS),
        "columns": [str(c) for c in raw.columns],
        "selected": _json_safe(selected),
        "calendar_mode": calendar_mode,
        "date_mode": customer.get("preferred_date_format") or "auto",
        "profile": _json_safe(profile),
        "warnings": _json_safe(meta.get("warnings", [])),
        "preview_rows": _json_safe(preview.values.tolist()),
    })


@bp.post("/datasets/<int:dataset_id>/mapping")
@_api_require_customer
def submit_dataset_mapping(dataset_id):
    customer = get_current_customer()
    dataset = database_models.get_dataset(dataset_id, owner_id=customer["id"], require_owner=True)
    if dataset is None:
        return jsonify({"error": "Dataset not found."}), 404
    path = _folder("UPLOAD_FOLDER") / dataset["stored_filename"]
    if not path.exists():
        return jsonify({"error": "Original uploaded file not found."}), 404

    data = _json_body()
    chosen = data.get("mapping") or {}
    date_mode = str(data.get("date_format") or customer.get("preferred_date_format") or "auto")
    calendar_mode = str(data.get("calendar_mode") or customer.get("preferred_calendar") or "gc").lower()
    if calendar_mode not in ("gc", "ec", "auto"):
        calendar_mode = "gc"

    raw, _meta = read_dataset_file(path, get_extension(dataset["stored_filename"]), return_meta=True)
    errors = validate_mapping(chosen, list(raw.columns))
    if errors:
        return jsonify({"error": errors[0], "errors": errors}), 400

    try:
        report = _process_and_activate(
            dataset_id,
            raw,
            chosen,
            dataset["processed_filename"],
            day_first=_parse_day_first(date_mode),
            owner_id=customer["id"],
            calendar_mode=calendar_mode,
            default_currency=customer.get("preferred_currency") or "ETB",
        )
    except DataError as error:
        return jsonify({"error": str(error)}), 422

    fresh = database_models.get_dataset(dataset_id, owner_id=customer["id"], require_owner=True)
    return jsonify({"ok": True, "dataset": _public_dataset(fresh), "report": _json_safe(report)})


@bp.get("/datasets/<int:dataset_id>/overview")
@_api_require_customer
def dataset_overview(dataset_id):
    customer = get_current_customer()
    dataset, df = get_dataset_dataframe(customer["id"], dataset_id)
    if dataset is None or df is None:
        return jsonify({"error": "Dataset not found or not processed yet."}), 404
    preview = df.head(20).copy()
    if "date" in preview.columns:
        preview["date"] = pd.to_datetime(preview["date"], errors="coerce").dt.strftime("%Y-%m-%d")
    preview = preview.astype(object).where(preview.notna(), "")
    return jsonify({
        "dataset": _public_dataset(dataset),
        "cleaning_report": _json_safe(dataset.get("cleaning_report")),
        "columns": [str(c) for c in preview.columns],
        "rows": _json_safe(preview.values.tolist()),
    })


@bp.post("/datasets/<int:dataset_id>/activate")
@_api_require_customer
def activate_dataset(dataset_id):
    customer = get_current_customer()
    if not switch_active_dataset(customer["id"], dataset_id):
        return jsonify({"error": translate("flash.dataset_not_ready")}), 400
    invalidate_dataset_cache(owner_id=customer["id"])
    active = get_active_dataset_for_customer(customer["id"])
    return jsonify({"ok": True, "active_dataset": _public_dataset(active)})


@bp.patch("/datasets/<int:dataset_id>")
@_api_require_customer
def rename_customer_dataset(dataset_id):
    customer = get_current_customer()
    new_name = str(_json_body().get("name") or "").strip()
    if not new_name:
        return jsonify({"error": translate("workspace.err_rename_empty")}), 400
    if not database_models.rename_dataset(dataset_id, new_name, owner_id=customer["id"]):
        return jsonify({"error": "Dataset not found."}), 404
    invalidate_dataset_cache(owner_id=customer["id"], dataset_id=dataset_id)
    fresh = database_models.get_dataset(dataset_id, owner_id=customer["id"], require_owner=True)
    return jsonify({"ok": True, "dataset": _public_dataset(fresh)})


@bp.delete("/datasets/<int:dataset_id>")
@_api_require_customer
def delete_customer_dataset(dataset_id):
    customer = get_current_customer()
    dataset = database_models.delete_dataset(dataset_id, owner_id=customer["id"])
    if dataset is None:
        return jsonify({"error": "Dataset not found."}), 404
    invalidate_dataset_cache(owner_id=customer["id"], dataset_id=dataset_id)
    if session.get("active_dataset_id") == dataset_id:
        session.pop("active_dataset_id", None)
    _remove_files(dataset)
    return jsonify({"ok": True})


@bp.get("/datasets/<int:dataset_id>/download/<fmt>")
@_api_require_customer
def download_cleaned_dataset(dataset_id, fmt):
    if fmt not in ("csv", "excel"):
        fmt = "csv"
    customer = get_current_customer()
    dataset = database_models.get_dataset(dataset_id, owner_id=customer["id"], require_owner=True)
    if dataset is None or not dataset.get("processed_filename"):
        return jsonify({"error": "Cleaned dataset not found."}), 404
    base_dir = _folder("PROCESSED_FOLDER").resolve()
    path = (base_dir / dataset["processed_filename"]).resolve()
    if path.parent != base_dir or not path.exists():
        return jsonify({"error": "Cleaned file unavailable."}), 404
    df = load_processed(path)
    stem = Path(dataset["original_filename"]).stem or "dataset"
    if fmt == "excel":
        buf = dataframe_to_excel_bytes(df, sheet_name="Cleaned Sales")
        return send_file(buf, as_attachment=True, download_name=f"{stem}_cleaned.xlsx",
                         mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    buf = dataframe_to_csv_bytes(df)
    return send_file(buf, as_attachment=True, download_name=f"{stem}_cleaned.csv",
                     mimetype="text/csv; charset=utf-8")


# ---------- Dashboard & Analytics ----------

@bp.get("/dashboard")
@_api_require_customer
def api_dashboard():
    dataset, df = get_active_data()
    if df is None:
        return _no_dataset_response()
    filters = parse_filters(request.args)
    filtered = apply_filters(df, **filters)
    options = filter_options(df)
    if filtered.empty:
        return jsonify({
            "needs_dataset": False,
            "has_rows": False,
            "dataset": _public_dataset(dataset),
            "filters": filters,
            "options": _json_safe(options),
            "kpis": None,
            "charts": {},
        })
    kpis = compute_kpis(filtered)
    monthly = _series_points(revenue_by_period(filtered, "M"), "%Y-%m")
    products = _series_points(top_items(filtered, "product", 8)) if "product" in filtered else []
    categories = _series_points(top_items(filtered, "category", 8)) if "category" in filtered else []
    weekday = _series_points(weekday_revenue(filtered))
    return jsonify({
        "needs_dataset": False,
        "has_rows": True,
        "dataset": _public_dataset(dataset),
        "filters": filters,
        "options": _json_safe(options),
        "kpis": _json_safe(kpis),
        "charts": {
            "monthly": monthly,
            "products": products,
            "categories": categories,
            "weekday": weekday,
        },
    })


@bp.get("/analytics")
@_api_require_customer
def api_analytics():
    dataset, df = get_active_data()
    if df is None:
        return _no_dataset_response()
    filters = parse_filters(request.args)
    filtered = apply_filters(df, **filters)
    options = filter_options(df)
    notes = []
    if filtered.empty:
        return jsonify({
            "needs_dataset": False,
            "has_rows": False,
            "dataset": _public_dataset(dataset),
            "filters": filters,
            "options": _json_safe(options),
            "notes": notes,
            "charts": {},
        })

    charts_data = {
        "daily": _series_points(revenue_by_period(filtered, "D"), "%Y-%m-%d"),
        "weekly": _series_points(revenue_by_period(filtered, "W"), "%Y-%m-%d"),
        "monthly": _series_points(revenue_by_period(filtered, "M"), "%Y-%m"),
        "weekday": _series_points(weekday_revenue(filtered)),
        "distribution": _histogram_bins(transaction_values(filtered)),
    }
    if "quantity" in filtered:
        charts_data["best_selling"] = _series_points(top_items(filtered, "product", 10, "quantity"))
        charts_data["best_selling_metric"] = "quantity"
    elif "product" in filtered:
        charts_data["best_selling"] = _series_points(top_items(filtered, "product", 10))
        charts_data["best_selling_metric"] = "revenue"

    if "product" in filtered:
        charts_data["product_revenue"] = _series_points(top_items(filtered, "product", 10))
    else:
        notes.append(translate("analytics.note_no_product"))

    if "category" in filtered:
        charts_data["categories"] = _series_points(top_items(filtered, "category", 10))
    else:
        notes.append(translate("analytics.note_no_category"))

    orders = orders_per_customer(filtered)
    if len(orders):
        charts_data["customer_orders"] = _histogram_bins(orders)
    else:
        notes.append(translate("analytics.note_no_customer"))

    return jsonify({
        "needs_dataset": False,
        "has_rows": True,
        "dataset": _public_dataset(dataset),
        "filters": filters,
        "options": _json_safe(options),
        "kpis": _json_safe(compute_kpis(filtered)),
        "charts": charts_data,
        "notes": notes,
    })


@bp.get("/insights")
@_api_require_customer
def api_insights():
    dataset, df = get_active_data()
    if df is None:
        return _no_dataset_response()
    segmentation = None
    if "customer_id" in df:
        try:
            segmentation = run_segmentation(compute_rfm(df), DEFAULT_K)
        except DataError:
            segmentation = None
    raw_items = generate_insights(df, segmentation)
    items = []
    for item in raw_items:
        params = dict(item.get("text_params", {}))
        if params.get("segment_key"):
            params["segment"] = translate(params["segment_key"])
        items.append({
            "title": translate(item["title_key"]) if item.get("title_key") else item.get("title", ""),
            "text": translate(item["text_key"], **params) if item.get("text_key") else item.get("text", ""),
            "how": translate(item["how_key"], **item.get("how_params", {})) if item.get("how_key") else item.get("how", ""),
        })
    return jsonify({"needs_dataset": False, "dataset": _public_dataset(dataset), "items": _json_safe(items)})


# ---------- Customers (RFM + K-Means) ----------

@bp.get("/customers")
@_api_require_customer
def api_customers():
    dataset, df = get_active_data()
    if df is None:
        return _no_dataset_response()
    k = clamp_int(request.args.get("k"), DEFAULT_K, 2, MAX_K)
    try:
        rfm = compute_rfm(df)
        elbow = elbow_table(rfm)
        result = run_segmentation(rfm, k)
    except DataError as error:
        return jsonify({
            "needs_dataset": False,
            "problem": str(error),
            "k": k,
            "max_k": MAX_K,
        })

    overall = result["overall"]
    summary_rows = []
    for row in result["summary"].to_dict("records"):
        seg_name = translate(row["segment_key"]) if row.get("segment_key") else row["segment"]
        seg_display = f"{seg_name} {translate('segment.similar_suffix')}" if row.get("similar_profile") else seg_name
        row["display_segment"] = seg_display
        row["display_meaning"] = translate(row["meaning_key"]) if row.get("meaning_key") else row["meaning"]
        row["display_advice"] = translate(row["advice_key"]) if row.get("advice_key") else row["advice"]
        row["display_reason"] = translate(
            "customers.reason_template",
            recency=f"{row['avg_recency']:.0f}",
            all_recency=f"{overall['recency']:.0f}",
            frequency=f"{row['avg_frequency']:.1f}",
            all_frequency=f"{overall['frequency']:.1f}",
            monetary=format_money(row["avg_monetary"]),
            all_monetary=format_money(overall["monetary"]),
        )
        summary_rows.append(_json_safe(row))

    cust_df = result["customers"]
    scatter_cols = [c for c in ("customer_id", "cluster", "recency", "frequency", "monetary", "pca_1", "pca_2", "pc1", "pc2") if c in cust_df.columns]
    scatter_points = _json_safe(cust_df[scatter_cols].head(400).to_dict(orient="records"))

    return jsonify({
        "needs_dataset": False,
        "problem": None,
        "dataset": _public_dataset(dataset),
        "k": k,
        "max_k": MAX_K,
        "customer_count": len(rfm),
        "silhouette": _json_safe(result.get("silhouette")),
        "stability_ari": _json_safe(result.get("stability_ari")),
        "separation_band": _json_safe(result.get("separation_band")),
        "explained_variance": _json_safe(result.get("explained_variance")),
        "overall": _json_safe(overall),
        "summary": summary_rows,
        "elbow": _json_safe(elbow),
        "scatter": scatter_points,
        "rules": _json_safe(SEGMENT_RULES),
    })


# ---------- Forecasting ----------

@bp.get("/forecasting")
@_api_require_customer
def api_forecasting():
    dataset, df = get_active_data()
    if df is None:
        return _no_dataset_response()
    frequency = request.args.get("frequency", "weekly")
    if frequency not in FORECAST_SETTINGS:
        frequency = "weekly"
    horizon = clamp_int(
        request.args.get("horizon"),
        FORECAST_SETTINGS[frequency]["default_horizon"],
        1,
        FORECAST_SETTINGS[frequency]["max_horizon"],
    )
    result = forecast_sales(df, frequency, horizon)
    if result["status"] != "ok":
        return jsonify({
            "needs_dataset": False,
            "dataset": _public_dataset(dataset),
            "settings": _json_safe(FORECAST_SETTINGS),
            **_json_safe(result),
        })

    payload = {
        "needs_dataset": False,
        "dataset": _public_dataset(dataset),
        "status": "ok",
        "frequency": result["frequency"],
        "period_name": result["period_name"],
        "selected_model": result["selected_model"],
        "model_comparison": _json_safe(result["model_comparison"]),
        "history": _series_points(result["history"], "%Y-%m-%d"),
        "test_prediction": _series_points(result["test_prediction"], "%Y-%m-%d"),
        "forecast": _json_safe(result["forecast"]),
        "metrics": _json_safe(result["metrics"]),
        "baseline_metrics": _json_safe(result["baseline_metrics"]),
        "periods_total": result["periods_total"],
        "periods_train": result["periods_train"],
        "periods_test": result["periods_test"],
        "horizon": result["horizon"],
        "max_horizon": result["max_horizon"],
        "notes": result["notes"],
        "validation_method": result["validation_method"],
        "settings": _json_safe(FORECAST_SETTINGS),
    }
    return jsonify(payload)


# ---------- Inventory, Profitability, Basket ----------

@bp.get("/inventory")
@_api_require_customer
def api_inventory():
    dataset, df = get_active_data()
    if dataset is None or df is None:
        return _no_dataset_response()
    use_custom = "threshold" in request.args and request.args.get("threshold", "").strip() != ""
    threshold = clamp_int(request.args.get("threshold"), 15, 1, 1000)
    target_days = clamp_int(request.args.get("target_days"), 30, 7, 180)
    inv_df, inv_source, inv_warnings = _resolve_inventory_for_dataset(dataset, df)
    result = analyze_inventory(
        df,
        low_stock_threshold=threshold,
        target_days=target_days,
        inventory_df=inv_df,
        inventory_source=inv_source,
        use_custom_threshold=use_custom,
    )
    if inv_warnings and result.get("status") == "ok":
        result["warnings"] = list(inv_warnings) + list(result.get("warnings", []))
    return jsonify({
        "needs_dataset": False,
        "dataset": _public_dataset(dataset),
        "threshold": threshold,
        "target_days": target_days,
        "result": _json_safe(result),
    })


@bp.post("/inventory/upload")
@_api_require_customer
def api_inventory_upload():
    dataset, _df = get_active_data()
    if not dataset:
        return jsonify({"error": "Upload or activate a sales dataset first."}), 400
    file = request.files.get("inventory_file")
    if file is None or not file.filename:
        return jsonify({"error": translate("flash.inventory_choose_file")}), 400
    if not is_allowed_extension(file.filename, current_app.config["ALLOWED_EXTENSIONS"]):
        return jsonify({"error": translate("flash.only_csv_xlsx")}), 400

    extension = get_extension(file.filename)
    stored_name = new_stored_name(extension)
    upload_folder = Path(current_app.config["UPLOAD_FOLDER"])
    upload_folder.mkdir(parents=True, exist_ok=True)
    path = upload_folder / stored_name
    file.save(path)

    try:
        validate_saved_file(path, extension)
    except DataError as error:
        path.unlink(missing_ok=True)
        return jsonify({"error": str(error)}), 422

    inv_df, inv_warnings = load_inventory_file(path)
    if inv_df is None:
        path.unlink(missing_ok=True)
        return jsonify({"error": inv_warnings[0] if inv_warnings else "Invalid inventory file."}), 422

    setting_key = _inventory_setting_key(dataset["id"], dataset.get("owner_id"))
    old_name = database_models.get_setting(setting_key)
    if old_name and old_name != stored_name:
        (upload_folder / old_name).unlink(missing_ok=True)
    database_models.set_setting(setting_key, stored_name)
    if dataset.get("owner_id") is not None:
        database_models.record_inventory_upload(
            customer_id=dataset["owner_id"],
            dataset_id=dataset["id"],
            original_filename=file.filename,
            stored_filename=stored_name,
            row_count=len(inv_df),
            validation_status="valid",
            metadata={"warnings": inv_warnings},
        )
    return jsonify({"ok": True, "row_count": len(inv_df), "warnings": inv_warnings})


@bp.get("/profitability")
@_api_require_customer
def api_profitability():
    dataset, df = get_active_data()
    if dataset is None or df is None:
        return _no_dataset_response()
    return jsonify({
        "needs_dataset": False,
        "dataset": _public_dataset(dataset),
        "result": _json_safe(analyze_profitability(df)),
    })


@bp.get("/basket")
@_api_require_customer
def api_basket():
    dataset, df = get_active_data()
    if dataset is None or df is None:
        return _no_dataset_response()
    try:
        min_support = max(0.005, min(0.5, float(request.args.get("min_support", "0.01"))))
    except ValueError:
        min_support = 0.01
    try:
        min_confidence = max(0.05, min(0.95, float(request.args.get("min_confidence", "0.15"))))
    except ValueError:
        min_confidence = 0.15
    return jsonify({
        "needs_dataset": False,
        "dataset": _public_dataset(dataset),
        "min_support": min_support,
        "min_confidence": min_confidence,
        "result": _json_safe(analyze_market_basket(df, min_support=min_support, min_confidence=min_confidence)),
    })


# ---------- Data Quality, Anomalies, Compare, Simulator, Market Reference ----------

@bp.get("/data-quality")
@_api_require_customer
def api_data_quality():
    customer = get_current_customer()
    dataset, df = get_active_data()
    if not dataset or df is None:
        return _no_dataset_response()
    report = analyze_data_quality(df, mapping=dataset.get("column_mapping"))
    database_models.update_dataset_quality(dataset["id"], customer["id"], report["score"], report)
    return jsonify({
        "needs_dataset": False,
        "dataset": _public_dataset(dataset),
        "report": _json_safe(report),
    })


@bp.get("/anomalies")
@_api_require_customer
def api_anomalies():
    dataset, df = get_active_data()
    if not dataset or df is None:
        return _no_dataset_response()
    sev = (request.args.get("severity") or "all").strip().lower()
    result = detect_anomalies(df, severity_filter=sev, limit=60)
    return jsonify({
        "needs_dataset": False,
        "dataset": _public_dataset(dataset),
        "severity": sev,
        "result": _json_safe(result),
    })


@bp.get("/compare")
@_api_require_customer
def api_compare():
    customer = get_current_customer()
    ready = [d for d in database_models.list_datasets(owner_id=customer["id"]) if d.get("status") == "ready"]
    ready_by_id = {d["id"]: d for d in ready}
    saved_a = customer.get("compare_dataset_a_id") or session.get("comparison_dataset_a_id")
    saved_b = customer.get("compare_dataset_b_id") or session.get("comparison_dataset_b_id")

    q_a_present = "dataset_a" in request.args
    q_b_present = "dataset_b" in request.args
    q_a = request.args.get("dataset_a", type=int)
    q_b = request.args.get("dataset_b", type=int)
    start = (request.args.get("start") or "").strip() or None
    end = (request.args.get("end") or "").strip() or None

    id_a = (q_a if q_a in ready_by_id else None) if q_a_present else (saved_a if saved_a in ready_by_id else None)
    id_b = (q_b if q_b in ready_by_id else None) if q_b_present else (saved_b if saved_b in ready_by_id else None)

    if q_a_present or q_b_present:
        database_models.save_customer_comparison(customer["id"], id_a, id_b)
        session["comparison_dataset_a_id"] = id_a
        session["comparison_dataset_b_id"] = id_b

    error_msg = None
    if id_a and id_b and id_a == id_b:
        error_msg = "You selected the same dataset twice. Please choose two different datasets."

    result = None
    if id_a and id_b and id_a != id_b:
        ds_a, df_a = get_dataset_dataframe(customer["id"], id_a)
        ds_b, df_b = get_dataset_dataframe(customer["id"], id_b)
        if ds_a is None or df_a is None or df_a.empty:
            error_msg = "Dataset A could not be loaded or has insufficient data."
        elif ds_b is None or df_b is None or df_b.empty:
            error_msg = "Dataset B could not be loaded or has insufficient data."
        else:
            result = compare_datasets(ds_a["original_filename"], df_a, ds_b["original_filename"], df_b, start=start, end=end)

    return jsonify({
        "datasets": [_public_dataset(d) for d in ready],
        "id_a": id_a,
        "id_b": id_b,
        "start": start or "",
        "end": end or "",
        "error": error_msg,
        "result": _json_safe(result),
    })


@bp.post("/compare/reset")
@_api_require_customer
def api_compare_reset():
    customer = get_current_customer()
    database_models.clear_customer_comparison(customer["id"])
    session.pop("comparison_dataset_a_id", None)
    session.pop("comparison_dataset_b_id", None)
    return jsonify({"ok": True})


@bp.get("/simulator")
@_api_require_customer
def api_simulator():
    dataset, df = get_active_data()
    if not dataset or df is None:
        return _no_dataset_response()

    def _f(name):
        try:
            return float(request.args.get(name, "0"))
        except ValueError:
            return 0.0

    result = run_simulation(
        df,
        price_pct=_f("price_pct"),
        volume_pct=_f("volume_pct"),
        cost_pct=_f("cost_pct"),
        demand_pct=_f("demand_pct"),
        customer_pct=_f("customer_pct"),
    )
    return jsonify({
        "needs_dataset": False,
        "dataset": _public_dataset(dataset),
        "result": _json_safe(result),
    })


@bp.get("/market-reference")
@_api_require_customer
def api_market_reference():
    customer = get_current_customer()
    _dataset, df = get_active_data()
    ref_info = load_market_reference_csv(_ref_csv_path(customer["id"]))
    comparison = compare_uploaded_prices_to_reference(df, ref_info)
    return jsonify({
        "ref_info": _json_safe(ref_info),
        "comparison": _json_safe(comparison),
    })


@bp.post("/market-reference/upload")
@_api_require_customer
def api_market_reference_upload():
    customer = get_current_customer()
    file = request.files.get("reference_file")
    if file is None or not file.filename or not file.filename.lower().endswith(".csv"):
        return jsonify({"error": "Please upload a valid .csv Ethiopian market-price reference file."}), 400
    dest = _ref_csv_path(customer["id"])
    dest.parent.mkdir(parents=True, exist_ok=True)
    file.save(dest)
    info = load_market_reference_csv(dest)
    if info.get("status") != "ok":
        dest.unlink(missing_ok=True)
        return jsonify({"error": info.get("warning") or "The reference CSV could not be read."}), 422
    return jsonify({"ok": True, "ref_info": _json_safe(info)})


# ---------- Notifications & Scheduler ----------

@bp.get("/notifications")
@_api_require_customer
def api_notifications():
    customer = get_current_customer()
    items = database_models.list_notifications(customer["id"], limit=60)
    unread = database_models.count_unread_notifications(customer["id"])
    return jsonify({"items": _json_safe(items), "unread_count": int(unread)})


@bp.post("/notifications/<int:notification_id>/read")
@_api_require_customer
def api_notification_read(notification_id):
    customer = get_current_customer()
    database_models.mark_notification_read(customer["id"], notification_id)
    return jsonify({"ok": True})


@bp.post("/notifications/read-all")
@_api_require_customer
def api_notifications_read_all():
    customer = get_current_customer()
    database_models.mark_all_notifications_read(customer["id"])
    return jsonify({"ok": True})


@bp.delete("/notifications/<int:notification_id>")
@_api_require_customer
def api_notification_delete(notification_id):
    customer = get_current_customer()
    database_models.delete_notification(customer["id"], notification_id)
    return jsonify({"ok": True})


@bp.get("/scheduler")
@_api_require_customer
def api_scheduler_list():
    customer = get_current_customer()
    schedules = database_models.list_report_schedules(customer["id"])
    datasets = [_public_dataset(d) for d in database_models.list_datasets(owner_id=customer["id"]) if d.get("status") == "ready"]
    reports = database_models.list_reports(customer["id"], limit=20)
    return jsonify({
        "schedules": _json_safe(schedules),
        "datasets": datasets,
        "reports": _json_safe(reports),
        "export_types": list(EXPORT_TYPES.keys()) if isinstance(EXPORT_TYPES, dict) else list(EXPORT_TYPES),
    })


@bp.post("/scheduler")
@_api_require_customer
def api_scheduler_create():
    customer = get_current_customer()
    data = _json_body()
    rtype = str(data.get("report_type") or "summary")
    if rtype not in EXPORT_TYPES:
        rtype = "summary"
    fmt = str(data.get("format") or "pdf")
    if fmt not in ("csv", "excel", "pdf"):
        fmt = "pdf"
    freq = str(data.get("frequency") or "weekly")
    if freq not in ("daily", "weekly", "monthly"):
        freq = "weekly"
    run_time = str(data.get("run_time") or "08:00")
    dataset_id = data.get("dataset_id")
    dataset_id = int(dataset_id) if dataset_id not in (None, "", 0, "0") else None
    next_run = compute_next_run(freq, run_time)
    database_models.create_report_schedule(customer["id"], dataset_id, rtype, fmt, freq, run_time, next_run)
    return jsonify({"ok": True, "next_run": _json_safe(next_run)}), 201


@bp.post("/scheduler/<int:schedule_id>/toggle")
@_api_require_customer
def api_scheduler_toggle(schedule_id):
    customer = get_current_customer()
    status = database_models.toggle_report_schedule(customer["id"], schedule_id)
    if not status:
        return jsonify({"error": "Schedule not found."}), 404
    return jsonify({"ok": True, "status": status})


@bp.post("/scheduler/<int:schedule_id>/run")
@_api_require_customer
def api_scheduler_run(schedule_id):
    customer = get_current_customer()
    ok, msg = run_schedule_now(customer["id"], schedule_id, Path(current_app.config["DATABASE_PATH"]).parent)
    if not ok:
        return jsonify({"error": msg}), 400
    return jsonify({"ok": True, "message": msg})


@bp.delete("/scheduler/<int:schedule_id>")
@_api_require_customer
def api_scheduler_delete(schedule_id):
    customer = get_current_customer()
    database_models.delete_report_schedule(customer["id"], schedule_id)
    return jsonify({"ok": True})


# ---------- Exports & Reports ----------

@bp.get("/exports")
@_api_require_customer
def api_exports():
    customer = get_current_customer()
    dataset, df = get_active_data()
    if not dataset or df is None:
        return _no_dataset_response()
    availability = get_export_availability(df)
    reports = database_models.list_reports(customer["id"], limit=20)
    return jsonify({
        "needs_dataset": False,
        "dataset": _public_dataset(dataset),
        "export_groups": [
            {
                "title": group_title,
                "items": [{"key": key, "title": title, "description": desc} for key, title, desc in items],
            }
            for group_title, items in EXPORT_GROUPS
        ],
        "availability": _json_safe(availability),
        "reports": _json_safe(reports),
    })


@bp.get("/exports/download/<report_type>/<fmt>")
@_api_require_customer
def api_export_download(report_type, fmt):
    if report_type not in EXPORT_TYPES:
        report_type = "summary"
    if fmt not in ("csv", "excel", "pdf"):
        fmt = "csv"
    customer = get_current_customer()
    dataset, df = get_active_data()
    if not dataset or df is None:
        return jsonify({"error": "No active dataset available."}), 400
    buf, mime, dl_name = generate_export_bytes(
        report_type,
        fmt,
        df,
        dataset_name=dataset["original_filename"],
        quality_score=dataset.get("quality_score"),
        business_name=customer.get("business_name") or "MarketMind Business",
        currency=customer.get("preferred_currency") or "ETB",
        calendar=customer.get("preferred_calendar") or "GC",
    )
    database_models.record_report(customer["id"], dataset["id"], report_type, fmt, dl_name)
    return send_file(buf, as_attachment=True, download_name=dl_name, mimetype=mime)


@bp.get("/reports/export/<fmt>")
@_api_require_customer
def api_bi_report_export(fmt):
    dataset, df = get_active_data()
    if not dataset or df is None:
        return jsonify({"error": "No active dataset available."}), 400
    if fmt not in ("excel", "pdf"):
        return jsonify({"error": "Unsupported report format. Use 'excel' or 'pdf'."}), 400
    return _bi_export_report(fmt)
