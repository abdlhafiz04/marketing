# MarketMind — Database Design (Phase 3 Final)

Project authors: **Yehya Oumer** and **Hamza Nasir**  
Release: `MarketMind_Duo_Phase3_FINAL.zip`

## Engine, Versioning & Integrity
- **SQLite 3** (`instance/marketmind.db`, configured via `DATABASE_PATH`).
- **Foreign Keys**: `PRAGMA foreign_keys = ON` enforced on every connection in `get_db()` and `init_db()`.
- **Schema Version**: `SCHEMA_VERSION = 3`, tracked idempotently in `database_schema_versions`.
- **Safe Migrations**: `init_db(app)` applies non-destructive `ALTER TABLE` migrations for older databases while preserving existing records.
- **SQL Safety**: All queries use parameterized `?` placeholders.

## Tables (7 Tables)

### 1. `database_schema_versions`
Tracks applied database schema versions (`version INTEGER PRIMARY KEY`, `description`, `applied_at`).

### 2. `customers`
Columns: `id` (PK), `full_name`, `business_name`, `business_size`, `email` (`UNIQUE COLLATE NOCASE`), `phone`, `password_hash`, `recovery_code_hash`, `preferred_lang`, `preferred_date_format`, `account_status` (`active`/`disabled`), `session_version`, `reset_token_hash`, `reset_token_expires`, `created_at`.
- Plaintext passwords and plaintext recovery codes are **never** stored in SQLite or in client-readable Flask session cookies.

### 3. `datasets`
Columns: `id` (PK), `owner_id` (FK → `customers.id ON DELETE CASCADE`, `NULL` for internal admin samples), `original_filename`, `stored_filename`, `processed_filename`, `status`, `is_active`, `is_sample`, `row_count`, `column_count`, `column_mapping`, `cleaning_report`, `uploaded_at`.
- Indexes: `idx_datasets_owner`, `idx_datasets_sample`.

### 4. `inventory_uploads`
Columns: `id` (PK), `customer_id` (FK → `customers.id ON DELETE CASCADE`), `dataset_id` (FK → `datasets.id ON DELETE CASCADE`), `original_filename`, `stored_filename`, `row_count`, `validation_status`, `metadata_json`, `uploaded_at`.
- Index: `idx_inventory_owner_dataset`.
- Keeps product-level stock snapshots separate from sales transactions.

### 5. `report_history`
Columns: `id` (PK), `owner_id` (FK → `customers.id ON DELETE CASCADE`), `dataset_id` (FK → `datasets.id ON DELETE SET NULL`), `report_type`, `format`, `filename`, `created_at`.
- Index: `idx_reports_owner`.

### 6. `app_settings`
Columns: `key` (PK), `value`, `updated_at`. Stores persistent settings including `inventory_file_<owner_id>_<dataset_id>`.

### 7. `admin_activity_logs`
Columns: `id` (PK), `action`, `actor`, `target_type`, `target_id`, `details`, `created_at`.
- Index: `idx_admin_logs_created`.
- Audits admin login success/failure, sample load/reset, customer recovery issuance, DB backup, backup download, and DB restore. Never records plaintext passwords, recovery codes, or secrets.

## Backup & Restoration
- Backups use SQLite's built-in `Connection.backup()` API and are written under `instance/backups/marketmind_backup_<UTC>_<hex>.db`.
- Downloads require `@require_admin` and strict regex + path-resolution checks to prevent path traversal.
- Restoration validates `PRAGMA integrity_check == 'ok'` and required tables (`customers`, `datasets`, `app_settings`), creates a safety backup of the active database first, and then restores via SQLite's backup API.
