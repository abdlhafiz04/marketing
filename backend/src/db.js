const { DatabaseSync } = require('node:sqlite');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');

const ROOT_DIR = path.resolve(__dirname, '..');
const INSTANCE_DIR = process.env.VERCEL
  ? path.join(os.tmpdir(), 'marketmind')
  : path.join(ROOT_DIR, 'instance');
const UPLOAD_DIR = path.join(INSTANCE_DIR, 'uploads');
const PROCESSED_DIR = path.join(INSTANCE_DIR, 'processed');
const DB_PATH = process.env.DATABASE_PATH || path.join(INSTANCE_DIR, 'marketmind_node.db');

for (const dir of [INSTANCE_DIR, UPLOAD_DIR, PROCESSED_DIR]) {
  fs.mkdirSync(dir, { recursive: true });
}

const db = new DatabaseSync(DB_PATH);
db.exec('PRAGMA journal_mode = WAL;');
db.exec('PRAGMA foreign_keys = ON;');

db.exec(`
  CREATE TABLE IF NOT EXISTS customers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    full_name TEXT NOT NULL,
    business_name TEXT NOT NULL,
    business_size TEXT NOT NULL DEFAULT 'small',
    email TEXT NOT NULL UNIQUE COLLATE NOCASE,
    phone TEXT DEFAULT '',
    password_hash TEXT NOT NULL,
    recovery_code_hash TEXT NOT NULL,
    account_status TEXT NOT NULL DEFAULT 'active',
    preferred_currency TEXT NOT NULL DEFAULT 'ETB',
    preferred_calendar TEXT NOT NULL DEFAULT 'GC',
    preferred_lang TEXT NOT NULL DEFAULT 'en',
    preferred_date_format TEXT NOT NULL DEFAULT 'auto',
    business_location TEXT NOT NULL DEFAULT 'Addis Ababa, Ethiopia',
    active_dataset_id INTEGER,
    compare_dataset_a_id INTEGER,
    compare_dataset_b_id INTEGER,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    last_login_at TEXT
  );

  CREATE TABLE IF NOT EXISTS sessions (
    token TEXT PRIMARY KEY,
    customer_id INTEGER NOT NULL,
    currency TEXT,
    calendar TEXT,
    lang TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    expires_at INTEGER NOT NULL,
    FOREIGN KEY (customer_id) REFERENCES customers(id) ON DELETE CASCADE
  );

  CREATE TABLE IF NOT EXISTS datasets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_id INTEGER NOT NULL,
    original_filename TEXT NOT NULL,
    stored_filename TEXT NOT NULL,
    processed_filename TEXT,
    row_count INTEGER NOT NULL DEFAULT 0,
    column_count INTEGER NOT NULL DEFAULT 0,
    is_sample INTEGER NOT NULL DEFAULT 0,
    is_active INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'pending',
    column_mapping_json TEXT,
    cleaning_report_json TEXT,
    quality_score REAL,
    quality_report_json TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (owner_id) REFERENCES customers(id) ON DELETE CASCADE
  );

  CREATE TABLE IF NOT EXISTS notifications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_id INTEGER NOT NULL,
    category TEXT NOT NULL DEFAULT 'info',
    title TEXT NOT NULL,
    message TEXT NOT NULL,
    severity TEXT NOT NULL DEFAULT 'info',
    link TEXT,
    is_read INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (owner_id) REFERENCES customers(id) ON DELETE CASCADE
  );

  CREATE TABLE IF NOT EXISTS schedules (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_id INTEGER NOT NULL,
    dataset_id INTEGER,
    report_type TEXT NOT NULL DEFAULT 'summary',
    format TEXT NOT NULL DEFAULT 'pdf',
    frequency TEXT NOT NULL DEFAULT 'weekly',
    run_time TEXT NOT NULL DEFAULT '08:00',
    status TEXT NOT NULL DEFAULT 'active',
    next_run_at TEXT,
    last_run_at TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (owner_id) REFERENCES customers(id) ON DELETE CASCADE
  );

  CREATE TABLE IF NOT EXISTS reports (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_id INTEGER NOT NULL,
    dataset_id INTEGER,
    report_type TEXT NOT NULL,
    format TEXT NOT NULL,
    filename TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (owner_id) REFERENCES customers(id) ON DELETE CASCADE
  );

  CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT
  );
`);

function parseJson(raw, fallback = null) {
  if (!raw) return fallback;
  try { return JSON.parse(raw); } catch { return fallback; }
}

function hydrateDataset(row) {
  if (!row) return null;
  return {
    id: row.id,
    owner_id: row.owner_id,
    original_filename: row.original_filename,
    stored_filename: row.stored_filename,
    processed_filename: row.processed_filename,
    row_count: row.row_count,
    column_count: row.column_count,
    is_sample: Boolean(row.is_sample),
    is_active: Boolean(row.is_active),
    status: row.status,
    column_mapping: parseJson(row.column_mapping_json, {}),
    cleaning_report: parseJson(row.cleaning_report_json, null),
    quality_score: row.quality_score,
    quality_report: parseJson(row.quality_report_json, null),
    created_at: row.created_at,
  };
}

function publicDataset(ds) {
  if (!ds) return null;
  const { stored_filename, ...rest } = ds;
  return rest;
}

function publicCustomer(row) {
  if (!row) return null;
  const { password_hash, recovery_code_hash, ...rest } = row;
  return rest;
}

function getActiveDataset(ownerId) {
  const cust = db.prepare('SELECT active_dataset_id FROM customers WHERE id = ?').get(ownerId);
  if (cust && cust.active_dataset_id) {
    const row = db.prepare('SELECT * FROM datasets WHERE id = ? AND owner_id = ? AND status = ?').get(cust.active_dataset_id, ownerId, 'ready');
    if (row) return hydrateDataset(row);
  }
  const fallback = db.prepare('SELECT * FROM datasets WHERE owner_id = ? AND status = ? ORDER BY is_active DESC, id DESC LIMIT 1').get(ownerId, 'ready');
  if (fallback) {
    db.prepare('UPDATE customers SET active_dataset_id = ? WHERE id = ?').run(fallback.id, ownerId);
    return hydrateDataset(fallback);
  }
  return null;
}

function setSetting(key, value) {
  db.prepare('INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value').run(key, String(value));
}

function getSetting(key, fallback = null) {
  const row = db.prepare('SELECT value FROM settings WHERE key = ?').get(key);
  return row ? row.value : fallback;
}

function createNotification(ownerId, { category = 'dataset', title, message, severity = 'info', link = null }) {
  db.prepare('INSERT INTO notifications (owner_id, category, title, message, severity, link) VALUES (?, ?, ?, ?, ?, ?)').run(ownerId, category, title, message, severity, link);
}

function countUnread(ownerId) {
  const row = db.prepare('SELECT COUNT(*) AS cnt FROM notifications WHERE owner_id = ? AND is_read = 0').get(ownerId);
  return Number(row?.cnt || 0);
}

module.exports = {
  db,
  ROOT_DIR,
  INSTANCE_DIR,
  UPLOAD_DIR,
  PROCESSED_DIR,
  DB_PATH,
  hydrateDataset,
  publicDataset,
  publicCustomer,
  getActiveDataset,
  setSetting,
  getSetting,
  createNotification,
  countUnread,
};
