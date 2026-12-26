# MarketMind — System Architecture

Project authors: **Yehya Oumer** and **Hamza Nasir**  
Release: `MarketMind_Duo_face2.zip`

## Dual-Portal Architecture
MarketMind is a single Flask application serving two strictly separated interfaces under one permanent MarketMind/YH brand identity (`app/utils/brand.py`, `DEFAULT_LOGO = "yh_growth"`):

1. **Customer Portal (`auth_bp`, `main_bp`, `upload_bp`, `analytics_bp`, `customers_bp`, `forecast_bp`, `bi_bp`)**
   - Unauthenticated visitors at `/` see only the welcome page with **Create Account** (`/register`) and **Sign In** (`/login`) — no sample data, no fake analytics, no admin controls.
   - Authenticated customers get a persistent personal workspace (`/workspace`), account settings (`/account`), dataset upload/mapping/rename/delete, separate inventory CSV upload (`/inventory/upload`), analytics, RFM+K-Means segmentation, forecasting, profitability, market basket, and Excel/PDF exports.
   - Every customer route is protected by `@require_customer` and verifies `owner_id == customer["id"]`.

2. **Administrator Portal (`admin_bp`, prefix `/admin`)**
   - One shared administrator identity configured via `ADMIN_EMAIL` (or `ADMIN_USERNAME`) and `ADMIN_PASSWORD_HASH`.
   - Every route enforces `@require_admin`, rate limiting, CSRF rotation, and `ADMIN_SESSION_TIMEOUT_MINUTES`.
   - Includes system health, diagnostics JSON, `instance/marketmind.log` viewer, internal sample dataset loading/reset (`/admin/sample/load`, `/admin/sample/reset`), read-only customer account summary (never exposing password hashes or recovery codes), and audited admin-assisted recovery code issuance (`POST /admin/customers/<id>/recovery-reset`).

## Authentication & Internal Recovery-Code System
- Passwords hashed with Werkzeug (`generate_password_hash` / `check_password_hash`).
- Session regeneration via `session.clear()` on login/registration, preserving language preference.
- `session_version` column invalidates prior sessions upon password recovery or admin-assisted reset.
- Recovery codes are 20 unambiguous characters (`XXXX-XXXX-XXXX-XXXX-XXXX`) generated with Python `secrets`, hashed with Werkzeug before storage, displayed **once** at `/recovery-code` (with Copy, Download `.txt`, and Print buttons), and rotated on every reset. Zero external email/SMS/API services required.
- Cookies enforce `SESSION_COOKIE_HTTPONLY = True`, `SESSION_COOKIE_SAMESITE = "Lax"`, and env-controlled `SESSION_COOKIE_SECURE` (default `False` for local HTTP).

## Core Modules
- `app/routes/bi_routes.py` — inventory, profitability, market basket, and report exports (`report_type` allowlist: `summary`, `sales`, `inventory`, `customers`, `forecast`, `profitability`; warnings logged to `instance/marketmind.log`).
- `app/services/inventory_analyzer.py` — product-level stock tracking, velocity, days to stockout, reorder suggestions. Never applies `sample_inventory.csv` to customer uploads.
- `app/services/profitability_analyzer.py` — revenue, COGS, gross profit, and margin when unit cost is present.
- `app/services/market_basket.py` — Apriori association rules (support, confidence, lift).
- `app/services/report_exporter.py` — localized Excel (`.xlsx`) and PDF (`.pdf`) exports.
- `app/utils/brand.py` — permanent official YH logo configuration (customer `/branding` selection removed).
- `app/i18n/` — synchronized 4-language support (`en`, `am`, `ar` RTL, `om`), 522 identical keys, zero duplicates.
- `runall.py` — local launcher and `--check` diagnostic runner.
- `GET /health` — lightweight JSON health check probing SQLite connectivity.

## Phase 3 Final (`MarketMind_Duo_Phase3_FINAL.zip`)

- **Database Schema v3 (7 SQLite tables)**: `database_schema_versions`, `customers` (with `account_status`, `recovery_code_hash`, `session_version`), `datasets`, `inventory_uploads`, `report_history`, `app_settings`, `admin_activity_logs`.
- **Foreign Keys & Indexes**: `PRAGMA foreign_keys = ON` on every connection plus 5 targeted indexes.
- **SQLite Backup & Restoration**: Admin-only consistent `.backup()` API (`POST /admin/database/backup`, `GET /admin/database/backup/<filename>`, `POST /admin/database/restore`) with integrity validation and automatic safety backup before restore.
- **Recovery Code Privacy**: Plaintext recovery codes are stored only in an expiring server-side one-time nonce store (`app/utils/auth.py`), never in the Flask cookie session, database, or logs.
- **Proxy Header Hardening**: Rate limiting uses `request.remote_addr` by default; `X-Forwarded-For` is ignored unless `TRUST_PROXY_HEADERS=true`.
