const crypto = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');
const express = require('express');
const cors = require('cors');
const cookieParser = require('cookie-parser');
const multer = require('multer');

const {
  db,
  ROOT_DIR,
  UPLOAD_DIR,
  PROCESSED_DIR,
  hydrateDataset,
  publicDataset,
  publicCustomer,
  getActiveDataset,
  setSetting,
  getSetting,
  createNotification,
  countUnread,
} = require('./src/db');

const {
  hashPassword,
  verifyPassword,
  generateRecoveryCode,
  normalizeRecoveryCode,
  createSession,
  destroySession,
  getSessionCustomer,
  requireCustomer,
  buildPreferences,
  SUPPORTED_LANGUAGES,
} = require('./src/auth');

const engine = require('./src/dataEngine');

const app = express();
const PORT = Number(process.env.PORT || 5000);
const HOST = process.env.HOST || '127.0.0.1';
const MAX_UPLOAD_MB = Number(process.env.MAX_UPLOAD_MB || 15);
const ALLOWED_EXTENSIONS = ['csv', 'xlsx', 'xls', 'txt', 'json'];
const BUSINESS_SIZES = ['micro', 'small', 'medium', 'large'];
const EMAIL_RE = /^[^@\s]+@[^@\s]+\.[^@\s]+$/;

const DEFAULT_CORS_ORIGINS = [
  'http://localhost:5173',
  'http://127.0.0.1:5173',
  'http://localhost:4173',
  'http://127.0.0.1:4173',
  'https://marketing-pied-beta.vercel.app',
  'https://marketing-abdi7.vercel.app',
  'https://marketing-git-main-abdi7.vercel.app',
];

const EXTRA_CORS_ORIGINS = (process.env.CORS_ORIGINS || '')
  .split(',')
  .map((s) => s.trim().replace(/\/$/, ''))
  .filter(Boolean);

const CORS_ORIGINS = new Set([...DEFAULT_CORS_ORIGINS, ...EXTRA_CORS_ORIGINS]);
const VERCEL_TEAM_PREVIEW_RE = /^https:\/\/marketing(?:-[a-z0-9-]+)?-abdi7\.vercel\.app$/i;

const corsOptions = {
  origin(origin, cb) {
    if (!origin) return cb(null, true);
    const clean = origin.replace(/\/$/, '');
    if (CORS_ORIGINS.has(clean) || VERCEL_TEAM_PREVIEW_RE.test(clean)) {
      return cb(null, true);
    }
    return cb(new Error(`Origin not allowed by CORS: ${origin}`));
  },
  credentials: true,
  methods: ['GET', 'POST', 'PUT', 'PATCH', 'DELETE', 'OPTIONS'],
  allowedHeaders: ['Content-Type', 'Authorization', 'X-CSRF-Token'],
};

app.use(cors(corsOptions));
app.options('*', cors(corsOptions));
app.use(cookieParser());
app.use(express.json({ limit: '5mb' }));

const upload = multer({
  storage: multer.diskStorage({
    destination: (_req, _file, cb) => cb(null, UPLOAD_DIR),
    filename: (_req, file, cb) => {
      const ext = path.extname(file.originalname).toLowerCase().replace(/[^a-z0-9.]/g, '') || '.csv';
      cb(null, `${crypto.randomUUID().replace(/-/g, '')}${ext}`);
    },
  }),
  limits: { fileSize: MAX_UPLOAD_MB * 1024 * 1024 },
});

function loadActive(ownerId) {
  const ds = getActiveDataset(ownerId);
  if (!ds || !ds.processed_filename) return { dataset: null, rows: null };
  const p = path.join(PROCESSED_DIR, ds.processed_filename);
  if (!fs.existsSync(p)) return { dataset: null, rows: null };
  return { dataset: ds, rows: engine.loadProcessed(p) };
}

function noDatasetPayload() {
  return {
    needs_dataset: true,
    message: 'No active dataset yet. Upload a sales file or load the sample Ethiopian supermarket dataset.',
  };
}

function loadInventoryRowsFor(dataset) {
  const saved = getSetting(`inventory_file_${dataset.owner_id}_${dataset.id}`);
  if (saved) {
    const p = path.join(UPLOAD_DIR, saved);
    if (fs.existsSync(p)) {
      const parsed = engine.readDatasetFile(p, path.extname(p).slice(1));
      const guessed = engine.guessColumnMapping(parsed.columns);
      const prodCol = guessed.product || parsed.columns.find((c) => /product|item|sku/i.test(c));
      const stockCol = guessed.stock_qty || parsed.columns.find((c) => /stock|inventory|on.?hand/i.test(c));
      const reorderCol = parsed.columns.find((c) => /reorder|min.?stock|threshold/i.test(c));
      if (prodCol && stockCol) {
        return {
          rows: parsed.rows.map((r) => ({
            product: String(r[prodCol] || '').trim(),
            stock_qty: engine.toNum(r[stockCol]) || 0,
            reorder_level: reorderCol ? (engine.toNum(r[reorderCol]) || null) : null,
          })),
          source: `Uploaded inventory (${saved})`,
        };
      }
    }
  }
  if (dataset.is_sample) {
    const sampleInv = path.join(ROOT_DIR, 'data', 'sample_inventory.csv');
    if (fs.existsSync(sampleInv)) {
      const parsed = engine.readDatasetFile(sampleInv, 'csv');
      return {
        rows: parsed.rows.map((r) => ({
          product: String(r['Product Name'] || '').trim(),
          stock_qty: engine.toNum(r['Stock Quantity']) || 0,
          reorder_level: engine.toNum(r['Reorder Level']) || 15,
        })),
        source: 'sample_inventory.csv (product-level snapshot)',
      };
    }
  }
  return { rows: null, source: null };
}

function activateProcessedDataset({ datasetId, ownerId, rows, mapping, report }) {
  const processedName = `${crypto.randomUUID().replace(/-/g, '')}.json`;
  engine.saveProcessed(rows, path.join(PROCESSED_DIR, processedName));
  db.prepare('UPDATE datasets SET is_active = 0 WHERE owner_id = ?').run(ownerId);
  const q = engine.analyzeDataQuality(rows);
  db.prepare(`
    UPDATE datasets
    SET processed_filename = ?, column_mapping_json = ?, cleaning_report_json = ?,
        quality_score = ?, quality_report_json = ?, row_count = ?, status = 'ready', is_active = 1
    WHERE id = ? AND owner_id = ?
  `).run(processedName, JSON.stringify(mapping), JSON.stringify(report), q.score, JSON.stringify(q), rows.length, datasetId, ownerId);
  db.prepare('UPDATE customers SET active_dataset_id = ? WHERE id = ?').run(datasetId, ownerId);
  createNotification(ownerId, {
    category: 'dataset',
    title: 'YOUR FILE IS READY',
    message: `Kept ${rows.length.toLocaleString()} clean records (${report.calendar_used}). Data Quality: ${q.score}/100 (${q.grade}).`,
    severity: q.score >= 80 ? 'success' : 'warning',
    link: '/data-quality',
  });
}

// ---------- Root & Health ----------
app.get(['/', '/api'], (_req, res) => {
  res.json({
    ok: true,
    service: 'MarketMind DuoFace 21 Node.js API',
    health: '/api/health',
    docs: 'Use /api/* endpoints from the MarketMind frontend.',
  });
});

app.get(['/health', '/api/health'], (_req, res) => {
  try {
    db.prepare('SELECT 1').get();
    res.json({ ok: true, service: 'MarketMind DuoFace 21 Node.js API', db_ok: true });
  } catch {
    res.status(503).json({ ok: false, service: 'MarketMind DuoFace 21 Node.js API', db_ok: false });
  }
});

// ---------- Auth ----------
app.get('/api/auth/me', (req, res) => {
  const found = getSessionCustomer(req);
  if (!found) {
    return res.json({
      authenticated: false,
      customer: null,
      active_dataset: null,
      unread_notifications: 0,
      preferences: buildPreferences(null),
      business_sizes: BUSINESS_SIZES,
      max_upload_mb: MAX_UPLOAD_MB,
      allowed_extensions: ALLOWED_EXTENSIONS,
    });
  }
  const active = getActiveDataset(found.customer.id);
  return res.json({
    authenticated: true,
    customer: publicCustomer(found.customer),
    active_dataset: publicDataset(active),
    unread_notifications: countUnread(found.customer.id),
    preferences: buildPreferences(found.customer, found.session),
    business_sizes: BUSINESS_SIZES,
    max_upload_mb: MAX_UPLOAD_MB,
    allowed_extensions: ALLOWED_EXTENSIONS,
  });
});

app.post('/api/auth/login', (req, res) => {
  const email = String(req.body?.email || '').trim().toLowerCase();
  const password = String(req.body?.password || '');
  const customer = email ? db.prepare('SELECT * FROM customers WHERE email = ?').get(email) : null;
  if (!customer || !verifyPassword(password, customer.password_hash)) {
    return res.status(401).json({ error: 'Invalid email or password.' });
  }
  db.prepare("UPDATE customers SET last_login_at = datetime('now') WHERE id = ?").run(customer.id);
  createSession(res, customer.id, {
    currency: customer.preferred_currency,
    calendar: customer.preferred_calendar,
    lang: customer.preferred_lang,
  });
  const active = getActiveDataset(customer.id);
  return res.json({
    authenticated: true,
    customer: publicCustomer(customer),
    active_dataset: publicDataset(active),
    unread_notifications: countUnread(customer.id),
    preferences: buildPreferences(customer),
  });
});

app.post('/api/auth/register', (req, res) => {
  const fullName = String(req.body?.full_name || '').trim();
  const businessName = String(req.body?.business_name || '').trim();
  const rawSize = String(req.body?.business_size || 'small').trim().toLowerCase();
  const businessSize = BUSINESS_SIZES.includes(rawSize) ? rawSize : 'small';
  const email = String(req.body?.email || '').trim().toLowerCase();
  const phone = String(req.body?.phone || '').trim();
  const password = String(req.body?.password || '');
  const confirm = String(req.body?.confirm_password ?? password);

  if (!fullName) return res.status(400).json({ error: 'Please enter your full name.' });
  if (!businessName) return res.status(400).json({ error: 'Please enter your business name.' });
  if (!EMAIL_RE.test(email)) return res.status(400).json({ error: 'Please enter a valid email address.' });
  if (password.length < 8) return res.status(400).json({ error: 'Password must be at least 8 characters.' });
  if (password !== confirm) return res.status(400).json({ error: 'Passwords do not match.' });

  const exists = db.prepare('SELECT id FROM customers WHERE email = ?').get(email);
  if (exists) return res.status(400).json({ error: 'An account with this email already exists.' });

  const recoveryCode = generateRecoveryCode();
  const result = db.prepare(`
    INSERT INTO customers (full_name, business_name, business_size, email, phone, password_hash, recovery_code_hash, last_login_at)
    VALUES (?, ?, ?, ?, ?, ?, ?, datetime('now'))
  `).run(fullName, businessName, businessSize, email, phone, hashPassword(password), hashPassword(normalizeRecoveryCode(recoveryCode)));

  const customer = db.prepare('SELECT * FROM customers WHERE id = ?').get(result.lastInsertRowid);
  createSession(res, customer.id, { currency: 'ETB', calendar: 'GC', lang: 'en' });
  return res.status(201).json({
    authenticated: true,
    customer: publicCustomer(customer),
    active_dataset: null,
    unread_notifications: 0,
    recovery_code: recoveryCode,
    preferences: buildPreferences(customer),
  });
});

app.post('/api/auth/logout', (req, res) => {
  destroySession(req, res);
  res.json({ ok: true });
});

app.post('/api/auth/forgot', (req, res) => {
  const email = String(req.body?.email || '').trim().toLowerCase();
  const rawCode = String(req.body?.recovery_code || '');
  const newPassword = String(req.body?.new_password || '');
  const confirm = String(req.body?.confirm_password ?? newPassword);

  if (!EMAIL_RE.test(email) || !rawCode) return res.status(400).json({ error: 'Email and recovery code are required.' });
  if (newPassword.length < 8) return res.status(400).json({ error: 'Password must be at least 8 characters.' });
  if (newPassword !== confirm) return res.status(400).json({ error: 'Passwords do not match.' });

  const customer = db.prepare('SELECT * FROM customers WHERE email = ?').get(email);
  if (!customer || !verifyPassword(normalizeRecoveryCode(rawCode), customer.recovery_code_hash)) {
    return res.status(400).json({ error: 'Invalid email address or recovery code.' });
  }
  const nextCode = generateRecoveryCode();
  db.prepare('UPDATE customers SET password_hash = ?, recovery_code_hash = ? WHERE id = ?').run(
    hashPassword(newPassword),
    hashPassword(normalizeRecoveryCode(nextCode)),
    customer.id
  );
  res.json({ ok: true, recovery_code: nextCode, message: 'Password reset successfully. Save your new recovery code.' });
});

app.put('/api/auth/profile', requireCustomer, (req, res) => {
  const fullName = String(req.body?.full_name || req.customer.full_name).trim();
  const businessName = String(req.body?.business_name || req.customer.business_name).trim();
  const rawSize = String(req.body?.business_size || req.customer.business_size).trim().toLowerCase();
  const businessSize = BUSINESS_SIZES.includes(rawSize) ? rawSize : 'small';
  const phone = String(req.body?.phone ?? req.customer.phone ?? '').trim();
  if (!fullName || !businessName) return res.status(400).json({ error: 'Full name and business name are required.' });
  db.prepare('UPDATE customers SET full_name = ?, business_name = ?, business_size = ?, phone = ? WHERE id = ?').run(
    fullName, businessName, businessSize, phone, req.customer.id
  );
  const fresh = db.prepare('SELECT * FROM customers WHERE id = ?').get(req.customer.id);
  res.json({ ok: true, customer: publicCustomer(fresh) });
});

app.put('/api/auth/preferences', requireCustomer, (req, res) => {
  let currency = String(req.body?.currency || req.customer.preferred_currency || 'ETB').trim().toUpperCase();
  if (!['ETB', 'USD', 'EUR', 'GBP', 'KES', 'SAR', 'AED'].includes(currency)) currency = 'ETB';
  const calendar = String(req.body?.calendar || req.customer.preferred_calendar || 'GC').trim().toUpperCase() === 'EC' ? 'EC' : 'GC';
  const langRaw = String(req.body?.language || req.customer.preferred_lang || 'en').trim().toLowerCase();
  const lang = SUPPORTED_LANGUAGES[langRaw] ? langRaw : 'en';
  const location = String(req.body?.business_location || req.customer.business_location || 'Addis Ababa, Ethiopia').trim().slice(0, 120);

  db.prepare('UPDATE customers SET preferred_currency = ?, preferred_calendar = ?, preferred_lang = ?, business_location = ? WHERE id = ?').run(
    currency, calendar, lang, location, req.customer.id
  );
  db.prepare('UPDATE sessions SET currency = ?, calendar = ?, lang = ? WHERE token = ?').run(
    currency, calendar, lang, req.authSession.token
  );
  const fresh = db.prepare('SELECT * FROM customers WHERE id = ?').get(req.customer.id);
  res.json({ ok: true, customer: publicCustomer(fresh), preferences: buildPreferences(fresh) });
});

// ---------- Datasets ----------
app.get('/api/datasets', requireCustomer, (req, res) => {
  const rows = db.prepare('SELECT * FROM datasets WHERE owner_id = ? ORDER BY id DESC').all(req.customer.id);
  const active = getActiveDataset(req.customer.id);
  res.json({
    datasets: rows.map((r) => publicDataset(hydrateDataset(r))),
    active_dataset_id: active?.id || null,
    fields: engine.STANDARD_FIELDS,
    allowed_extensions: ALLOWED_EXTENSIONS,
    max_upload_mb: MAX_UPLOAD_MB,
  });
});

app.post('/api/datasets/load-sample', requireCustomer, (req, res) => {
  const samplePath = path.join(ROOT_DIR, 'data', 'sample_ethiopia_supermarket.csv');
  if (!fs.existsSync(samplePath)) return res.status(404).json({ error: 'Sample dataset file not found.' });
  const storedName = `${crypto.randomUUID().replace(/-/g, '')}.csv`;
  const dest = path.join(UPLOAD_DIR, storedName);
  fs.copyFileSync(samplePath, dest);
  try {
    const parsed = engine.readDatasetFile(dest, 'csv');
    const guessed = engine.guessColumnMapping(parsed.columns);
    const { cleaned, report } = engine.cleanDataset(parsed.rows, guessed, { currency: req.customer.preferred_currency || 'ETB', calendarMode: 'gc' });
    const ins = db.prepare(`
      INSERT INTO datasets (owner_id, original_filename, stored_filename, row_count, column_count, is_sample, status)
      VALUES (?, ?, ?, ?, ?, 1, 'pending')
    `).run(req.customer.id, 'Sample Ethiopia Supermarket (Synthetic)', storedName, parsed.rows.length, parsed.columns.length);
    activateProcessedDataset({ datasetId: Number(ins.lastInsertRowid), ownerId: req.customer.id, rows: cleaned, mapping: guessed, report });
    const ds = hydrateDataset(db.prepare('SELECT * FROM datasets WHERE id = ?').get(ins.lastInsertRowid));
    return res.status(201).json({ ok: true, dataset: publicDataset(ds), report });
  } catch (err) {
    fs.rmSync(dest, { force: true });
    return res.status(500).json({ error: err.message });
  }
});

app.post('/api/datasets/upload', requireCustomer, upload.single('dataset'), (req, res) => {
  if (!req.file) return res.status(400).json({ error: 'Please choose a file to upload.' });
  const ext = path.extname(req.file.originalname).slice(1).toLowerCase();
  if (!ALLOWED_EXTENSIONS.includes(ext)) {
    fs.rmSync(req.file.path, { force: true });
    return res.status(400).json({ error: 'Supported file types in Node.js mode: CSV, XLSX, XLS, TXT, JSON.' });
  }
  let parsed;
  try {
    parsed = engine.readDatasetFile(req.file.path, ext);
  } catch (err) {
    fs.rmSync(req.file.path, { force: true });
    return res.status(422).json({ error: err.message });
  }
  const guessed = engine.guessColumnMapping(parsed.columns);
  const check = engine.canAutoProcess(ext, guessed, parsed.columns);
  const ins = db.prepare(`
    INSERT INTO datasets (owner_id, original_filename, stored_filename, row_count, column_count, status)
    VALUES (?, ?, ?, ?, ?, 'pending')
  `).run(req.customer.id, path.basename(req.file.originalname), req.file.filename, parsed.rows.length, parsed.columns.length);
  const datasetId = Number(ins.lastInsertRowid);

  if (check.canAuto) {
    try {
      const { cleaned, report } = engine.cleanDataset(parsed.rows, guessed, { currency: req.customer.preferred_currency || 'ETB', calendarMode: check.calendarMode });
      activateProcessedDataset({ datasetId, ownerId: req.customer.id, rows: cleaned, mapping: guessed, report });
      const ds = hydrateDataset(db.prepare('SELECT * FROM datasets WHERE id = ?').get(datasetId));
      return res.status(201).json({ ok: true, auto_processed: true, needs_mapping: false, dataset: publicDataset(ds), report, warnings: parsed.warnings });
    } catch (err) {
      check.reasons.push(err.message);
    }
  }
  const ds = hydrateDataset(db.prepare('SELECT * FROM datasets WHERE id = ?').get(datasetId));
  return res.status(201).json({
    ok: true,
    auto_processed: false,
    needs_mapping: true,
    reasons: check.reasons,
    dataset: publicDataset(ds),
    fields: engine.STANDARD_FIELDS,
    columns: parsed.columns,
    guessed_mapping: guessed,
    calendar_mode: check.calendarMode,
    warnings: parsed.warnings,
    preview_rows: parsed.rows.slice(0, 10).map((r) => parsed.columns.map((c) => r[c] ?? '')),
  });
});

app.post('/api/datasets/:id/mapping', requireCustomer, (req, res) => {
  const row = db.prepare('SELECT * FROM datasets WHERE id = ? AND owner_id = ?').get(Number(req.params.id), req.customer.id);
  if (!row) return res.status(404).json({ error: 'Dataset not found.' });
  const filePath = path.join(UPLOAD_DIR, row.stored_filename);
  if (!fs.existsSync(filePath)) return res.status(404).json({ error: 'Original uploaded file not found.' });
  try {
    const parsed = engine.readDatasetFile(filePath, path.extname(filePath).slice(1));
    const mapping = req.body?.mapping || {};
    const { cleaned, report } = engine.cleanDataset(parsed.rows, mapping, {
      currency: req.customer.preferred_currency || 'ETB',
      calendarMode: req.body?.calendar_mode || 'gc',
    });
    activateProcessedDataset({ datasetId: row.id, ownerId: req.customer.id, rows: cleaned, mapping, report });
    const fresh = hydrateDataset(db.prepare('SELECT * FROM datasets WHERE id = ?').get(row.id));
    res.json({ ok: true, dataset: publicDataset(fresh), report });
  } catch (err) {
    res.status(422).json({ error: err.message });
  }
});

app.post('/api/datasets/:id/activate', requireCustomer, (req, res) => {
  const id = Number(req.params.id);
  const row = db.prepare('SELECT * FROM datasets WHERE id = ? AND owner_id = ? AND status = ?').get(id, req.customer.id, 'ready');
  if (!row) return res.status(400).json({ error: 'Dataset is not ready or not found.' });
  db.prepare('UPDATE datasets SET is_active = 0 WHERE owner_id = ?').run(req.customer.id);
  db.prepare('UPDATE datasets SET is_active = 1 WHERE id = ? AND owner_id = ?').run(id, req.customer.id);
  db.prepare('UPDATE customers SET active_dataset_id = ? WHERE id = ?').run(id, req.customer.id);
  res.json({ ok: true, active_dataset: publicDataset(hydrateDataset(row)) });
});

app.patch('/api/datasets/:id', requireCustomer, (req, res) => {
  const id = Number(req.params.id);
  const name = String(req.body?.name || '').trim();
  if (!name) return res.status(400).json({ error: 'Dataset name cannot be empty.' });
  const r = db.prepare('UPDATE datasets SET original_filename = ? WHERE id = ? AND owner_id = ?').run(name, id, req.customer.id);
  if (!r.changes) return res.status(404).json({ error: 'Dataset not found.' });
  res.json({ ok: true, dataset: publicDataset(hydrateDataset(db.prepare('SELECT * FROM datasets WHERE id = ?').get(id))) });
});

app.delete('/api/datasets/:id', requireCustomer, (req, res) => {
  const id = Number(req.params.id);
  const row = db.prepare('SELECT * FROM datasets WHERE id = ? AND owner_id = ?').get(id, req.customer.id);
  if (!row) return res.status(404).json({ error: 'Dataset not found.' });
  db.prepare('DELETE FROM datasets WHERE id = ? AND owner_id = ?').run(id, req.customer.id);
  if (row.stored_filename) fs.rmSync(path.join(UPLOAD_DIR, row.stored_filename), { force: true });
  if (row.processed_filename) fs.rmSync(path.join(PROCESSED_DIR, row.processed_filename), { force: true });
  if (req.customer.active_dataset_id === id) {
    db.prepare('UPDATE customers SET active_dataset_id = NULL WHERE id = ?').run(req.customer.id);
  }
  res.json({ ok: true });
});

app.get('/api/datasets/:id/download/:fmt', requireCustomer, (req, res) => {
  const id = Number(req.params.id);
  const fmt = req.params.fmt === 'excel' ? 'excel' : 'csv';
  const row = db.prepare('SELECT * FROM datasets WHERE id = ? AND owner_id = ?').get(id, req.customer.id);
  if (!row || !row.processed_filename) return res.status(404).json({ error: 'Cleaned dataset not found.' });
  const rows = engine.loadProcessed(path.join(PROCESSED_DIR, row.processed_filename));
  const stem = path.parse(row.original_filename).name || 'dataset';
  if (fmt === 'excel') {
    const buf = engine.rowsToExcelBuffer(rows, 'Cleaned Sales');
    res.setHeader('Content-Type', 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet');
    res.setHeader('Content-Disposition', `attachment; filename="${stem}_cleaned.xlsx"`);
    return res.send(buf);
  }
  const buf = engine.rowsToCsvBuffer(rows);
  res.setHeader('Content-Type', 'text/csv; charset=utf-8');
  res.setHeader('Content-Disposition', `attachment; filename="${stem}_cleaned.csv"`);
  return res.send(buf);
});

// ---------- Dashboard, Analytics, Insights ----------
app.get('/api/dashboard', requireCustomer, (req, res) => {
  const { dataset, rows } = loadActive(req.customer.id);
  if (!dataset || !rows) return res.json(noDatasetPayload());
  const filters = {
    start: req.query.start || '',
    end: req.query.end || '',
    category: req.query.category || '',
    product: req.query.product || '',
  };
  const filtered = engine.applyFilters(rows, filters);
  const options = engine.filterOptions(rows);
  if (!filtered.length) {
    return res.json({ needs_dataset: false, has_rows: false, dataset: publicDataset(dataset), filters, options, kpis: null, charts: {} });
  }
  res.json({
    needs_dataset: false,
    has_rows: true,
    dataset: publicDataset(dataset),
    filters,
    options,
    kpis: engine.computeKpis(filtered),
    charts: {
      monthly: engine.revenueByPeriod(filtered, 'M'),
      products: engine.topItems(filtered, 'product', 8),
      categories: engine.topItems(filtered, 'category', 8),
      weekday: engine.weekdayRevenue(filtered),
    },
  });
});

app.get('/api/analytics', requireCustomer, (req, res) => {
  const { dataset, rows } = loadActive(req.customer.id);
  if (!dataset || !rows) return res.json(noDatasetPayload());
  const hasQty = rows.some((r) => Number.isFinite(r.quantity));
  const charts = {
    daily: engine.revenueByPeriod(rows, 'D'),
    weekly: engine.revenueByPeriod(rows, 'W'),
    monthly: engine.revenueByPeriod(rows, 'M'),
    weekday: engine.weekdayRevenue(rows),
    distribution: engine.histogramBins(engine.transactionValues(rows)),
    best_selling: engine.topItems(rows, 'product', 10, hasQty ? 'quantity' : 'total_amount'),
    best_selling_metric: hasQty ? 'quantity' : 'revenue',
    product_revenue: engine.topItems(rows, 'product', 10),
    categories: engine.topItems(rows, 'category', 10),
    customer_orders: engine.histogramBins(engine.ordersPerCustomer(rows)),
  };
  res.json({ needs_dataset: false, has_rows: true, dataset: publicDataset(dataset), kpis: engine.computeKpis(rows), charts, notes: [] });
});

app.get('/api/insights', requireCustomer, (req, res) => {
  const { dataset, rows } = loadActive(req.customer.id);
  if (!dataset || !rows) return res.json(noDatasetPayload());
  res.json({ needs_dataset: false, dataset: publicDataset(dataset), items: engine.generateInsights(rows) });
});

app.get('/api/customers', requireCustomer, (req, res) => {
  const { dataset, rows } = loadActive(req.customer.id);
  if (!dataset || !rows) return res.json(noDatasetPayload());
  res.json({ needs_dataset: false, dataset: publicDataset(dataset), ...engine.segmentCustomers(rows, Number(req.query.k) || 4) });
});

app.get('/api/forecasting', requireCustomer, (req, res) => {
  const { dataset, rows } = loadActive(req.customer.id);
  if (!dataset || !rows) return res.json(noDatasetPayload());
  res.json({ needs_dataset: false, dataset: publicDataset(dataset), ...engine.forecastSales(rows, req.query.frequency, req.query.horizon) });
});

app.get('/api/inventory', requireCustomer, (req, res) => {
  const { dataset, rows } = loadActive(req.customer.id);
  if (!dataset || !rows) return res.json(noDatasetPayload());
  const threshold = Math.max(1, Math.min(1000, Number(req.query.threshold) || 15));
  const targetDays = Math.max(7, Math.min(180, Number(req.query.target_days) || 30));
  const inv = loadInventoryRowsFor(dataset);
  const result = engine.analyzeInventory(rows, { threshold, targetDays, inventoryRows: inv.rows, inventorySource: inv.source });
  res.json({ needs_dataset: false, dataset: publicDataset(dataset), threshold, target_days: targetDays, result });
});

app.post('/api/inventory/upload', requireCustomer, upload.single('inventory_file'), (req, res) => {
  const { dataset } = loadActive(req.customer.id);
  if (!dataset) {
    if (req.file) fs.rmSync(req.file.path, { force: true });
    return res.status(400).json({ error: 'Upload or activate a sales dataset first.' });
  }
  if (!req.file) return res.status(400).json({ error: 'Choose an inventory CSV/Excel file.' });
  try {
    const parsed = engine.readDatasetFile(req.file.path, path.extname(req.file.originalname).slice(1));
    setSetting(`inventory_file_${req.customer.id}_${dataset.id}`, req.file.filename);
    res.json({ ok: true, row_count: parsed.rows.length });
  } catch (err) {
    fs.rmSync(req.file.path, { force: true });
    res.status(422).json({ error: err.message });
  }
});

app.get('/api/profitability', requireCustomer, (req, res) => {
  const { dataset, rows } = loadActive(req.customer.id);
  if (!dataset || !rows) return res.json(noDatasetPayload());
  res.json({ needs_dataset: false, dataset: publicDataset(dataset), result: engine.analyzeProfitability(rows) });
});

app.get('/api/basket', requireCustomer, (req, res) => {
  const { dataset, rows } = loadActive(req.customer.id);
  if (!dataset || !rows) return res.json(noDatasetPayload());
  const minSupport = Math.max(0.005, Math.min(0.5, Number(req.query.min_support) || 0.01));
  const minConfidence = Math.max(0.05, Math.min(0.95, Number(req.query.min_confidence) || 0.15));
  res.json({ needs_dataset: false, dataset: publicDataset(dataset), result: engine.analyzeBasket(rows, { minSupport, minConfidence }) });
});

app.get('/api/data-quality', requireCustomer, (req, res) => {
  const { dataset, rows } = loadActive(req.customer.id);
  if (!dataset || !rows) return res.json(noDatasetPayload());
  const report = engine.analyzeDataQuality(rows);
  db.prepare('UPDATE datasets SET quality_score = ?, quality_report_json = ? WHERE id = ? AND owner_id = ?').run(report.score, JSON.stringify(report), dataset.id, req.customer.id);
  res.json({ needs_dataset: false, dataset: publicDataset(dataset), report });
});

app.get('/api/anomalies', requireCustomer, (req, res) => {
  const { dataset, rows } = loadActive(req.customer.id);
  if (!dataset || !rows) return res.json(noDatasetPayload());
  res.json({ needs_dataset: false, dataset: publicDataset(dataset), result: engine.detectAnomalies(rows, String(req.query.severity || 'all').toLowerCase()) });
});

app.get('/api/compare', requireCustomer, (req, res) => {
  const ready = db.prepare("SELECT * FROM datasets WHERE owner_id = ? AND status = 'ready' ORDER BY id DESC").all(req.customer.id).map(hydrateDataset);
  const readyIds = new Set(ready.map((d) => d.id));
  const hasA = 'dataset_a' in req.query;
  const hasB = 'dataset_b' in req.query;
  let idA = hasA ? (Number(req.query.dataset_a) || null) : req.customer.compare_dataset_a_id;
  let idB = hasB ? (Number(req.query.dataset_b) || null) : req.customer.compare_dataset_b_id;
  if (idA && !readyIds.has(idA)) idA = null;
  if (idB && !readyIds.has(idB)) idB = null;
  if (hasA || hasB) {
    db.prepare('UPDATE customers SET compare_dataset_a_id = ?, compare_dataset_b_id = ? WHERE id = ?').run(idA, idB, req.customer.id);
  }
  let error = null;
  let result = null;
  if (idA && idB && idA === idB) error = 'Please choose two different datasets.';
  else if (idA && idB) {
    const a = ready.find((d) => d.id === idA);
    const b = ready.find((d) => d.id === idB);
    result = engine.compareDatasets(
      a.original_filename,
      engine.loadProcessed(path.join(PROCESSED_DIR, a.processed_filename)),
      b.original_filename,
      engine.loadProcessed(path.join(PROCESSED_DIR, b.processed_filename))
    );
  }
  res.json({ datasets: ready.map(publicDataset), id_a: idA, id_b: idB, error, result });
});

app.post('/api/compare/reset', requireCustomer, (req, res) => {
  db.prepare('UPDATE customers SET compare_dataset_a_id = NULL, compare_dataset_b_id = NULL WHERE id = ?').run(req.customer.id);
  res.json({ ok: true });
});

app.get('/api/simulator', requireCustomer, (req, res) => {
  const { dataset, rows } = loadActive(req.customer.id);
  if (!dataset || !rows) return res.json(noDatasetPayload());
  const result = engine.runSimulation(rows, {
    price_pct: Number(req.query.price_pct) || 0,
    volume_pct: Number(req.query.volume_pct) || 0,
    cost_pct: Number(req.query.cost_pct) || 0,
    demand_pct: Number(req.query.demand_pct) || 0,
    customer_pct: Number(req.query.customer_pct) || 0,
  });
  res.json({ needs_dataset: false, dataset: publicDataset(dataset), result });
});

app.get('/api/market-reference', requireCustomer, (req, res) => {
  const saved = getSetting(`market_ref_${req.customer.id}`);
  if (!saved || !fs.existsSync(path.join(UPLOAD_DIR, saved))) {
    return res.json({ ref_info: { status: 'missing', warning: 'No public Ethiopian market-price reference CSV uploaded yet.' }, comparison: { matches: [] } });
  }
  try {
    const parsed = engine.readDatasetFile(path.join(UPLOAD_DIR, saved), 'csv');
    return res.json({ ref_info: { status: 'ok', rows: parsed.rows.length, latest_date: 'Uploaded' }, comparison: { matches: [] } });
  } catch {
    return res.json({ ref_info: { status: 'error', warning: 'Could not read reference file.' }, comparison: { matches: [] } });
  }
});

app.post('/api/market-reference/upload', requireCustomer, upload.single('reference_file'), (req, res) => {
  if (!req.file) return res.status(400).json({ error: 'Please upload a valid .csv reference file.' });
  try {
    const parsed = engine.readDatasetFile(req.file.path, 'csv');
    setSetting(`market_ref_${req.customer.id}`, req.file.filename);
    res.json({ ok: true, ref_info: { status: 'ok', rows: parsed.rows.length } });
  } catch (err) {
    fs.rmSync(req.file.path, { force: true });
    res.status(422).json({ error: err.message });
  }
});

// ---------- Notifications ----------
app.get('/api/notifications', requireCustomer, (req, res) => {
  const items = db.prepare('SELECT * FROM notifications WHERE owner_id = ? ORDER BY id DESC LIMIT 60').all(req.customer.id);
  res.json({ items, unread_count: countUnread(req.customer.id) });
});

app.post('/api/notifications/:id/read', requireCustomer, (req, res) => {
  db.prepare('UPDATE notifications SET is_read = 1 WHERE id = ? AND owner_id = ?').run(Number(req.params.id), req.customer.id);
  res.json({ ok: true });
});

app.post('/api/notifications/read-all', requireCustomer, (req, res) => {
  db.prepare('UPDATE notifications SET is_read = 1 WHERE owner_id = ?').run(req.customer.id);
  res.json({ ok: true });
});

app.delete('/api/notifications/:id', requireCustomer, (req, res) => {
  db.prepare('DELETE FROM notifications WHERE id = ? AND owner_id = ?').run(Number(req.params.id), req.customer.id);
  res.json({ ok: true });
});

// ---------- Scheduler ----------
app.get('/api/scheduler', requireCustomer, (req, res) => {
  const schedules = db.prepare('SELECT * FROM schedules WHERE owner_id = ? ORDER BY id DESC').all(req.customer.id);
  const datasets = db.prepare("SELECT * FROM datasets WHERE owner_id = ? AND status = 'ready' ORDER BY id DESC").all(req.customer.id).map((r) => publicDataset(hydrateDataset(r)));
  const reports = db.prepare('SELECT * FROM reports WHERE owner_id = ? ORDER BY id DESC LIMIT 20').all(req.customer.id);
  res.json({
    schedules,
    datasets,
    reports,
    export_types: engine.EXPORT_GROUPS.flatMap((g) => g.items.map((i) => i.key)),
  });
});

app.post('/api/scheduler', requireCustomer, (req, res) => {
  const { dataset_id, report_type = 'summary', format = 'pdf', frequency = 'weekly', run_time = '08:00' } = req.body || {};
  db.prepare('INSERT INTO schedules (owner_id, dataset_id, report_type, format, frequency, run_time, next_run_at) VALUES (?, ?, ?, ?, ?, ?, ?)').run(
    req.customer.id,
    dataset_id ? Number(dataset_id) : null,
    report_type,
    ['csv', 'excel', 'pdf'].includes(format) ? format : 'pdf',
    ['daily', 'weekly', 'monthly'].includes(frequency) ? frequency : 'weekly',
    String(run_time || '08:00'),
    new Date(Date.now() + 86400000).toISOString()
  );
  res.status(201).json({ ok: true });
});

app.post('/api/scheduler/:id/toggle', requireCustomer, (req, res) => {
  const id = Number(req.params.id);
  const row = db.prepare('SELECT status FROM schedules WHERE id = ? AND owner_id = ?').get(id, req.customer.id);
  if (!row) return res.status(404).json({ error: 'Schedule not found.' });
  const next = row.status === 'active' ? 'paused' : 'active';
  db.prepare('UPDATE schedules SET status = ? WHERE id = ? AND owner_id = ?').run(next, id, req.customer.id);
  res.json({ ok: true, status: next });
});

app.post('/api/scheduler/:id/run', requireCustomer, (req, res) => {
  const id = Number(req.params.id);
  const row = db.prepare('SELECT * FROM schedules WHERE id = ? AND owner_id = ?').get(id, req.customer.id);
  if (!row) return res.status(404).json({ error: 'Schedule not found.' });
  const fname = `MarketMind_${row.report_type}_${Date.now()}.${row.format === 'excel' ? 'xlsx' : row.format}`;
  db.prepare('INSERT INTO reports (owner_id, dataset_id, report_type, format, filename) VALUES (?, ?, ?, ?, ?)').run(req.customer.id, row.dataset_id, row.report_type, row.format, fname);
  db.prepare("UPDATE schedules SET last_run_at = datetime('now') WHERE id = ?").run(id);
  createNotification(req.customer.id, { category: 'report', title: 'Scheduled Report Generated', message: `Created ${fname}`, severity: 'success' });
  res.json({ ok: true, message: fname });
});

app.delete('/api/scheduler/:id', requireCustomer, (req, res) => {
  db.prepare('DELETE FROM schedules WHERE id = ? AND owner_id = ?').run(Number(req.params.id), req.customer.id);
  res.json({ ok: true });
});

// ---------- Reports & Exports ----------
app.get('/api/exports', requireCustomer, (req, res) => {
  const { dataset, rows } = loadActive(req.customer.id);
  if (!dataset || !rows) return res.json(noDatasetPayload());
  const reports = db.prepare('SELECT * FROM reports WHERE owner_id = ? ORDER BY id DESC LIMIT 20').all(req.customer.id);
  res.json({ needs_dataset: false, dataset: publicDataset(dataset), export_groups: engine.EXPORT_GROUPS, reports });
});

function sendReport(res, customer, dataset, rows, reportType, fmt) {
  const dataRows = engine.buildExportRows(reportType, rows);
  const fname = `MarketMind_${reportType}_Report.${fmt === 'excel' ? 'xlsx' : fmt}`;
  db.prepare('INSERT INTO reports (owner_id, dataset_id, report_type, format, filename) VALUES (?, ?, ?, ?, ?)').run(customer.id, dataset.id, reportType, fmt, fname);
  if (fmt === 'excel') {
    const buf = engine.rowsToExcelBuffer(dataRows, reportType);
    res.setHeader('Content-Type', 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet');
    res.setHeader('Content-Disposition', `attachment; filename="${fname}"`);
    return res.send(buf);
  }
  if (fmt === 'pdf') {
    const k = engine.computeKpis(rows);
    const lines = [
      `Business: ${customer.business_name}`,
      `Dataset: ${dataset.original_filename}`,
      `Generated: ${new Date().toISOString().slice(0, 19).replace('T', ' ')} UTC`,
      `Net Revenue: ${customer.preferred_currency || 'ETB'} ${k.revenue.toLocaleString()}`,
      `Transactions: ${k.transactions.toLocaleString()} | Avg Basket: ${k.average_transaction.toLocaleString()}`,
      '--------------------------------------------------------------------',
      ...dataRows.slice(0, 35).map((r) => Object.entries(r).map(([a, b]) => `${a}: ${b}`).join(' | ')),
    ];
    const buf = engine.buildSimplePdfBuffer(`MarketMind ${reportType.toUpperCase()} Report`, lines);
    res.setHeader('Content-Type', 'application/pdf');
    res.setHeader('Content-Disposition', `attachment; filename="${fname}"`);
    return res.send(buf);
  }
  const buf = engine.rowsToCsvBuffer(dataRows);
  res.setHeader('Content-Type', 'text/csv; charset=utf-8');
  res.setHeader('Content-Disposition', `attachment; filename="${fname}"`);
  return res.send(buf);
}

app.get('/api/exports/download/:reportType/:fmt', requireCustomer, (req, res) => {
  const { dataset, rows } = loadActive(req.customer.id);
  if (!dataset || !rows) return res.status(400).json({ error: 'No active dataset available.' });
  const fmt = ['csv', 'excel', 'pdf'].includes(req.params.fmt) ? req.params.fmt : 'csv';
  sendReport(res, req.customer, dataset, rows, req.params.reportType, fmt);
});

app.get('/api/reports/export/:fmt', requireCustomer, (req, res) => {
  const { dataset, rows } = loadActive(req.customer.id);
  if (!dataset || !rows) return res.status(400).json({ error: 'No active dataset available.' });
  const fmt = ['csv', 'excel', 'pdf'].includes(req.params.fmt) ? req.params.fmt : 'pdf';
  sendReport(res, req.customer, dataset, rows, String(req.query.type || 'summary'), fmt);
});

app.use((req, res) => {
  res.status(404).json({
    error: `Route not found: ${req.method} ${req.originalUrl}`,
    health: '/api/health',
  });
});

app.use((err, _req, res, _next) => {
  console.error('[API Error]', err);
  res.status(err.status || 500).json({ error: err.message || 'Internal server error.' });
});

if (require.main === module && !process.env.VERCEL) {
  app.listen(PORT, HOST, () => {
    console.log(`MarketMind Node.js API running at http://${HOST}:${PORT}`);
  });
}

module.exports = app;
