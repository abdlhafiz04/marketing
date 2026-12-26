"""Application settings.

All values can be changed with environment variables (see .env.example).
No secret, admin password, or customer credential is written in the source code.
"""
from datetime import timedelta
import os
import secrets
from pathlib import Path

try:
    from dotenv import load_dotenv

    load_dotenv()  # read the .env file if it exists
except ImportError:  # python-dotenv is optional
    pass

BASE_DIR = Path(__file__).resolve().parent
INSTANCE_DIR = BASE_DIR / "instance"


class Config:
    # If SECRET_KEY is not set, a random key is made at start-up.
    # Sessions will reset when the app restarts. Set a fixed key in .env for real use.
    SECRET_KEY = os.environ.get("SECRET_KEY") or secrets.token_hex(32)

    # Session cookie hardening
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = os.environ.get("SESSION_COOKIE_SECURE", "0").lower() in ("1", "true", "yes")

    # Shared administrator identity (ONE shared account for Yehya Oumer and Hamza Nasir).
    # Only the salted PBKDF2-SHA256 bootstrap hash is stored here — never a plaintext password.
    # Environment variables (ADMIN_EMAIL / ADMIN_PASSWORD / ADMIN_PASSWORD_HASH) override defaults.
    DEFAULT_ADMIN_EMAIL = "yehya1hamza1@gmail.com"
    DEFAULT_ADMIN_PASSWORD_HASH = (
        "pbkdf2:sha256:600000$30a36ea1e262da5b7e8338db0f9cd6e6$"
        "b631e6e16f1448bed2b76f4ee2bd1ae18d6e503ec70773f7bdbf24abcd31a1a0"
    )
    ADMIN_EMAIL = (
        os.environ.get("ADMIN_EMAIL")
        or os.environ.get("ADMIN_USERNAME")
        or DEFAULT_ADMIN_EMAIL
    ).strip().lower()
    ADMIN_USERNAME = ADMIN_EMAIL  # backward-compatible alias
    ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "")  # optional env override; never hardcoded plaintext
    ADMIN_PASSWORD_HASH = os.environ.get("ADMIN_PASSWORD_HASH", "").strip()
    ADMIN_SESSION_TIMEOUT_MINUTES = int(os.environ.get("ADMIN_SESSION_TIMEOUT_MINUTES", "30"))
    CUSTOMER_SESSION_TIMEOUT_MINUTES = int(os.environ.get("CUSTOMER_SESSION_TIMEOUT_MINUTES", "60"))
    ADMIN_MAX_LOGIN_ATTEMPTS = int(os.environ.get("ADMIN_MAX_LOGIN_ATTEMPTS", "5"))
    ADMIN_LOCKOUT_SECONDS = int(os.environ.get("ADMIN_LOCKOUT_SECONDS", "300"))
    PERMANENT_SESSION_LIFETIME = timedelta(minutes=max(ADMIN_SESSION_TIMEOUT_MINUTES, CUSTOMER_SESSION_TIMEOUT_MINUTES))

    # Ethiopian-first defaults (configurable per customer in Settings/Account)
    DEFAULT_CURRENCY = os.environ.get("DEFAULT_CURRENCY", "ETB").upper()
    DEFAULT_CALENDAR = os.environ.get("DEFAULT_CALENDAR", "GC").upper()
    DEFAULT_TIMEZONE = os.environ.get("DEFAULT_TIMEZONE", "Africa/Addis_Ababa")
    DEFAULT_LOCATION = os.environ.get("DEFAULT_LOCATION", "Addis Ababa, Ethiopia")
    THEME_LOCKED = "dark"  # Dark mode only

    # Optional explicit path to the Tesseract OCR executable (useful on Windows 10/11)
    TESSERACT_CMD = os.environ.get("TESSERACT_CMD", "").strip()

    # Upload rules (expanded for Ethiopian Production Readiness)
    MAX_UPLOAD_MB = int(os.environ.get("MAX_UPLOAD_MB", "15"))
    MAX_CONTENT_LENGTH = MAX_UPLOAD_MB * 1024 * 1024
    ALLOWED_EXTENSIONS = {
        "csv", "xlsx", "xls", "txt", "json", "pdf",
        "png", "jpg", "jpeg", "webp", "bmp", "tiff",
    }

    # Where files and the database are stored
    UPLOAD_FOLDER = Path(os.environ.get("UPLOAD_FOLDER", INSTANCE_DIR / "uploads"))
    PROCESSED_FOLDER = Path(os.environ.get("PROCESSED_FOLDER", INSTANCE_DIR / "processed"))
    DATABASE_PATH = Path(os.environ.get("DATABASE_PATH", INSTANCE_DIR / "marketmind.db"))
    SAMPLE_DATA_PATH = BASE_DIR / "data" / "sample_data.csv"
    SAMPLE_ETHIOPIA_DATA_PATH = BASE_DIR / "data" / "sample_ethiopia_supermarket.csv"
    SAMPLE_INVENTORY_PATH = BASE_DIR / "data" / "sample_inventory.csv"

    # Cleaning rule: stop if one step would remove more than this share of rows
    MAX_REMOVED_PERCENT = float(os.environ.get("MAX_REMOVED_PERCENT", "20"))

    # Protection for forms (turn off only in tests)
    CSRF_ENABLED = True

    # Allowed origins for the Vite frontend API client (comma-separated)
    CORS_ORIGINS = [
        origin.strip()
        for origin in os.environ.get(
            "CORS_ORIGINS",
            "http://localhost:5173,http://127.0.0.1:5173,http://localhost:4173,http://127.0.0.1:4173",
        ).split(",")
        if origin.strip()
    ]
