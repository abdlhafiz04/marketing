# Administrator Guide — MarketMind DuoFace 21

## Shared Administrator Identity
MarketMind uses **one** shared administrator account (`yehya1hamza1@gmail.com`) for Yehya Oumer and Hamza Nasir. The application does not create separate administrator accounts.

## Automatic First-Run Initialization
- On first startup with an empty `admin_accounts` table, MarketMind automatically creates the shared administrator account in SQLite.
- No terminal commands, manual database edits, `.env` file, or random password text file are required for local setup.
- Only a **salted PBKDF2-SHA256 bootstrap hash** (`DEFAULT_ADMIN_PASSWORD_HASH`, 600,000 iterations) is stored in `config.py`. Plaintext administrator passwords are never stored in source code, SQLite, logs, or documentation.
- If you explicitly set `ADMIN_EMAIL`, `ADMIN_PASSWORD_HASH`, or `ADMIN_PASSWORD` in environment variables (or `.env`) before first launch, those overrides are honored in the following priority order:
  1. `ADMIN_PASSWORD_HASH` (pre-hashed)
  2. `ADMIN_PASSWORD` (hashed via Werkzeug before storage)
  3. `DEFAULT_ADMIN_PASSWORD_HASH` from `config.py`

## Safe Migration from DuoFace 19
- When upgrading from a DuoFace 19 database that still contains an untouched auto-generated account (`admin@marketmind.local` with `password_changed_at IS NULL` and `last_login_at IS NULL` as the only admin row), MarketMind migrates that single row once to the configured shared administrator identity and removes any stale `instance/ADMIN_INITIAL_ACCESS.txt` file.
- All existing customer accounts, datasets, reports, and historical records are preserved untouched.
- If an existing administrator has already logged in or changed the password, it is **never** overwritten.

## Password Persistence Across Restarts
- Changing the administrator password from the Admin Dashboard updates `password_hash` and `password_changed_at` in SQLite and increments `session_version` (invalidating older sessions).
- On every subsequent restart, `_seed_default_admin()` sees the existing administrator record and leaves it completely unchanged—your updated password always persists.

## Administrator Login, Security & Separation
- Sign in at **`/admin/login`** (separate from the customer login route).
- Every administrator route enforces `@require_admin` server-side authorization and checks `session_version` against SQLite.
- Email comparison uses `secrets.compare_digest()`, and password verification uses Werkzeug `check_password_hash()`.
- Per-IP failed login attempts are rate-limited (`ADMIN_MAX_LOGIN_ATTEMPTS` within `ADMIN_LOCKOUT_SECONDS`, using `request.remote_addr` by default; `X-Forwarded-For` is ignored unless `TRUST_PROXY_HEADERS` is enabled).
- CSRF protection applies to state-changing POST routes, with `HttpOnly` and `SameSite=Lax` session cookies (`SESSION_COOKIE_SECURE=1` recommended behind HTTPS).
- Customer registration reserves the administrator email via `is_admin_email()`, and strict `owner_id` isolation prevents customers from accessing other customers' private datasets or administrator tools.

## Account Recovery & Backup
- **Routine password change:** Sign in to the Admin Dashboard and update the password directly.
- **Locked out after repeated attempts:** Wait for the lockout window (`ADMIN_LOCKOUT_SECONDS`, default `300` seconds) to expire, or restart the server if running locally.
- **Database backup & restore:** Use the Admin Portal (`/admin`) to download SQLite backups or restore a verified backup file safely.
- **Emergency administrator reset (local operator only):** Because the app never resets an existing administrator password automatically on restart, an operator with direct server access must stop MarketMind, back up `instance/marketmind.db`, update `password_hash` in `admin_accounts` using a Werkzeug-generated hash (and increment `session_version`), and restart the app.
