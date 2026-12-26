"""MarketMind DuoFace 7 (Ethiopian Production Readiness) application factory.

create_app() builds the Flask app: settings, logging, database (Schema v5 + safe migrations),
customer account & protected admin routes, dark-mode-only blue UI, ETB-first currency,
EC/GC calendar filters, multi-format upload, notifications badge, i18n, and error pages.
"""
import logging
import secrets
from pathlib import Path

from flask import Flask, abort, jsonify, make_response, render_template, request, session

from app.i18n import SUPPORTED_LANGUAGES, get_direction, get_language, translate
from app.models import database_models
from app.services.dataset_service import get_active_dataset_for_customer
from app.utils.auth import get_current_customer
from app.utils.brand import DEFAULT_LOGO, get_logo
from app.utils.currency import (
    DEFAULT_CURRENCY,
    DEFAULT_LOCATION,
    DEFAULT_TIMEZONE,
    SUPPORTED_CURRENCIES,
    format_currency,
    normalize_currency_code,
)
from app.utils.errors import DataError
from app.utils.ethiopian_calendar import format_display_date, format_ec_date
from app.utils.helpers import format_number
from config import Config


def _configure_logging(app):
    """Write structured logs to instance/marketmind.log without breaking console output."""
    log_path = Path(app.config["DATABASE_PATH"]).parent / "marketmind.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    if not any(isinstance(h, logging.FileHandler) for h in app.logger.handlers):
        handler = logging.FileHandler(log_path, encoding="utf-8")
        handler.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s"))
        handler.setLevel(logging.INFO)
        app.logger.addHandler(handler)
    app.logger.setLevel(logging.INFO)


def _resolve_theme(_customer=None):
    """Dark mode only."""
    return "dark"


def _resolve_currency(customer=None):
    code = (
        session.get("currency")
        or (customer.get("preferred_currency") if customer else None)
        or DEFAULT_CURRENCY
    )
    return normalize_currency_code(code)


def _resolve_calendar(customer=None):
    cal = (
        session.get("calendar")
        or (customer.get("preferred_calendar") if customer else None)
        or "GC"
    )
    return "EC" if str(cal).upper() == "EC" else "GC"


def create_app(config_overrides=None):
    app = Flask(__name__, template_folder="../templates", static_folder="../static")
    app.config.from_object(Config)
    if config_overrides:
        app.config.update(config_overrides)

    for key in ("UPLOAD_FOLDER", "PROCESSED_FOLDER"):
        Path(app.config[key]).mkdir(parents=True, exist_ok=True)
    Path(app.config["DATABASE_PATH"]).parent.mkdir(parents=True, exist_ok=True)

    _configure_logging(app)
    database_models.init_db(app)
    app.teardown_appcontext(database_models.close_db)

    _register_blueprints(app)
    _register_security(app)
    _register_error_pages(app)

    def _money_filter(value, currency_code=None):
        code = currency_code or _resolve_currency(get_current_customer())
        return format_currency(value, code, include_code=True)

    def _display_date_filter(value, cal=None):
        target_cal = cal or _resolve_calendar(get_current_customer())
        return format_display_date(value, calendar=target_cal, lang=get_language())

    app.jinja_env.filters["money"] = _money_filter
    app.jinja_env.filters["num"] = format_number
    app.jinja_env.filters["ec_date"] = lambda v: format_ec_date(v, lang=get_language())
    app.jinja_env.filters["display_date"] = _display_date_filter

    @app.context_processor
    def inject_globals():
        lang = get_language()
        customer = get_current_customer()
        active_ds = get_active_dataset_for_customer(customer["id"]) if customer else None
        unread = database_models.count_unread_notifications(customer["id"]) if customer else 0
        currency = _resolve_currency(customer)
        calendar = _resolve_calendar(customer)
        location = (customer.get("business_location") if customer else None) or DEFAULT_LOCATION
        return {
            "current_customer": customer,
            "active_dataset": active_ds,
            "unread_notifications": unread,
            "current_theme": "dark",
            "current_currency": currency,
            "current_calendar": calendar,
            "current_timezone": DEFAULT_TIMEZONE,
            "current_location": location,
            "supported_currencies": SUPPORTED_CURRENCIES,
            "csrf_token": _csrf_token,
            "max_upload_mb": app.config["MAX_UPLOAD_MB"],
            "t": translate,
            "current_lang": lang,
            "text_dir": get_direction(lang),
            "languages": SUPPORTED_LANGUAGES,
            "brand_logo": get_logo(DEFAULT_LOGO),
        }

    return app


def _register_blueprints(app):
    from app.routes.admin_routes import bp as admin_bp
    from app.routes.analytics_routes import bp as analytics_bp
    from app.routes.api_routes import bp as api_bp
    from app.routes.auth_routes import bp as auth_bp
    from app.routes.bi_routes import bp as bi_bp
    from app.routes.customer_routes import bp as customer_bp
    from app.routes.duof5_routes import bp as duof5_bp
    from app.routes.forecast_routes import bp as forecast_bp
    from app.routes.main_routes import bp as main_bp
    from app.routes.upload_routes import bp as upload_bp

    for blueprint in (main_bp, auth_bp, upload_bp, analytics_bp, customer_bp, forecast_bp, bi_bp, duof5_bp, admin_bp, api_bp):
        app.register_blueprint(blueprint)


def _csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_hex(16)
    return session["csrf_token"]


def _is_allowed_origin(app, origin):
    if not origin:
        return False
    allowed = set(app.config.get("CORS_ORIGINS") or [])
    return origin in allowed or origin.rstrip("/") == request.host_url.rstrip("/")


def _register_security(app):
    @app.before_request
    def handle_api_preflight_and_csrf():
        if request.path.startswith("/api/"):
            origin = request.headers.get("Origin")
            if request.method == "OPTIONS":
                resp = make_response("", 204)
                if _is_allowed_origin(app, origin):
                    resp.headers["Access-Control-Allow-Origin"] = origin
                    resp.headers["Vary"] = "Origin"
                    resp.headers["Access-Control-Allow-Credentials"] = "true"
                    resp.headers["Access-Control-Allow-Headers"] = "Content-Type, X-CSRF-Token"
                    resp.headers["Access-Control-Allow-Methods"] = "GET, POST, PUT, PATCH, DELETE, OPTIONS"
                return resp
            if request.method in ("POST", "PUT", "PATCH", "DELETE") and origin and not _is_allowed_origin(app, origin):
                return jsonify({"error": "Cross-origin request blocked."}), 403
            return None

        if app.config["CSRF_ENABLED"] and request.method == "POST":
            sent = request.form.get("csrf_token", "")
            expected = session.get("csrf_token", "")
            if not sent or not expected or not secrets.compare_digest(sent, expected):
                abort(400)

    @app.after_request
    def add_security_headers(response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        if request.path.startswith("/api/"):
            origin = request.headers.get("Origin")
            if _is_allowed_origin(app, origin):
                response.headers["Access-Control-Allow-Origin"] = origin
                response.headers["Vary"] = "Origin"
                response.headers["Access-Control-Allow-Credentials"] = "true"
                response.headers["Access-Control-Allow-Headers"] = "Content-Type, X-CSRF-Token"
                response.headers["Access-Control-Allow-Methods"] = "GET, POST, PUT, PATCH, DELETE, OPTIONS"
        return response


def _register_error_pages(app):
    def show(title, message, status):
        if request.path.startswith("/api/"):
            return jsonify({"error": message, "title": title}), status
        return render_template("error.html", title=title, message=message), status

    @app.errorhandler(DataError)
    def data_error(error):
        return show(translate("error.data_title"), str(error), 422)

    @app.errorhandler(400)
    def bad_request(_error):
        return show(translate("error.400_title"), translate("error.400_msg"), 400)

    @app.errorhandler(404)
    def not_found(_error):
        return show(translate("error.404_title"), translate("error.404_msg"), 404)

    @app.errorhandler(413)
    def too_large(_error):
        limit = app.config["MAX_UPLOAD_MB"]
        return show(translate("error.413_title"), translate("error.413_msg", max_mb=limit), 413)

    @app.errorhandler(500)
    def server_error(error):
        app.logger.exception("Unexpected error: %s", error)
        return show(translate("error.500_title"), translate("error.500_msg"), 500)
