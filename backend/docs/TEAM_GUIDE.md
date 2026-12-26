# MarketMind — Team & Administrator Guide

Project authors: **Yehya Oumer** and **Hamza Nasir**  
Release: `MarketMind_Duo_face2.zip`

## Administrator Access
MarketMind uses **one shared administrator identity** configured strictly through environment variables (never hardcoded in source files):
- `ADMIN_EMAIL` (or `ADMIN_USERNAME`)
- `ADMIN_PASSWORD_HASH` (generate with `python -c "from werkzeug.security import generate_password_hash; print(generate_password_hash('YOUR_STRONG_PASSWORD'))"`)
- `SESSION_COOKIE_SECURE` (`false` for local HTTP, `true` in HTTPS production)
- `ADMIN_SESSION_TIMEOUT_MINUTES` (default `30`)
- `CUSTOMER_SESSION_TIMEOUT_MINUTES` (default `60`)

Sign in through the discreet **Administrator Access** link (`/admin/login`). The admin dashboard provides:
- System overview, Python version, CSRF/cookie status, and `/health` / `/admin/diagnostics`.
- Application log viewer (`/admin/logs`, tailing `instance/marketmind.log`).
- Internal sample-data loading (`/admin/sample/load`) and reset (`/admin/sample/reset`) without affecting customer datasets.
- Read-only Customer Accounts table (never exposes plaintext passwords or recovery codes).
- Audited **Issue Recovery Code** action (`POST /admin/customers/<id>/recovery-reset`) for locked-out customers.

## Windows Setup & Execution
```bat
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
set ADMIN_EMAIL=admin@marketmind.local
set ADMIN_PASSWORD_HASH=<paste-werkzeug-hash>
python runall.py --check
python runall.py
```

## Testing
```bat
pytest
```
Key test modules:
- `tests/test_cleaning.py` — refund-aware cleaning and day-first date parsing
- `tests/test_final_qa.py` — inventory, BI exports, and QA checks
- `tests/test_admin_and_separation.py` — admin auth and sample-data separation
- `tests/test_duo_face.py` — dual-identity accounts and cross-customer isolation
- `tests/test_duo_face2.py` — internal recovery-code generation, rotation, session invalidation, rename, and admin-assisted recovery

## Phase 3 Final (`MarketMind_Duo_Phase3_FINAL.zip`)

- **Database Schema v3 (7 SQLite tables)**: `database_schema_versions`, `customers` (with `account_status`, `recovery_code_hash`, `session_version`), `datasets`, `inventory_uploads`, `report_history`, `app_settings`, `admin_activity_logs`.
- **Foreign Keys & Indexes**: `PRAGMA foreign_keys = ON` on every connection plus 5 targeted indexes.
- **SQLite Backup & Restoration**: Admin-only consistent `.backup()` API (`POST /admin/database/backup`, `GET /admin/database/backup/<filename>`, `POST /admin/database/restore`) with integrity validation and automatic safety backup before restore.
- **Recovery Code Privacy**: Plaintext recovery codes are stored only in an expiring server-side one-time nonce store (`app/utils/auth.py`), never in the Flask cookie session, database, or logs.
- **Proxy Header Hardening**: Rate limiting uses `request.remote_addr` by default; `X-Forwarded-For` is ignored unless `TRUST_PROXY_HEADERS=true`.
