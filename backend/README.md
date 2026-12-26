# MarketMind DuoFace 8 — Final Audited Ethiopian Edition

MarketMind is a simple, dark-mode-only retail business intelligence platform designed for ordinary Ethiopian supermarket owners and employees.

## What Is Included in This Final Edition

- **Dark Mode Only (Comfortable Professional Blue Palette)**: Light and system themes have been removed across CSS, templates, charts, sessions, and database preferences. Pre-existing user preferences are safely migrated to `dark`.
- **Ethiopian Currency (`ETB` Default)**: Consistent `ETB` formatting across dashboards, filters, and reports. Configurable currency per account without silently mixing currencies or inventing exchange rates.
- **Genuine Ethiopian Calendar (`E.C.`) & Gregorian (`G.C.`) Support**: Exact JDN-based bidirectional converter (`app/utils/ethiopian_calendar.py`) handling all 13 months, **Pagume** (5 or 6 days), Ethiopian leap years (`year % 4 == 3`), and **Meskerem 1** New Year boundaries. Original uploaded dates are preserved alongside normalized analytics dates and `date_ec`.
- **Multi-Format Upload & Conversion (`app/services/file_converter.py`)**: Supports **CSV, XLSX, XLS, TXT, JSON, PDF tables (`pdfplumber`), and receipt/table images (Tesseract OCR via `pytesseract`)**. Originals are preserved; unreadable data is never fabricated.
- **Automatic Cleaning & Plain-Language "YOUR FILE IS READY" Report**: Automatically maps obvious columns (including Amharic/ETB synonyms), detects calendar and currency hints, preserves refunds, standardizes product casing, explains what changed, and lets users download their cleaned Excel/CSV file.
- **Honest Machine-Learning Validation**:
  - Forecasting (`sales_forecasting.py`): Chronological hold-out split + expanding-window time-series cross-validation (`tscv_mae`) + naive baseline comparison (MAE, RMSE, MAPE).
  - Customer grouping (`customer_segmentation.py`): Unsupervised K-Means on log-scaled RFM with Silhouette Score, Silhouette separation band, and Adjusted Rand Index cluster stability across 5 seeds. Never reports classification accuracy for clustering.
- **Critical Column Normalization Bug Fixes**: Fixed `total_amount` / `transaction_id` vs `revenue` / `invoice_id` mismatches in Export Center, Dataset Comparison, What-If Simulator, and Anomaly Detection so real uploaded datasets show accurate non-zero figures.
- **Professional Ethiopian Reports (`export_center.py`)**: CSV (UTF-8 BOM), Excel (`.xlsx`), and PDF reports include Business Name, Dataset Name, Reporting Period (G.C. & E.C.), Currency (`ETB`), Executive Summary, Findings, Problems Identified, Practical Recommendations, Analytical Limitations, and Generation Time (`Africa/Addis_Ababa`, `EAT`).
- **4-Language Localization (586 identical keys each)**: English (`en`), Amharic (`am`), Afaan Oromo (`om`), and Arabic (`ar` with RTL layout).
- **Authentic Data Research & Synthetic Practice Data**: See `data/ETHIOPIAN_DATA_SOURCES.md` for ESS CPI, WFP Ethiopia Food Prices (HDX), World Bank RTFP/RTFX (HDX), and FAOSTAT references. Clearly labelled synthetic datasets (`data/sample_ethiopia_supermarket.csv` and `data/sample_ethiopia_ec_dates.csv`) are kept separate from real uploads.

## Quick Start (Python 3.10+)

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
python runall.py --check
python runall.py
```

For image receipt OCR, install the **Tesseract OCR** system binary (`tesseract-ocr` on Linux/macOS or the official Windows installer) and ensure `tesseract` is on your `PATH`.

## Running Tests

```bash
pytest
```

See `data/ETHIOPIAN_DATA_SOURCES.md` for dataset documentation and `docs/USER_GUIDE.md` for plain-language usage instructions.

## Security Notes

- No hardcoded credentials, secrets, or real customer data are included.
- Every customer query, download, and report checks `owner_id`.
- Uploaded files are validated by both extension and magic bytes.

## Smart Upload & Market-Price Reference

- **Auto-Clean Fast Path**: Structured CSV/XLSX/XLS/TXT/JSON uploads with obvious columns and clear calendar/currency are cleaned automatically and open directly on the dashboard with the **YOUR FILE IS READY** banner and download links.
- **Human Verification for PDF/OCR**: PDF tables and receipt images always show extraction confidence, row-level validation warnings, and an editable preview before saving.
- **Ethiopian Market-Price Reference (`/market-reference`)**: Upload an official WFP Ethiopia Food Prices CSV from HDX to compare your store's selling prices against public regional averages in `ETB`, strictly separate from your POS transactions.

## Browser End-to-End Tests (Playwright)

```bash
pip install playwright
playwright install chromium
BASE_URL=http://127.0.0.1:5000 pytest tests/e2e_playwright/
```


## Final Validation & Data Accuracy Patch (MarketMind DuoFace 10)

### Key Corrections Completed
- **Honest Currency Detection (`app/services/data_cleaner.py`)**: Distinguishes between `currency_source="detected"` (explicitly in the file), `currency_source="selected_default"` (business account setting, with the explicit notice *"Currency not identified. We are using ETB because it is your selected business currency."*), and `currency_source="mixed"` (blocks automatic processing when multiple currencies appear; never invents FX rates).
- **Unit- & Confidence-Aware Market Reference (`app/services/ethiopian_market_ref.py`)**:
  - Product-name normalization stripping noise words and size tokens.
  - Size & unit extraction handling both sized strings (`5kg`, `500g`, `1L`, `500ml`, `12 pcs`) and bare reference CSV unit labels (`KG`, `L`, `G`, `ML`, `PCS`).
  - Rejects incompatible physical dimensions (e.g., mass `kg` vs. volume `L`) and weak matches below `MIN_MATCH_CONFIDENCE = 60`.
  - Regional filtering (`region`), date-period overlap warnings (with safe `pd.to_datetime` coercion), and explicit separation of `store_selling_price_etb`, `store_avg_etb` (per base unit), `ref_avg_etb`, and `historical_avg_etb`, plus source and reference date.
- **Automatic Upload Routing (`app/routes/upload_routes.py`)**: Verified `upload_file()` calls `_can_auto_process()` directly across CSV, XLSX, TXT, and JSON, while routing ambiguous columns, missing financial columns, mixed currencies, and all PDF/image OCR uploads to manual confirmation.
- **Independent Ethiopian Calendar Validation (`app/utils/ethiopian_calendar.py`)**: Validated 38/38 bidirectional conversions against independently verified dates (`Meskerem 1` / Enkutatash 2015–2020 E.C., `Pagume 5/6`, Ethiopian & Gregorian leap years, century years `1900`/`2000`/`2100`), plus 5/5 invalid date rejections.

### Verification Status (Offline Sandbox)
- **Passed**: `py_compile` (68 Python files, 0 errors), Jinja2 template parsing (35 templates, 0 errors), independent EC/GC calendar test (38/38 + 5/5 invalid dates), `ethiopian_market_ref.py` end-to-end unit/dimension/region/date-overlap test, `data_cleaner.py` no-currency & mixed-currency tests, `_can_auto_process()` matrix (10/10 scenarios), and corrupt `.xlsx` rejection.
- **Not Executed Here (Missing Offline Dependencies)**: Full Flask/SQLAlchemy integration tests (`pytest`), `scikit-learn` ML pipeline execution, and headless browser Playwright tests (`tests/e2e_playwright/test_marketmind_e2e.py`) require `flask`, `flask-sqlalchemy`, `flask-login`, `scikit-learn`, `pytest`, and `playwright`, which are not installed in this offline environment. Run them locally with:
  ```bash
  pip install -r requirements.txt
  pytest
  pytest tests/e2e_playwright/test_marketmind_e2e.py
  ```


## MarketMind DuoFace 11 — Reliability & Production Hardening

### Improvements Completed
- **Upload Failure Recovery (`app/routes/upload_routes.py`)**:
  - Profiles and evaluates `_can_auto_process()` *before* creating a database record to avoid orphan records.
  - Cleans up newly written processed CSVs if `mark_processed()` fails, and removes broken dataset records/files on unexpected failures.
  - Preserves original uploaded files when redirecting to manual review after a `DataError`, and prevents duplicate unprocessed dataset entries via session-scoped `pending_upload` tracking.
  - Adds strict path-traversal protection (`path.parent != base_dir`) on `download_cleaned()`.
- **EC/GC Workflow Consistency (`app/routes/upload_routes.py`)**:
  - Both automatic upload and manual `GET /mapping` respect high/medium-confidence detected calendars (`ec` or `gc`) without silently overriding them with an incompatible user preference.
  - Explicitly notifies the user whenever the file's detected calendar differs from their account preference.
- **Amharic & Spelling-Aware Market-Price Matching (`app/services/ethiopian_market_ref.py`)**:
  - Added Amharic commodity aliases (`ጤፍ`, `ስኳር`, `ዘይት`, `ዱቄት`, `ወተት`, `እንቁላል`, `በርበሬ`, etc.) and common English/Ethiopian spelling variants (`tef`, `berberi`, `sukar`, `zeit`, `kilo`, `litre`, `pkt`, `dozen`).
  - Caps confidence and sets `needs_unit_check=True`, `match_quality="uncertain"`, and `recommendation_allowed=False` when the store product is missing a unit or when reference dates do not overlap sales dates.
- **Regression Suite (`tests/test_duoface11_reliability.py`)**:
  - Added 6 targeted pure-Python regression tests covering Amharic/spelling matching, missing/incompatible units, outdated reference warnings, upload-route hardening contracts, independent EC/GC dates, and currency ambiguity.

### Data Transparency & Honest Verification Status
- Bundled supermarket sample CSVs (`data/sample_ethiopia_supermarket.csv`, `data/sample_ethiopia_ec_dates.csv`) are **synthetic practice data**, not real Ethiopian POS transactions.
- **Verified in Offline Sandbox**: `py_compile` (69 files, 0 errors), Jinja2 template parsing (35 templates, 0 errors), 4-language locale parity (`en`, `am`, `om`, `ar`: 586 keys each, 0 empty, Arabic RTL enabled), `tests/test_duoface11_reliability.py` (6/6 passed), EC sample dataset end-to-end clean (120/120 rows kept, `calendar_used=EC`, `currency_used=ETB`), and security contract checks.
- **Not Executed in Offline Sandbox**: Full `pytest`, Flask live-server integration tests, `scikit-learn` ML pipeline tests, and headless Playwright browser tests require `flask`, `flask-sqlalchemy`, `flask-login`, `scikit-learn`, `pytest`, and `playwright`, which are unavailable without outbound internet. Run locally with `pip install -r requirements.txt && pytest && pytest tests/e2e_playwright/test_marketmind_e2e.py`.


## MarketMind DuoFace 12 — Final Reliability, Testing & Usability Audit

### Stabilization Fixes Completed
- **Strict Invalid & Empty Upload Handling (`app/services/file_converter.py`)**:
  - `read_delimited_text()` now raises a user-friendly `DataError` when a CSV/TXT file has column headers but zero data rows (`df.empty`).
  - `read_excel_file()` now wraps corrupt/invalid `.xlsx` and `.xls` parse errors (including `BadZipFile`) into plain-language `DataError` messages and rejects empty workbooks.
- **Upload Failure Recovery & Isolation (`app/routes/upload_routes.py`)**:
  - Verified `_can_auto_process()` runs before `create_dataset()`, newly created processed CSVs are removed if `mark_processed()` fails, unexpected errors clean up orphan dataset records, `pending_upload` prevents duplicate unprocessed entries scoped by `owner_id`, and `download_cleaned()` enforces `path.parent != base_dir`.
- **Removed Features & Secrets Audit**:
  - Confirmed `AI Assistant`, `Business Health`, and `Customer CLV` are absent from navigation (`templates/base.html`).
  - Zero hardcoded API keys or private keys detected across `.py` source files.

### Actual Verification Results (Offline Sandbox)
- **Passed**:
  - `py_compile`: 69 Python files, 0 errors.
  - Jinja2 parse: 35 HTML templates, 0 errors.
  - Corrupt/empty/header-only file rejection: 7/7 raised user-friendly `DataError` (`empty.csv`, `corrupt.xlsx`, `corrupt.xls`, `corrupt.json`, `empty.json`, `empty.txt`, `header_only.csv`).
  - `tests/test_duoface11_reliability.py`: 6/6 passed.
  - Independent ETB arithmetic on synthetic sample data (`data/sample_ethiopia_supermarket.csv`): `1,800` rows, total revenue `ETB 1,017,768.79` matched raw sum.
  - Synthetic Ethiopian calendar sample (`data/sample_ethiopia_ec_dates.csv`): `120/120` rows kept, `calendar_used=EC`, `currency_used=ETB`.
  - 4-language locale parity (`en`, `am`, `om`, `ar`): 586 keys each, 0 empty, Arabic RTL enabled.
- **Not Executed (Missing Offline Dependencies)**:
  - Full `pytest` suite, live Flask/SQLAlchemy integration tests, `scikit-learn` ML pipeline tests, and headless Playwright browser tests require `flask`, `flask-sqlalchemy`, `flask-login`, `scikit-learn`, `pytest`, and `playwright`, which cannot be installed in this offline sandbox. Do not treat this build as production-verified until those tests are executed locally with `pip install -r requirements.txt && pytest && pytest tests/e2e_playwright/test_marketmind_e2e.py`.
- **Synthetic Data Disclosure**: Bundled supermarket CSV files are synthetic practice datasets, not real Ethiopian POS transactions.


## MarketMind DuoFace 13 — Final Stabilization & QA Release

### Summary of Changes (Current Release: DuoFace 13)
- **Restored Comfortable Light Theme + Dark Mode Toggle (`static/css/style.css`, `templates/base.html`, `static/js/dashboard.js`)**:
  - Added a soft-neutral, low-glare Light Mode (`html[data-theme="light"]`, background `#eef1f6`, card surface `#f7f8fb`, charcoal ink `#1b2434`) while preserving the existing Dark Mode.
  - Added a persistent topbar Light/Dark toggle (`localStorage.getItem('mm_theme')`) that works on desktop and mobile and survives navigation and restarts.
- **Startup Diagnostic Fix (`runall.py`)**:
  - Added `"pillow": "PIL"`, `"Pillow": "PIL"`, `"xlrd": "xlrd"`, `"pdfplumber": "pdfplumber"`, `"pytesseract": "pytesseract"`, and `"tzdata": "tzdata"` to `PACKAGE_IMPORT_MAP` so **100%** of packages in `requirements.txt` map to their real Python import names.
  - Verified `python3 runall.py --check` recognizes installed `Pillow` (`PIL`) and accurately reports only genuinely missing packages.
  - Updated launcher branding to **MarketMind DuoFace 13**.
- **Dataset Comparison & Reports & Downloads**:
  - Verified independent persistent Dataset A / B selection in `app/routes/duof5_routes.py` (`save_customer_comparison`, same-dataset rejection, deleted-dataset warning).
  - Verified `nav.export_center` uses plain-language naming without the confusing "Export Center" label.
- **Regression Suite**:
  - Added `tests/test_duoface13_qa.py` covering `runall.py` mappings, theme restoration, sidebar persistence, comparison independence, and export labels.

### Honest Test Status (Offline Sandbox)
- **Passed**: `py_compile` (70 `.py` files, 0 errors), Jinja2 parse (35 `.html` templates, 0 errors), `tests/test_duoface11_reliability.py` (6/6), `tests/test_duoface13_qa.py` (5/5), `python3 runall.py --check` (accurately recognized `Pillow`/`PIL` and reported 4 missing offline deps).
- **Not Executed**: Full `pytest`, live Flask/SQLAlchemy server, `scikit-learn` ML pipeline, and Playwright browser tests require `Flask`, `scikit-learn`, `arabic-reshaper`, `python-bidi`, `pytest`, and `playwright` in an environment with internet access (`pip install -r requirements.txt && pytest && pytest tests/e2e_playwright/test_marketmind_e2e.py`).
- Prior version numbers mentioned in earlier sections of this file are retained strictly as historical context.


## MarketMind DuoFace 14 — UI Simplification & Theme Cleanup

### Changes Completed
- **Dark Mode Only (Light Mode Completely Removed)**:
  - Removed `html[data-theme="light"]` and `.theme-toggle-btn` styles from `static/css/style.css`.
  - Removed `#theme-toggle-btn` and `mm_theme` switching logic from `templates/base.html` and `static/js/dashboard.js`.
  - Locked `<html lang="{{ current_lang }}" dir="{{ text_dir }}" data-theme="dark">` across every page while preserving database preference compatibility.
- **Simplified Sidebar Navigation (`templates/base.html`, `static/css/style.css`, `static/js/dashboard.js`)**:
  - Primary items (6): **Dashboard**, **Upload Data**, **Analytics**, **Customers**, **Inventory & Products**, and **Reports**.
  - Expandable **More Tools** accordion (`#more-tools-toggle` / `#more-tools-panel`): **Sales Forecasting**, **Data Quality**, **Anomaly Detection**, **Dataset Comparison**, **What-If Simulator**, **Market Reference**, **Report Scheduler**, **Notifications**, **Reports & Downloads**, plus preserved access to **Workspace**, **Overview**, **Profitability**, **Basket Analysis**, and **Insights**.
  - **Settings** pinned cleanly near the bottom of the sidebar.
  - Persists expanded/collapsed state in `localStorage` (`mm_more_tools_open`), auto-expands when visiting any child route, supports keyboard/mouse/touch, mobile drawer, collapsed icon tooltips, and Arabic RTL (`padding-inline-start`).
- **4-Language Translations**: Added `nav.more_tools` and `nav.inventory_products` across `en`, `am`, `om`, and `ar` (588 keys each, 0 empty, exact parity).
- **Regression Suite**: Added `tests/test_duoface14_ui.py` (5/5 passed).

### Honest Test Status (Offline Sandbox)
- **Passed**: `py_compile` (71 `.py` files, 0 errors), Jinja2 parse (35 `.html` templates, 0 errors), `tests/test_duoface11_reliability.py` (6/6), `tests/test_duoface13_qa.py` (5/5), `tests/test_duoface14_ui.py` (5/5), zero leftover light-mode/theme-toggle references.
- **Not Executed**: Full `pytest`, live Flask server, `scikit-learn` ML pipeline, and Playwright browser tests require `Flask`, `scikit-learn`, `arabic-reshaper`, `python-bidi`, `pytest`, and `playwright` in an online environment.


## MarketMind DuoFace 15 — Final Navigation Refinement (Current Release)

Archive: **`MarketMind_DuoFace15.zip`**

### Changes Completed
- **Primary Navigation (6 items + Settings at bottom)**:
  - Preserved: **Dashboard**, **Upload Data**, **Analytics**, **Customers**, **Inventory & Products**, **Reports**, and **Settings** pinned near the bottom.
- **Three Independently Expandable Subgroups Under `More Tools`**:
  - **Business Intelligence**: Sales Forecasting, Profitability, Basket Analysis, Business Insights, What-If Simulator.
  - **Data Management**: Data Quality, Anomaly Detection, Dataset Comparison, Market Reference, Workspace.
  - **Operations**: Notifications, Report Scheduler, Reports & Downloads (Export Center route preserved).
  - Each subgroup expands/collapses independently (`data-nav-subgroup`), persists state in `localStorage` (`mm_nav_subgroup_<id>`), auto-expands when visiting an active child route, supports keyboard/mouse/touch, mobile drawer, and Arabic RTL (`padding-inline-start`).
- **Removed Duplicate Sidebar Clutter**: `Overview` (`main.overview`) remains accessible through the active dataset status pill in the topbar without deleting any route or module.
- **Dark Mode Only**: Preserved with zero light-mode or theme-toggle controls.
- **4-Language Translations**: Added `nav.group_bi`, `nav.group_data`, and `nav.group_ops` across `en`, `am`, `om`, and `ar` (591 keys each, exact parity).

### Honest Test Status (Offline Sandbox)
- **Passed**: `py_compile` (72 `.py` files, 0 errors), Jinja2 parse (35 `.html` templates, 0 errors), and **20/20** regression tests across `test_duoface11_reliability.py`, `test_duoface13_qa.py`, `test_duoface14_ui.py`, and `test_duoface15_navigation.py`.
- **Not Executed**: Full `pytest`, live Flask server, `scikit-learn` ML pipeline, and Playwright browser tests require `Flask`, `scikit-learn`, `arabic-reshaper`, `python-bidi`, `pytest`, and `playwright` in an online environment.
- Earlier DuoFace sections above are kept strictly as historical release notes.


## MarketMind DuoFace 16 — Administrator Setup & Account Management (Current Release)

Archive: **`MarketMind_DuoFace16.zip`**

### Changes Completed
- **Automatic First-Run Administrator Initialization (`config.py`, `.env.example`, `app/models/database_models.py`)**:
  - Reads `ADMIN_EMAIL` and `ADMIN_PASSWORD` (or optional pre-hashed `ADMIN_PASSWORD_HASH`) from environment variables / `.env` — no terminal command or manual hash generation required.
  - Hashes `ADMIN_PASSWORD` securely via Werkzeug before storing in `admin_accounts`; never stores plaintext passwords and never logs credentials.
  - Runs strictly on first startup (`SELECT COUNT(*) FROM admin_accounts == 0`): never duplicates or overwrites existing administrator passwords on restart.
- **Duplicate Email Prevention & Concurrency Safety (`app/models/database_models.py`, `app/routes/auth_routes.py`)**:
  - Normalizes emails (`strip().lower()`) with DB-level `UNIQUE COLLATE NOCASE`.
  - Catches `sqlite3.IntegrityError` inside `create_customer()`, rolls back cleanly, and flashes a clear message (`400`) on simultaneous registration attempts.
- **Admin / Customer Separation (`is_admin_email`)**:
  - Reserves administrator email addresses so they cannot be registered as customer accounts.
- **Recovery Codes & Customer Data Isolation**:
  - Verified hashed recovery codes cannot be reused after rotation, `session_version` increments invalidate old sessions, `owner_id` isolates datasets, and deleting a customer cascades cleanly to their data without affecting others.

### Honest Testing Report (Offline Sandbox)
- **Passed**: `py_compile` (73 `.py` files, 0 errors), Jinja2 parse (35 `.html` templates, 0 errors), and **25/25** regression tests including 5 real SQLite/threaded tests in `tests/test_duoface16_auth_db.py`.
- **Not Executed**: Full `pytest`, live Flask HTTP login/rate-limiting integration tests, `scikit-learn` ML pipeline, and Playwright browser E2E require `Flask`, `scikit-learn`, `arabic-reshaper`, `python-bidi`, `pytest`, and `playwright` in an online environment.


## MarketMind DuoFace 17 — Administrator Setup & First-Run Migration (Current Release)

Archive: **`MarketMind_DuoFace17.zip`**

### Changes Completed
- **Configured Initial Administrator (`config.py`, `app/models/database_models.py`)**:
  - Automatically initializes `yehya1hamza1@gmail.com` with the configured initial password (`<configured via ADMIN_PASSWORD>`, overridable via `ADMIN_EMAIL` / `ADMIN_PASSWORD` / `ADMIN_PASSWORD_HASH` in `.env` for production).
  - Password is hashed with Werkzeug before saving to SQLite; never stored plaintext, never exposed in HTML/JS/logs, and never generates random `ADMIN_INITIAL_ACCESS.txt` passwords on fresh installs.
- **Safe Existing-Database Migration**:
  - If an untouched legacy auto-generated account exists (`admin@marketmind.local`, `password_changed_at IS NULL`, `last_login_at IS NULL`), `_seed_default_admin()` migrates it once to the configured admin credentials and removes any stale `instance/ADMIN_INITIAL_ACCESS.txt` while preserving all customers and datasets.
  - Existing accounts that have already been used or had their password changed are **never** overwritten or duplicated on restart.
- **Tests (`tests/test_duoface17_admin_setup.py`)**:
  - Added 5 real SQLite tests executing `_seed_default_admin()` directly (fresh install hash check, restart persistence after password change, untouched legacy migration preserving customers/datasets, protection of used legacy admin, and zero credential leaks in templates/JS).

### Honest Testing Report (Offline Sandbox)
- **Passed**: `py_compile` (74 `.py` files, 0 errors), Jinja2 parse (35 `.html` templates, 0 errors), and **30/30** regression tests across `duoface11`, `13`, `14`, `15`, `16`, and `17`. Note: `tests/test_duoface17_admin_setup.py` used a PBKDF2-HMAC-SHA256 shim for `werkzeug.security` because `Werkzeug` is not installed in this offline sandbox.
- **Not Executed**: Full `pytest`, live Flask HTTP login/rate-limiting with real Werkzeug, `scikit-learn` ML pipeline, and Playwright browser E2E require installing `requirements.txt` in an online environment.


## MarketMind DuoFace 18 — Image OCR Repair (Current Release)

Archive: **`MarketMind_DuoFace18.zip`**

### Root Cause Fixed
Previously `read_image_ocr()` called `pytesseract.image_to_string()` without locating the Windows `tesseract.exe` binary and swallowed every failure into one generic error message.

### Changes Completed
- **Real Tesseract Executable Detection (`app/services/file_converter.py`, `config.py`, `.env.example`, `runall.py`)**:
  - Checks `TESSERACT_CMD` env var, `PATH` (`shutil.which`), and standard Windows 10/11 paths (`C:\Program Files\Tesseract-OCR\tesseract.exe`, `C:\Program Files (x86)\...`, `%LOCALAPPDATA%\Programs\Tesseract-OCR\tesseract.exe`).
  - Verifies the executable actually runs (`--version`) and distinguishes missing Python `pytesseract` vs. missing Tesseract executable vs. missing language packs vs. corrupt images vs. no readable text.
  - Added `get_tesseract_status()` diagnostics inside `python runall.py --check`.
- **Image Preprocessing Pipeline (`preprocess_image_for_ocr`)**:
  - EXIF auto-rotation (`ImageOps.exif_transpose`), safe RGBA/palette→RGB flattening onto white, grayscale conversion, intelligent upscaling/downscaling, median-filter denoising, auto-contrast, and sharpening — preserving the original uploaded image untouched.
- **Language Pack Honesty**:
  - Inspects installed Tesseract traineddata packs via `--list-langs` (prioritizing `eng`, `amh`, `ara`) and clearly reports missing language packs instead of falsely claiming support.

### Honest Testing Report (Sandbox with Real `/usr/bin/tesseract`)
- **Passed**: `py_compile` (75 `.py` files, 0 errors), Jinja2 parse (35 `.html` templates, 0 errors), and **37/37** regression tests including 7 real OCR tests in `tests/test_duoface18_ocr.py` (real PNG, JPG, and WEBP printed English receipt OCR with original bytes preserved, low-quality image recovery, EXIF rotation transpose, corrupted image rejection, missing Tesseract error message, and missing `amh`/`ara` language-pack errors).
- **Not Executed**: Real Amharic (`amh`) and Arabic (`ara`) OCR recognition tests could not run because only the English (`eng`) traineddata pack is installed in this sandbox; full `pytest`/Flask/Playwright E2E tests also require online installation of `requirements.txt`.


## MarketMind DuoFace 19 — Final Reliability, Security & Acceptance Testing (Current Release)

Archive: **`MarketMind_DuoFace19.zip`**

### Security & Reliability Finalization
- **Zero Hardcoded Credentials (`config.py`, `app/models/database_models.py`, repo-wide)**:
  - Removed all hardcoded administrator password fallbacks from `config.py`, `database_models.py`, tests, and documentation (repository-wide secret scan: 0 hits).
  - Configured purely via environment variables (`.env`): `ADMIN_EMAIL`, `ADMIN_PASSWORD`, or pre-hashed `ADMIN_PASSWORD_HASH`.
  - When neither is provided on first launch, generates a cryptographically random one-time password saved only to `instance/ADMIN_INITIAL_ACCESS.txt` (excluded from release archives) and stores only the hashed password in SQLite.
- **Full 6-Format OCR Verification (`app/services/file_converter.py`)**:
  - Verified real Tesseract 5.3.0 OCR extraction across **PNG, JPG, JPEG, WEBP, BMP, and TIFF** with original image bytes preserved untouched and `requires_verification=True` always enforced.
- **Final Acceptance Suite (`tests/test_duoface19_acceptance.py`)**:
  - Repository-wide secret/password scan (0 hits).
  - All 6 image formats OCR + human verification enforcement.
  - Random one-time admin initialization when env vars are unset.
  - All 4 locales (`en`, `am`, `om`, `ar`) synchronized at 591 keys each with 0 empty values and RTL attribute preserved.

### Honest Testing Report (Offline Sandbox)
- **Passed**: `py_compile` (76 `.py` files, 0 errors), Jinja2 parse (35 `.html` templates, 0 errors), and **40/40** acceptance & regression tests across `duoface11`, `13`, `14`, `15`, `16`, `17`, `18`, and `19`.
- **Not Executed**: Full `pytest`, live Flask HTTP login/rate-limiting with real Werkzeug, `scikit-learn` ML pipeline, Playwright browser E2E, and Amharic (`amh`) / Arabic (`ara`) OCR recognition (only English `eng` traineddata is installed in this offline sandbox).

## MarketMind DuoFace 20 — Shared Administrator Initialization Update

- **Fixed Shared Administrator Identity**: Automatically initializes **one** shared administrator account (`yehya1hamza1@gmail.com`) for Yehya Oumer and Hamza Nasir on first startup without requiring terminal commands, manual database edits, `.env` configuration, or random password text files.
- **Salted Bootstrap Security**: `config.py` stores only the salted PBKDF2-SHA256 bootstrap hash (`DEFAULT_ADMIN_PASSWORD_HASH`) — never the plaintext password. No plaintext password appears in source code, logs, or documentation.
- **Safe DuoFace 19 Migration & Persistence**: Untouched auto-generated legacy accounts (`admin@marketmind.local` with `password_changed_at IS NULL` and `last_login_at IS NULL`) are migrated once to the shared administrator identity, removing any stale `instance/ADMIN_INITIAL_ACCESS.txt` while preserving all customers, datasets, and historical records. Existing or changed administrator passwords are never overwritten on restart.
- **Customer & Admin Separation**: Separate `/admin/login` and customer auth flows, `@require_admin` server-side checks, `is_admin_email()` reservation, session versioning, and per-IP lockout remain enforced.
- **Environment Overrides Preserved**: Optional `ADMIN_EMAIL`, `ADMIN_PASSWORD`, and `ADMIN_PASSWORD_HASH` environment variables still override defaults when explicitly provided.

## MarketMind DuoFace 21 — Final Documentation & Regression Cleanup

- **Preserved Shared Administrator Implementation**: Keeps the verified single shared administrator identity (`yehya1hamza1@gmail.com`) and salted PBKDF2-SHA256 bootstrap hash unchanged from DuoFace 20. Never generates random administrator credentials and never overwrites existing or changed administrator passwords on restart.
- **Documentation Cleanup**: Rewrote `docs/ADMIN_GUIDE.md` to accurately document first-run initialization, safe DuoFace 19 migration, password persistence across restarts, login security, separation, backups, and emergency recovery—removing outdated random-password instructions.
- **Configuration Cleanup**: Removed duplicated `ADMIN_EMAIL` and `ADMIN_PASSWORD_HASH` entries from `.env.example`, consolidating them into one clear optional-override section with zero plaintext credentials.
