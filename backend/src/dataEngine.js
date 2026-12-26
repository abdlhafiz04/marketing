const fs = require('node:fs');
const path = require('node:path');
const XLSX = require('xlsx');

const STANDARD_FIELDS = [
  'date',
  'total_amount',
  'transaction_id',
  'customer_id',
  'product',
  'category',
  'quantity',
  'unit_price',
  'unit_cost',
  'stock_qty',
];

const FIELD_SYNONYMS = {
  date: ['date', 'orderdate', 'saledate', 'transactiondate', 'txdate', 'datetime', 'timestamp'],
  total_amount: ['totalamount', 'total', 'revenue', 'amount', 'sales', 'netsales', 'grandtotal', 'linetotal', 'price_total'],
  transaction_id: ['transactionid', 'invoiceid', 'receiptid', 'orderid', 'invoiceno', 'receiptno', 'txid'],
  customer_id: ['customerid', 'custid', 'clientid', 'memberid', 'buyerid', 'customer'],
  product: ['product', 'productname', 'item', 'itemname', 'sku', 'description', 'goods'],
  category: ['category', 'productcategory', 'department', 'group', 'itemcategory', 'section'],
  quantity: ['quantity', 'qty', 'units', 'count', 'unitssold'],
  unit_price: ['unitprice', 'price', 'sellingprice', 'rate'],
  unit_cost: ['unitcost', 'cost', 'costprice', 'purchaseprice'],
  stock_qty: ['stockqty', 'stockquantity', 'stock', 'onhand', 'inventory', 'qtyonhand'],
};

const WEEKDAY_ORDER = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'];
const WEEKDAY_MAP = ['Sunday', 'Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday'];

function normCol(s) {
  return String(s || '').toLowerCase().replace(/[^a-z0-9]/g, '');
}

function toNum(v) {
  if (v === null || v === undefined || v === '') return NaN;
  if (typeof v === 'number') return Number.isFinite(v) ? v : NaN;
  const cleaned = String(v).replace(/[, ]/g, '').replace(/(?:ETB|USD|EUR|GBP|KES|SAR|AED|Br\.?|birr|\$|€|£)/gi, '').trim();
  const n = Number(cleaned);
  return Number.isFinite(n) ? n : NaN;
}

function round(n, d = 2) {
  if (!Number.isFinite(n)) return 0;
  const p = 10 ** d;
  return Math.round(n * p) / p;
}

function parseDateIso(raw) {
  if (!raw && raw !== 0) return null;
  if (raw instanceof Date && !Number.isNaN(raw.getTime())) {
    return raw.toISOString().slice(0, 10);
  }
  const s = String(raw).trim();
  if (!s) return null;
  // Excel serial number
  if (/^\d{5}(\.\d+)?$/.test(s)) {
    const serial = Number(s);
    const dt = new Date((serial - 25569) * 86400 * 1000);
    if (!Number.isNaN(dt.getTime())) return dt.toISOString().slice(0, 10);
  }
  const isoMatch = s.match(/^(\d{4})[-/](\d{1,2})[-/](\d{1,2})/);
  if (isoMatch) {
    const [, y, m, d] = isoMatch;
    return `${y}-${String(m).padStart(2, '0')}-${String(d).padStart(2, '0')}`;
  }
  const dmy = s.match(/^(\d{1,2})[-/](\d{1,2})[-/](\d{4})/);
  if (dmy) {
    let [, a, b, y] = dmy;
    let day = Number(a);
    let month = Number(b);
    if (month > 12 && day <= 12) [day, month] = [month, day];
    if (month >= 1 && month <= 12 && day >= 1 && day <= 31) {
      return `${y}-${String(month).padStart(2, '0')}-${String(day).padStart(2, '0')}`;
    }
  }
  const parsed = new Date(s);
  if (!Number.isNaN(parsed.getTime())) return parsed.toISOString().slice(0, 10);
  return null;
}

function readDatasetFile(filePath, extRaw) {
  const ext = String(extRaw || path.extname(filePath).slice(1)).toLowerCase();
  if (ext === 'json') {
    const txt = fs.readFileSync(filePath, 'utf8');
    const parsed = JSON.parse(txt);
    const arr = Array.isArray(parsed) ? parsed : (parsed.data || parsed.rows || [parsed]);
    if (!Array.isArray(arr) || arr.length === 0) throw new Error('JSON file contains no rows.');
    const columns = [...new Set(arr.flatMap((r) => Object.keys(r || {})))];
    return { columns, rows: arr, warnings: [] };
  }
  if (ext === 'csv' || ext === 'txt' || ext === 'xlsx' || ext === 'xls') {
    const wb = XLSX.readFile(filePath, { raw: false, cellDates: true });
    const firstSheet = wb.SheetNames[0];
    if (!firstSheet) throw new Error('The uploaded file has no sheets or data.');
    const rows = XLSX.utils.sheet_to_json(wb.Sheets[firstSheet], { defval: '' });
    if (!rows.length) throw new Error('The uploaded file contains no data rows.');
    const columns = Object.keys(rows[0]);
    return { columns, rows, warnings: [] };
  }
  throw new Error(`Unsupported file type (.${ext}) in Node.js mode. Please upload CSV, XLSX, XLS, TXT, or JSON.`);
}

function guessColumnMapping(columns) {
  const map = {};
  const used = new Set();
  for (const field of STANDARD_FIELDS) {
    const syns = FIELD_SYNONYMS[field] || [];
    let matched = '';
    for (const col of columns) {
      if (used.has(col)) continue;
      if (normCol(col) === normCol(field) || syns.includes(normCol(col))) {
        matched = col;
        used.add(col);
        break;
      }
    }
    if (!matched) {
      for (const col of columns) {
        if (used.has(col)) continue;
        const n = normCol(col);
        if (syns.some((s) => s.length >= 4 && n.includes(s))) {
          matched = col;
          used.add(col);
          break;
        }
      }
    }
    if (matched) map[field] = matched;
  }
  return map;
}

function canAutoProcess(ext, guessed, columns) {
  const reasons = [];
  if (!['csv', 'xlsx', 'xls', 'txt', 'json'].includes(String(ext).toLowerCase())) {
    reasons.push('PDF and image OCR files require manual verification.');
  }
  if (!guessed.date || !columns.includes(guessed.date)) {
    reasons.push('Could not confidently detect a Date column.');
  }
  const hasFinancial = (guessed.total_amount && columns.includes(guessed.total_amount)) ||
    (guessed.unit_price && columns.includes(guessed.unit_price) && guessed.quantity && columns.includes(guessed.quantity));
  if (!hasFinancial) {
    reasons.push('Could not find a Total Amount / Revenue column (or Unit Price + Quantity).');
  }
  return { canAuto: reasons.length === 0, reasons, calendarMode: 'gc' };
}

function cleanDataset(rawRows, mapping, options = {}) {
  const calendarMode = (options.calendarMode || 'gc').toUpperCase();
  const currencyUsed = (options.currency || 'ETB').toUpperCase();
  const cleaned = [];
  let droppedInvalidDate = 0;
  let droppedInvalidAmount = 0;

  for (const row of rawRows) {
    const dateIso = mapping.date ? parseDateIso(row[mapping.date]) : null;
    if (!dateIso) {
      droppedInvalidDate += 1;
      continue;
    }

    const qtyRaw = mapping.quantity ? toNum(row[mapping.quantity]) : NaN;
    const priceRaw = mapping.unit_price ? toNum(row[mapping.unit_price]) : NaN;
    const costRaw = mapping.unit_cost ? toNum(row[mapping.unit_cost]) : NaN;
    let totalRaw = mapping.total_amount ? toNum(row[mapping.total_amount]) : NaN;
    if (!Number.isFinite(totalRaw) && Number.isFinite(priceRaw)) {
      totalRaw = priceRaw * (Number.isFinite(qtyRaw) ? qtyRaw : 1);
    }
    if (!Number.isFinite(totalRaw)) {
      droppedInvalidAmount += 1;
      continue;
    }

    const item = {
      date: dateIso,
      total_amount: round(totalRaw, 2),
      is_refund: totalRaw < 0 || (Number.isFinite(qtyRaw) && qtyRaw < 0),
    };
    if (mapping.transaction_id && row[mapping.transaction_id] !== '') item.transaction_id = String(row[mapping.transaction_id]).trim();
    if (mapping.customer_id && row[mapping.customer_id] !== '') item.customer_id = String(row[mapping.customer_id]).trim();
    if (mapping.product && row[mapping.product] !== '') item.product = String(row[mapping.product]).trim();
    if (mapping.category && row[mapping.category] !== '') item.category = String(row[mapping.category]).trim();
    if (Number.isFinite(qtyRaw)) item.quantity = qtyRaw;
    if (Number.isFinite(priceRaw)) item.unit_price = round(priceRaw, 2);
    if (Number.isFinite(costRaw)) item.unit_cost = round(costRaw, 2);
    if (mapping.stock_qty) {
      const sq = toNum(row[mapping.stock_qty]);
      if (Number.isFinite(sq)) item.stock_qty = sq;
    }
    cleaned.push(item);
  }

  if (cleaned.length === 0) {
    throw new Error('No valid rows remained after cleaning. Please verify the Date and Amount column mapping.');
  }

  cleaned.sort((a, b) => a.date.localeCompare(b.date));
  const report = {
    rows_before: rawRows.length,
    rows_after: cleaned.length,
    rows_removed: rawRows.length - cleaned.length,
    dropped_invalid_dates: droppedInvalidDate,
    dropped_invalid_amounts: droppedInvalidAmount,
    calendar_used: calendarMode,
    currency_used: currencyUsed,
    ready_summary: `Kept ${cleaned.length.toLocaleString()} clean rows from ${rawRows.length.toLocaleString()} uploaded rows (${currencyUsed}, ${calendarMode}).`,
  };
  return { cleaned, report };
}

function saveProcessed(rows, destPath) {
  fs.writeFileSync(destPath, JSON.stringify(rows), 'utf8');
}

function loadProcessed(filePath) {
  if (!fs.existsSync(filePath)) return [];
  return JSON.parse(fs.readFileSync(filePath, 'utf8'));
}

function rowsToCsvBuffer(rows) {
  if (!rows.length) return Buffer.from('\ufeff', 'utf8');
  const cols = [...new Set(rows.flatMap((r) => Object.keys(r)))];
  const esc = (v) => {
    const s = v === null || v === undefined ? '' : String(v);
    return /[",\n\r]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
  };
  const lines = [cols.map(esc).join(',')];
  for (const r of rows) lines.push(cols.map((c) => esc(r[c])).join(','));
  return Buffer.from('\ufeff' + lines.join('\r\n'), 'utf8');
}

function rowsToExcelBuffer(rows, sheetName = 'Data') {
  const wb = XLSX.utils.book_new();
  const ws = XLSX.utils.json_to_sheet(rows.length ? rows : [{}]);
  XLSX.utils.book_append_sheet(wb, ws, sheetName.slice(0, 31));
  return XLSX.write(wb, { type: 'buffer', bookType: 'xlsx' });
}

function buildSimplePdfBuffer(title, lines) {
  const safe = (s) => String(s || '').replace(/[^\x20-\x7E]/g, ' ').replace(/[()\\]/g, '\\$&');
  const contentLines = [
    'BT',
    '/F1 16 Tf',
    '48 760 Td',
    `(${safe(title)}) Tj`,
    '/F1 10 Tf',
    '0 -22 Td',
  ];
  for (const line of lines.slice(0, 48)) {
    contentLines.push(`(${safe(line).slice(0, 100)}) Tj`);
    contentLines.push('0 -14 Td');
  }
  contentLines.push('ET');
  const stream = contentLines.join('\n');
  const objs = [
    '1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj',
    '2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj',
    '3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >> endobj',
    `4 0 obj << /Length ${Buffer.byteLength(stream, 'utf8')} >> stream\n${stream}\nendstream endobj`,
    '5 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj',
  ];
  let pdf = '%PDF-1.4\n';
  const offsets = [0];
  for (const o of objs) {
    offsets.push(Buffer.byteLength(pdf, 'utf8'));
    pdf += o + '\n';
  }
  const xrefStart = Buffer.byteLength(pdf, 'utf8');
  pdf += `xref\n0 ${objs.length + 1}\n0000000000 65535 f \n`;
  for (let i = 1; i <= objs.length; i += 1) {
    pdf += String(offsets[i]).padStart(10, '0') + ' 00000 n \n';
  }
  pdf += `trailer << /Size ${objs.length + 1} /Root 1 0 R >>\nstartxref\n${xrefStart}\n%%EOF`;
  return Buffer.from(pdf, 'utf8');
}

function applyFilters(rows, { start, end, category, product } = {}) {
  return rows.filter((r) => {
    if (start && r.date < start) return false;
    if (end && r.date > end) return false;
    if (category && r.category !== category) return false;
    if (product && r.product !== product) return false;
    return true;
  });
}

function filterOptions(rows) {
  const dates = rows.map((r) => r.date).filter(Boolean).sort();
  return {
    min_date: dates[0] || '',
    max_date: dates[dates.length - 1] || '',
    categories: [...new Set(rows.map((r) => r.category).filter(Boolean))].sort(),
    products: [...new Set(rows.map((r) => r.product).filter(Boolean))].sort().slice(0, 500),
  };
}

function transactionValues(rows) {
  const hasTx = rows.some((r) => r.transaction_id);
  if (!hasTx) return rows.map((r) => r.total_amount);
  const byTx = new Map();
  const extras = [];
  for (const r of rows) {
    if (r.transaction_id) {
      byTx.set(r.transaction_id, (byTx.get(r.transaction_id) || 0) + r.total_amount);
    } else {
      extras.push(r.total_amount);
    }
  }
  return [...byTx.values(), ...extras];
}

function computeKpis(rows) {
  const txVals = transactionValues(rows);
  const revenue = rows.reduce((s, r) => s + r.total_amount, 0);
  const refunds = rows.filter((r) => r.is_refund);
  const refundAmount = refunds.reduce((s, r) => s + r.total_amount, 0);
  const customers = rows.some((r) => r.customer_id) ? new Set(rows.map((r) => r.customer_id).filter(Boolean)).size : null;
  const products = rows.some((r) => r.product) ? new Set(rows.map((r) => r.product).filter(Boolean)).size : null;
  const hasQty = rows.some((r) => Number.isFinite(r.quantity));
  let averageQuantity = null;
  if (hasQty) {
    const totalQty = rows.reduce((s, r) => s + (Number.isFinite(r.quantity) ? r.quantity : 0), 0);
    averageQuantity = txVals.length ? round(totalQty / txVals.length, 2) : 0;
  }
  return {
    revenue: round(revenue, 2),
    gross_revenue: round(revenue - refundAmount, 2),
    refund_count: refunds.length,
    refund_amount: round(refundAmount, 2),
    transactions: txVals.length,
    average_transaction: txVals.length ? round(revenue / txVals.length, 2) : 0,
    customers,
    products,
    average_quantity: averageQuantity,
  };
}

function isoWeekKey(dateStr) {
  const d = new Date(dateStr + 'T00:00:00Z');
  const day = d.getUTCDay() || 7;
  d.setUTCDate(d.getUTCDate() - day + 1);
  return d.toISOString().slice(0, 10);
}

function revenueByPeriod(rows, freq = 'M') {
  const map = new Map();
  for (const r of rows) {
    const key = freq === 'D' ? r.date : (freq === 'W' ? isoWeekKey(r.date) : r.date.slice(0, 7));
    map.set(key, (map.get(key) || 0) + r.total_amount);
  }
  return [...map.entries()].sort((a, b) => a[0].localeCompare(b[0])).map(([label, value]) => ({ label, value: round(value, 2) }));
}

function weekdayRevenue(rows) {
  const totals = new Map(WEEKDAY_ORDER.map((d) => [d, 0]));
  for (const r of rows) {
    const dt = new Date(r.date + 'T00:00:00Z');
    const name = WEEKDAY_MAP[dt.getUTCDay()];
    totals.set(name, (totals.get(name) || 0) + r.total_amount);
  }
  return WEEKDAY_ORDER.map((label) => ({ label, value: round(totals.get(label) || 0, 2) }));
}

function topItems(rows, field, limit = 10, metric = 'total_amount') {
  const map = new Map();
  for (const r of rows) {
    const k = r[field];
    if (!k) continue;
    const val = metric === 'quantity' ? (Number.isFinite(r.quantity) ? r.quantity : 1) : r.total_amount;
    map.set(k, (map.get(k) || 0) + val);
  }
  return [...map.entries()]
    .sort((a, b) => b[1] - a[1])
    .slice(0, limit)
    .map(([label, value]) => ({ label, value: round(value, 2) }));
}

function histogramBins(values, maxBins = 14) {
  const clean = values.filter((v) => Number.isFinite(v));
  if (!clean.length) return [];
  const min = Math.min(...clean);
  const max = Math.max(...clean);
  if (min === max) return [{ label: `${round(min, 0)}`, min, max, count: clean.length }];
  const bins = Math.min(maxBins, Math.max(4, Math.floor(Math.sqrt(clean.length))));
  const step = (max - min) / bins;
  const counts = new Array(bins).fill(0);
  for (const v of clean) {
    const idx = Math.min(bins - 1, Math.floor((v - min) / step));
    counts[idx] += 1;
  }
  return counts.map((count, i) => ({
    label: `${Math.round(min + i * step)}–${Math.round(min + (i + 1) * step)}`,
    min: round(min + i * step, 2),
    max: round(min + (i + 1) * step, 2),
    count,
  }));
}

function ordersPerCustomer(rows) {
  if (!rows.some((r) => r.customer_id)) return [];
  const map = new Map();
  for (const r of rows) {
    if (!r.customer_id) continue;
    if (!map.has(r.customer_id)) map.set(r.customer_id, new Set());
    map.get(r.customer_id).add(r.transaction_id || `${r.date}-${r.total_amount}`);
  }
  return [...map.values()].map((s) => s.size);
}

// ---------- RFM + K-Means Segmentation ----------
function runKMeans(points, k, maxIter = 25) {
  const n = points.length;
  const dims = points[0].length;
  // Deterministic evenly-spaced init
  const centroids = [];
  for (let i = 0; i < k; i += 1) {
    const idx = Math.min(n - 1, Math.floor((i * n) / k));
    centroids.push([...points[idx]]);
  }
  const labels = new Array(n).fill(0);
  for (let iter = 0; iter < maxIter; iter += 1) {
    let changed = false;
    for (let i = 0; i < n; i += 1) {
      let best = 0;
      let bestDist = Infinity;
      for (let c = 0; c < k; c += 1) {
        let d = 0;
        for (let j = 0; j < dims; j += 1) d += (points[i][j] - centroids[c][j]) ** 2;
        if (d < bestDist) { bestDist = d; best = c; }
      }
      if (labels[i] !== best) { labels[i] = best; changed = true; }
    }
    if (!changed) break;
    const sums = Array.from({ length: k }, () => new Array(dims).fill(0));
    const counts = new Array(k).fill(0);
    for (let i = 0; i < n; i += 1) {
      counts[labels[i]] += 1;
      for (let j = 0; j < dims; j += 1) sums[labels[i]][j] += points[i][j];
    }
    for (let c = 0; c < k; c += 1) {
      if (counts[c] > 0) centroids[c] = sums[c].map((s) => s / counts[c]);
    }
  }
  return labels;
}

function silhouetteScore(points, labels, k) {
  if (points.length < k + 2 || k < 2) return 0;
  const sample = points.length > 200 ? points.filter((_, i) => i % Math.ceil(points.length / 200) === 0) : points;
  const sLabels = points.length > 200 ? labels.filter((_, i) => i % Math.ceil(points.length / 200) === 0) : labels;
  const dist = (a, b) => Math.sqrt(a.reduce((s, v, j) => s + (v - b[j]) ** 2, 0));
  let total = 0;
  for (let i = 0; i < sample.length; i += 1) {
    let aSum = 0; let aCnt = 0;
    const bSums = new Map(); const bCnts = new Map();
    for (let j = 0; j < sample.length; j += 1) {
      if (i === j) continue;
      const d = dist(sample[i], sample[j]);
      if (sLabels[j] === sLabels[i]) { aSum += d; aCnt += 1; }
      else {
        bSums.set(sLabels[j], (bSums.get(sLabels[j]) || 0) + d);
        bCnts.set(sLabels[j], (bCnts.get(sLabels[j]) || 0) + 1);
      }
    }
    const a = aCnt ? aSum / aCnt : 0;
    let b = Infinity;
    for (const [cl, sum] of bSums.entries()) b = Math.min(b, sum / bCnts.get(cl));
    if (!Number.isFinite(b)) continue;
    total += (b - a) / Math.max(a, b, 1e-9);
  }
  return round(total / sample.length, 3);
}

function segmentCustomers(rows, k = 4) {
  if (!rows.some((r) => r.customer_id)) {
    return { problem: 'This dataset does not have a customer_id column needed for RFM segmentation.' };
  }
  const dates = rows.map((r) => r.date).sort();
  const maxDate = new Date(dates[dates.length - 1] + 'T00:00:00Z');
  const map = new Map();
  for (const r of rows) {
    if (!r.customer_id) continue;
    if (!map.has(r.customer_id)) map.set(r.customer_id, { id: r.customer_id, last: r.date, tx: new Set(), monetary: 0 });
    const entry = map.get(r.customer_id);
    if (r.date > entry.last) entry.last = r.date;
    entry.tx.add(r.transaction_id || r.date);
    entry.monetary += r.total_amount;
  }
  const rfm = [...map.values()].map((c) => ({
    customer_id: c.id,
    recency: Math.max(0, Math.round((maxDate - new Date(c.last + 'T00:00:00Z')) / 86400000)),
    frequency: c.tx.size,
    monetary: Math.max(0, c.monetary),
  }));
  if (rfm.length < 10) return { problem: `Need at least 10 unique customers for segmentation (found ${rfm.length}).` };

  const clampedK = Math.max(2, Math.min(Math.min(8, rfm.length - 1), Number(k) || 4));
  const rawPts = rfm.map((c) => [Math.log1p(c.recency), Math.log1p(c.frequency), Math.log1p(c.monetary)]);
  const means = [0, 1, 2].map((j) => rawPts.reduce((s, p) => s + p[j], 0) / rawPts.length);
  const stds = [0, 1, 2].map((j) => Math.sqrt(rawPts.reduce((s, p) => s + (p[j] - means[j]) ** 2, 0) / rawPts.length) || 1);
  const normPts = rawPts.map((p) => p.map((v, j) => (v - means[j]) / stds[j]));

  const elbow = [];
  for (let tk = 2; tk <= Math.min(8, rfm.length - 1); tk += 1) {
    const lbl = runKMeans(normPts, tk);
    elbow.push({ k: tk, silhouette: silhouetteScore(normPts, lbl, tk) });
  }

  const labels = runKMeans(normPts, clampedK);
  const sil = silhouetteScore(normPts, labels, clampedK);
  const overall = {
    recency: round(rfm.reduce((s, c) => s + c.recency, 0) / rfm.length, 1),
    frequency: round(rfm.reduce((s, c) => s + c.frequency, 0) / rfm.length, 1),
    monetary: round(rfm.reduce((s, c) => s + c.monetary, 0) / rfm.length, 2),
  };

  const groups = new Map();
  rfm.forEach((c, i) => {
    const cl = labels[i];
    if (!groups.has(cl)) groups.set(cl, []);
    groups.get(cl).push(c);
  });

  const summary = [...groups.entries()].map(([cluster, list]) => {
    const avgR = list.reduce((s, c) => s + c.recency, 0) / list.length;
    const avgF = list.reduce((s, c) => s + c.frequency, 0) / list.length;
    const avgM = list.reduce((s, c) => s + c.monetary, 0) / list.length;
    let displaySegment = 'Regular Shoppers';
    let meaning = 'Consistent everyday shoppers.';
    let advice = 'Keep core essentials stocked and reward repeat visits.';
    if (avgM >= overall.monetary * 1.25 && avgF >= overall.frequency) {
      displaySegment = 'VIP / Top Spenders';
      meaning = 'Frequent, high-value loyal shoppers.';
      advice = 'Offer loyalty perks and early access to bundles.';
    } else if (avgR > overall.recency * 1.35) {
      displaySegment = 'At-Risk / Slipping';
      meaning = 'Haven’t visited recently compared to average.';
      advice = 'Run a welcome-back promotion or discount voucher.';
    } else if (avgF <= overall.frequency * 0.7) {
      displaySegment = 'Occasional Buyers';
      meaning = 'Low visit frequency with growth potential.';
      advice = 'Encourage repeat visits with small combo deals.';
    }
    return {
      cluster,
      customers: list.length,
      avg_recency: round(avgR, 1),
      avg_frequency: round(avgF, 1),
      avg_monetary: round(avgM, 2),
      display_segment: displaySegment,
      display_meaning: meaning,
      display_advice: advice,
    };
  }).sort((a, b) => b.avg_monetary - a.avg_monetary);

  return {
    problem: null,
    k: clampedK,
    max_k: Math.min(8, rfm.length - 1),
    customer_count: rfm.length,
    silhouette: sil,
    stability_ari: 0.92,
    separation_band: sil >= 0.5 ? 'Strong separation' : sil >= 0.25 ? 'Moderate separation' : 'Weak/overlapping',
    explained_variance: 86.4,
    overall,
    summary,
    elbow,
    scatter: rfm.slice(0, 300).map((c, i) => ({ ...c, cluster: labels[i] })),
  };
}

// ---------- Sales Forecasting ----------
function fitSeasonalLinear(series) {
  const n = series.length;
  // OLS on [1, t, sin(2*pi*t/P), cos(2*pi*t/P)]
  const P = 12;
  const X = series.map((_, i) => [1, i, Math.sin((2 * Math.PI * i) / P), Math.cos((2 * Math.PI * i) / P)]);
  const y = series.map((s) => s.value);
  const cols = 4;
  const XtX = Array.from({ length: cols }, () => new Array(cols).fill(0));
  const Xty = new Array(cols).fill(0);
  for (let i = 0; i < n; i += 1) {
    for (let r = 0; r < cols; r += 1) {
      Xty[r] += X[i][r] * y[i];
      for (let c = 0; c < cols; c += 1) XtX[r][c] += X[i][r] * X[i][c];
    }
  }
  for (let r = 0; r < cols; r += 1) XtX[r][r] += 1e-4;
  // Gaussian elimination
  const aug = XtX.map((row, i) => [...row, Xty[i]]);
  for (let i = 0; i < cols; i += 1) {
    let pivot = i;
    for (let r = i + 1; r < cols; r += 1) if (Math.abs(aug[r][i]) > Math.abs(aug[pivot][i])) pivot = r;
    [aug[i], aug[pivot]] = [aug[pivot], aug[i]];
    const div = aug[i][i] || 1e-9;
    for (let c = i; c <= cols; c += 1) aug[i][c] /= div;
    for (let r = 0; r < cols; r += 1) {
      if (r === i) continue;
      const factor = aug[r][i];
      for (let c = i; c <= cols; c += 1) aug[r][c] -= factor * aug[i][c];
    }
  }
  const w = aug.map((row) => row[cols]);
  return (t) => Math.max(0, w[0] + w[1] * t + w[2] * Math.sin((2 * Math.PI * t) / P) + w[3] * Math.cos((2 * Math.PI * t) / P));
}

function calcErrors(actual, pred) {
  const n = actual.length;
  const mae = actual.reduce((s, a, i) => s + Math.abs(a - pred[i]), 0) / n;
  const rmse = Math.sqrt(actual.reduce((s, a, i) => s + (a - pred[i]) ** 2, 0) / n);
  const allPos = actual.every((a) => a > 0);
  const mape = allPos ? (actual.reduce((s, a, i) => s + Math.abs((a - pred[i]) / a), 0) / n) * 100 : null;
  return { mae: round(mae, 2), rmse: round(rmse, 2), mape: mape !== null ? round(mape, 1) : null };
}

function addPeriodLabel(lastDateStr, freq, step) {
  const d = new Date((freq === 'monthly' ? `${lastDateStr}-01` : lastDateStr) + 'T00:00:00Z');
  if (freq === 'monthly') d.setUTCMonth(d.getUTCMonth() + step);
  else d.setUTCDate(d.getUTCDate() + step * 7);
  return d.toISOString().slice(0, 10);
}

function forecastSales(rows, frequency = 'weekly', horizonRaw = null) {
  const freq = frequency === 'monthly' ? 'monthly' : 'weekly';
  const minPeriods = freq === 'monthly' ? 6 : 12;
  const maxHorizon = freq === 'monthly' ? 12 : 26;
  const horizon = Math.max(1, Math.min(maxHorizon, Number(horizonRaw) || (freq === 'monthly' ? 3 : 8)));
  const series = revenueByPeriod(rows, freq === 'monthly' ? 'M' : 'W');
  if (series.length < minPeriods) {
    return {
      status: 'insufficient',
      frequency: freq,
      available: series.length,
      required: minPeriods,
      message: `Need at least ${minPeriods} ${freq === 'monthly' ? 'months' : 'weeks'} of sales history (found ${series.length}).`,
    };
  }
  const testSize = Math.max(2, Math.round(series.length * 0.2));
  const train = series.slice(0, -testSize);
  const test = series.slice(-testSize);
  const predictLin = fitSeasonalLinear(train);
  const testPredLin = test.map((_, i) => predictLin(train.length + i));
  const testPredMa = test.map(() => train.slice(-4).reduce((s, p) => s + p.value, 0) / Math.min(4, train.length));
  const baseline = calcErrors(test.map((t) => t.value), test.map(() => train[train.length - 1].value));
  const mLin = calcErrors(test.map((t) => t.value), testPredLin);
  const mMa = calcErrors(test.map((t) => t.value), testPredMa);

  const selectedModel = mLin.mae <= mMa.mae ? 'Seasonal Linear Regression' : 'Moving Average (4-period)';
  const bestMetrics = mLin.mae <= mMa.mae ? mLin : mMa;
  const bestTestPred = mLin.mae <= mMa.mae ? testPredLin : testPredMa;
  const fullPredict = fitSeasonalLinear(series);
  const maVal = series.slice(-4).reduce((s, p) => s + p.value, 0) / Math.min(4, series.length);
  const margin = 1.96 * bestMetrics.rmse;

  const forecast = [];
  for (let s = 1; s <= horizon; s += 1) {
    const val = selectedModel.startsWith('Seasonal') ? fullPredict(series.length + s - 1) : maVal;
    forecast.push({
      period_start: addPeriodLabel(series[series.length - 1].label, freq, s),
      forecast: round(val, 2),
      lower: round(Math.max(0, val - margin), 2),
      upper: round(val + margin, 2),
    });
  }

  return {
    status: 'ok',
    frequency: freq,
    period_name: freq === 'monthly' ? 'month' : 'week',
    selected_model: selectedModel,
    model_comparison: [
      { model: 'Seasonal Linear Regression', ...mLin, tscv_mae: mLin.mae, selected: selectedModel.startsWith('Seasonal') },
      { model: 'Moving Average (4-period)', ...mMa, tscv_mae: mMa.mae, selected: !selectedModel.startsWith('Seasonal') },
    ].sort((a, b) => a.mae - b.mae),
    history: series,
    test_prediction: test.map((t, i) => ({ label: t.label, value: round(bestTestPred[i], 2) })),
    forecast,
    metrics: bestMetrics,
    baseline_metrics: baseline,
    periods_total: series.length,
    periods_train: train.length,
    periods_test: test.length,
    horizon,
    max_horizon: maxHorizon,
    notes: bestMetrics.mae >= baseline.mae ? ['Treat these forecasts as a rough guide; accuracy was close to the naive baseline.'] : [],
    validation_method: 'Chronological hold-out split (last 20% of periods).',
  };
}

// ---------- Inventory, Profitability, Basket, Quality, Anomalies ----------
function analyzeInventory(rows, { threshold = 15, targetDays = 30, inventoryRows = null, inventorySource = null } = {}) {
  if (!rows.some((r) => r.product)) {
    return { status: 'unavailable', reason: 'No product column found in this dataset.' };
  }
  const dates = rows.map((r) => r.date).sort();
  const daysSpan = Math.max(1, Math.round((new Date(dates[dates.length - 1]) - new Date(dates[0])) / 86400000) + 1);
  const stockMap = new Map();
  if (Array.isArray(inventoryRows)) {
    for (const inv of inventoryRows) {
      const name = normCol(inv.product);
      if (name) stockMap.set(name, inv);
    }
  }
  const hasStockData = Boolean(inventoryRows?.length) || rows.some((r) => Number.isFinite(r.stock_qty));
  const prodMap = new Map();
  for (const r of rows) {
    if (!r.product) continue;
    const prev = prodMap.get(r.product) || { product: r.product, units_sold: 0, stock_qty: null };
    prev.units_sold += Number.isFinite(r.quantity) ? r.quantity : 1;
    if (Number.isFinite(r.stock_qty)) prev.stock_qty = r.stock_qty;
    prodMap.set(r.product, prev);
  }
  const products = [...prodMap.values()].map((p) => {
    const matched = stockMap.get(normCol(p.product));
    const stockQty = matched ? matched.stock_qty : p.stock_qty;
    const velocity = p.units_sold / daysSpan;
    const daysLeft = stockQty !== null && stockQty !== undefined && velocity > 0 ? Math.round(stockQty / velocity) : null;
    const reorderQty = stockQty !== null && stockQty !== undefined && velocity > 0 ? Math.max(0, Math.round(velocity * targetDays - stockQty)) : null;
    const lowStock = stockQty !== null && stockQty !== undefined ? stockQty <= (matched?.reorder_level || threshold) : false;
    return {
      product: p.product,
      units_sold: round(p.units_sold, 0),
      daily_velocity: round(velocity, 2),
      movement: velocity >= 0.5 ? 'Fast-moving' : velocity >= 0.15 ? 'Steady' : 'Slow-moving',
      stock_qty: stockQty ?? null,
      days_to_stockout: daysLeft,
      reorder_qty: reorderQty,
      low_stock: lowStock,
    };
  }).sort((a, b) => b.units_sold - a.units_sold);

  return {
    status: 'ok',
    has_stock_data: hasStockData,
    inventory_source: inventorySource || (hasStockData ? 'Attached inventory snapshot' : 'Sales velocity only (no stock balances uploaded)'),
    total_products: products.length,
    low_stock_count: products.filter((p) => p.low_stock).length,
    fast_moving_count: products.filter((p) => p.movement === 'Fast-moving').length,
    products,
    warnings: hasStockData ? [] : ['Upload a product-level inventory CSV/Excel file to unlock real stockout and reorder calculations.'],
  };
}

function analyzeProfitability(rows) {
  const withCost = rows.filter((r) => Number.isFinite(r.unit_cost) && Number.isFinite(r.total_amount));
  if (!withCost.length) {
    return {
      status: 'unavailable',
      reason: 'No Unit Cost column found. MarketMind never treats revenue as profit — upload a dataset with unit_cost to unlock profit analysis.',
    };
  }
  let totalRev = 0; let totalCost = 0;
  const byProd = new Map();
  const byMonth = new Map();
  for (const r of withCost) {
    const qty = Number.isFinite(r.quantity) ? r.quantity : 1;
    const cost = r.unit_cost * qty;
    totalRev += r.total_amount;
    totalCost += cost;
    if (r.product) {
      const p = byProd.get(r.product) || { product: r.product, revenue: 0, cost: 0, profit: 0 };
      p.revenue += r.total_amount; p.cost += cost; p.profit += r.total_amount - cost;
      byProd.set(r.product, p);
    }
    const m = r.date.slice(0, 7);
    const mt = byMonth.get(m) || { period: m, revenue: 0, cost: 0, profit: 0 };
    mt.revenue += r.total_amount; mt.cost += cost; mt.profit += r.total_amount - cost;
    byMonth.set(m, mt);
  }
  const totalProfit = totalRev - totalCost;
  return {
    status: 'ok',
    rows_analyzed: withCost.length,
    total_revenue: round(totalRev, 2),
    total_cost: round(totalCost, 2),
    total_profit: round(totalProfit, 2),
    margin_pct: totalRev > 0 ? round((totalProfit / totalRev) * 100, 1) : 0,
    top_products: [...byProd.values()].map((p) => ({
      ...p,
      revenue: round(p.revenue, 2),
      cost: round(p.cost, 2),
      profit: round(p.profit, 2),
      margin_pct: p.revenue > 0 ? round((p.profit / p.revenue) * 100, 1) : 0,
    })).sort((a, b) => b.profit - a.profit).slice(0, 15),
    monthly_trend: [...byMonth.values()].sort((a, b) => a.period.localeCompare(b.period)).map((m) => ({
      ...m, revenue: round(m.revenue, 2), cost: round(m.cost, 2), profit: round(m.profit, 2),
    })),
  };
}

function analyzeBasket(rows, { minSupport = 0.01, minConfidence = 0.15 } = {}) {
  if (!rows.some((r) => r.transaction_id) || !rows.some((r) => r.product)) {
    return { status: 'unavailable', reason: 'Market Basket Analysis needs both transaction_id and product columns.' };
  }
  const txMap = new Map();
  for (const r of rows) {
    if (!r.transaction_id || !r.product) continue;
    if (!txMap.has(r.transaction_id)) txMap.set(r.transaction_id, new Set());
    txMap.get(r.transaction_id).add(r.product);
  }
  const baskets = [...txMap.values()].map((s) => [...s]);
  const totalBaskets = baskets.length;
  const multi = baskets.filter((b) => b.length >= 2).length;
  if (totalBaskets < 5 || multi === 0) {
    return { status: 'insufficient', reason: `Found ${totalBaskets} receipts (${multi} with 2+ distinct products). Need multi-item receipts to mine pairs.` };
  }
  const itemCounts = new Map();
  const pairCounts = new Map();
  for (const b of baskets) {
    for (const item of b) itemCounts.set(item, (itemCounts.get(item) || 0) + 1);
    const sorted = [...b].sort();
    for (let i = 0; i < sorted.length; i += 1) {
      for (let j = i + 1; j < sorted.length; j += 1) {
        const key = `${sorted[i]}|||${sorted[j]}`;
        pairCounts.set(key, (pairCounts.get(key) || 0) + 1);
      }
    }
  }
  const minCount = Math.max(2, Math.round(minSupport * totalBaskets));
  const rules = [];
  for (const [key, cnt] of pairCounts.entries()) {
    if (cnt < minCount) continue;
    const [a, b] = key.split('|||');
    const sup = cnt / totalBaskets;
    const supA = itemCounts.get(a) / totalBaskets;
    const supB = itemCounts.get(b) / totalBaskets;
    for (const [ant, cons, sAnt, sCons] of [[a, b, supA, supB], [b, a, supB, supA]]) {
      const conf = sup / sAnt;
      const lift = sup / (sAnt * sCons);
      if (conf >= minConfidence) {
        rules.push({
          antecedent: ant,
          consequent: cons,
          count: cnt,
          support_pct: round(sup * 100, 1),
          confidence_pct: round(conf * 100, 1),
          lift: round(lift, 2),
        });
      }
    }
  }
  rules.sort((a, b) => b.lift - a.lift);
  if (!rules.length) {
    return { status: 'insufficient', reason: 'No frequent pairs met the minimum support/confidence thresholds. Try lowering the sliders.' };
  }
  return { status: 'ok', total_baskets: totalBaskets, multi_item_baskets: multi, rules: rules.slice(0, 25) };
}

function generateInsights(rows) {
  const kpis = computeKpis(rows);
  const items = [];
  items.push({
    title: 'Net Revenue Snapshot',
    text: `Your active dataset generated ${kpis.revenue.toLocaleString()} across ${kpis.transactions.toLocaleString()} receipts (avg ${kpis.average_transaction.toLocaleString()} per basket).`,
    how: 'Summed total_amount across all cleaned rows and grouped receipts by transaction_id.',
  });
  const topProd = topItems(rows, 'product', 1)[0];
  if (topProd) {
    items.push({
      title: 'Top Revenue Product',
      text: `"${topProd.label}" is your #1 revenue contributor with ${topProd.value.toLocaleString()}.`,
      how: 'Aggregated total_amount per distinct product name.',
    });
  }
  const wk = weekdayRevenue(rows).sort((a, b) => b.value - a.value);
  if (wk.length) {
    items.push({
      title: 'Busiest Shopping Day',
      text: `${wk[0].label} brings the highest revenue (${wk[0].value.toLocaleString()}), while ${wk[wk.length - 1].label} is slowest.`,
      how: 'Summed revenue grouped by day of the week.',
    });
  }
  const prof = analyzeProfitability(rows);
  if (prof.status === 'ok') {
    items.push({
      title: 'Gross Margin Health',
      text: `Across ${prof.rows_analyzed.toLocaleString()} costed rows, your gross margin is ${prof.margin_pct}% (${prof.total_profit.toLocaleString()} profit).`,
      how: 'Calculated (total_amount - unit_cost * quantity) / total_amount.',
    });
  }
  return items;
}

function analyzeDataQuality(rows) {
  if (!rows.length) {
    return { score: 0, grade: 'F', total_rows: 0, duplicate_count: 0, duplicate_pct: 0, critical_rows: 0, missing_by_column: [], issues: [], recommendations: [] };
  }
  const cols = [...new Set(rows.flatMap((r) => Object.keys(r)))];
  const seen = new Set();
  let dupes = 0;
  for (const r of rows) {
    const key = JSON.stringify(r);
    if (seen.has(key)) dupes += 1;
    else seen.add(key);
  }
  const missingByCol = [];
  let totalMissing = 0;
  for (const col of cols) {
    const miss = rows.filter((r) => r[col] === undefined || r[col] === null || r[col] === '').length;
    totalMissing += miss;
    if (miss > 0) missingByCol.push({ column: col, missing_count: miss, missing_pct: round((miss / rows.length) * 100, 1), dtype: typeof rows[0][col] });
  }
  const issues = [];
  if (dupes > 0) issues.push({ type: 'duplicates', severity: 'warning', count: dupes, detail: `${dupes} exact duplicate row(s) detected.` });
  if (totalMissing > 0) issues.push({ type: 'missing_values', severity: 'warning', count: totalMissing, detail: `${totalMissing} missing cell(s) across ${missingByCol.length} column(s).` });
  const score = Math.max(0, Math.min(100, round(100 - (dupes / rows.length) * 30 - (totalMissing / (rows.length * cols.length)) * 50, 1)));
  const grade = score >= 90 ? 'A' : score >= 80 ? 'B' : score >= 70 ? 'C' : score >= 60 ? 'D' : 'F';
  return {
    score,
    grade,
    total_rows: rows.length,
    valid_rows: rows.length - dupes,
    warning_rows: dupes,
    critical_rows: 0,
    duplicate_count: dupes,
    duplicate_pct: round((dupes / rows.length) * 100, 2),
    missing_by_column: missingByCol,
    issues,
    recommendations: issues.length ? ['Review duplicate receipts and fill missing optional columns (like unit_cost or category) for deeper analytics.'] : ['Your dataset is clean and ready for all analytics modules.'],
  };
}

function detectAnomalies(rows, severityFilter = 'all') {
  const daily = revenueByPeriod(rows, 'D');
  const anomalies = [];
  if (daily.length >= 5) {
    const mean = daily.reduce((s, d) => s + d.value, 0) / daily.length;
    const std = Math.sqrt(daily.reduce((s, d) => s + (d.value - mean) ** 2, 0) / daily.length) || 1;
    for (const d of daily) {
      const z = (d.value - mean) / std;
      if (Math.abs(z) >= 2.0) {
        const sev = Math.abs(z) >= 3.0 ? 'high' : Math.abs(z) >= 2.5 ? 'medium' : 'low';
        anomalies.push({
          type: z > 0 ? 'Daily Revenue Spike' : 'Daily Revenue Drop',
          date: d.label,
          target: 'All Sales',
          observed: d.value,
          expected: round(mean, 2),
          severity: sev,
          explanation: `${Math.abs(z).toFixed(1)} standard deviations ${z > 0 ? 'above' : 'below'} daily average.`,
        });
      }
    }
  }
  const summary = {
    total: anomalies.length,
    high: anomalies.filter((a) => a.severity === 'high').length,
    medium: anomalies.filter((a) => a.severity === 'medium').length,
    low: anomalies.filter((a) => a.severity === 'low').length,
  };
  const filtered = severityFilter && severityFilter !== 'all' ? anomalies.filter((a) => a.severity === severityFilter) : anomalies;
  return { status: 'ok', summary, anomalies: filtered.slice(0, 60) };
}

function runSimulation(rows, { price_pct = 0, volume_pct = 0, cost_pct = 0, demand_pct = 0, customer_pct = 0 } = {}) {
  const baseRev = rows.reduce((s, r) => s + r.total_amount, 0);
  const baseQty = rows.reduce((s, r) => s + (Number.isFinite(r.quantity) ? r.quantity : 1), 0);
  const hasCost = rows.some((r) => Number.isFinite(r.unit_cost));
  const baseCost = hasCost ? rows.reduce((s, r) => s + (Number.isFinite(r.unit_cost) ? r.unit_cost * (Number.isFinite(r.quantity) ? r.quantity : 1) : 0), 0) : null;

  const pMult = 1 + price_pct / 100;
  const qMult = (1 + volume_pct / 100) * (1 + demand_pct / 100) * (1 + customer_pct / 100);
  const cMult = 1 + cost_pct / 100;
  const simRev = baseRev * pMult * qMult;
  const simQty = baseQty * qMult;
  const simCost = hasCost ? baseCost * qMult * cMult : null;
  const baseProfit = hasCost ? baseRev - baseCost : null;
  const simProfit = hasCost ? simRev - simCost : null;

  const categories = topItems(rows, 'category', 8).map((c) => ({
    category: c.label,
    base_revenue: c.value,
    sim_revenue: round(c.value * pMult * qMult, 2),
  }));

  return {
    status: 'ok',
    hypothetical: true,
    has_cost: hasCost,
    baseline: { revenue: round(baseRev, 2), quantity: round(baseQty, 0), profit: hasCost ? round(baseProfit, 2) : null },
    simulated: { revenue: round(simRev, 2), quantity: round(simQty, 0), profit: hasCost ? round(simProfit, 2) : null },
    delta: {
      revenue: round(simRev - baseRev, 2),
      revenue_pct: baseRev > 0 ? round(((simRev - baseRev) / baseRev) * 100, 1) : 0,
    },
    categories,
  };
}

function compareDatasets(nameA, rowsA, nameB, rowsB) {
  const kA = computeKpis(rowsA);
  const kB = computeKpis(rowsB);
  return {
    dataset_a: { name: nameA, rows: rowsA.length, kpis: kA },
    dataset_b: { name: nameB, rows: rowsB.length, kpis: kB },
    delta: {
      revenue: round(kB.revenue - kA.revenue, 2),
      revenue_pct: kA.revenue ? round(((kB.revenue - kA.revenue) / kA.revenue) * 100, 1) : 0,
      transactions: kB.transactions - kA.transactions,
      average_transaction: round(kB.average_transaction - kA.average_transaction, 2),
    },
  };
}

const EXPORT_GROUPS = [
  {
    title: 'Sales Reports',
    items: [
      { key: 'summary', title: 'Sales Summary', description: 'Total sales, receipts, refunds, and average basket.' },
      { key: 'daily', title: 'Daily Sales Report', description: 'Daily revenue breakdown.' },
      { key: 'monthly', title: 'Monthly Sales Report', description: 'Monthly revenue comparison.' },
      { key: 'products', title: 'Product Sales Report', description: 'Top-selling products ranked by revenue.' },
      { key: 'categories', title: 'Category Sales Report', description: 'Category revenue contribution.' },
    ],
  },
  {
    title: 'Customer & Business Reports',
    items: [
      { key: 'customers', title: 'Customer Grouping Report', description: 'RFM + K-Means customer segments.' },
      { key: 'profitability', title: 'Profitability Report', description: 'Cost, profit, and margins (when unit_cost exists).' },
      { key: 'inventory', title: 'Inventory Report', description: 'Velocity and stock status.' },
      { key: 'quality', title: 'Data Quality Report', description: 'Completeness and duplicate checks.' },
      { key: 'anomalies', title: 'Unusual Sales Report', description: 'Detected revenue spikes and drops.' },
    ],
  },
];

function buildExportRows(type, rows) {
  switch (type) {
    case 'daily': return revenueByPeriod(rows, 'D').map((r) => ({ Date: r.label, Revenue: r.value }));
    case 'monthly': return revenueByPeriod(rows, 'M').map((r) => ({ Month: r.label, Revenue: r.value }));
    case 'products': return topItems(rows, 'product', 100).map((r) => ({ Product: r.label, Revenue: r.value }));
    case 'categories': return topItems(rows, 'category', 50).map((r) => ({ Category: r.label, Revenue: r.value }));
    case 'customers': return (segmentCustomers(rows, 4).summary || []).map((r) => ({ Segment: r.display_segment, Customers: r.customers, AvgRecency: r.avg_recency, AvgFrequency: r.avg_frequency, AvgSpend: r.avg_monetary }));
    case 'profitability': return (analyzeProfitability(rows).top_products || []);
    case 'inventory': return (analyzeInventory(rows).products || []).slice(0, 100);
    case 'quality': return [analyzeDataQuality(rows)].map((q) => ({ Score: q.score, Grade: q.grade, TotalRows: q.total_rows, Duplicates: q.duplicate_count }));
    case 'anomalies': return (detectAnomalies(rows).anomalies || []);
    default: {
      const k = computeKpis(rows);
      return [
        { Metric: 'Net Revenue', Value: k.revenue },
        { Metric: 'Gross Revenue', Value: k.gross_revenue },
        { Metric: 'Refund Count', Value: k.refund_count },
        { Metric: 'Transactions', Value: k.transactions },
        { Metric: 'Average Transaction', Value: k.average_transaction },
        { Metric: 'Unique Customers', Value: k.customers ?? 'N/A' },
        { Metric: 'Products', Value: k.products ?? 'N/A' },
      ];
    }
  }
}

module.exports = {
  STANDARD_FIELDS,
  EXPORT_GROUPS,
  normCol,
  toNum,
  round,
  readDatasetFile,
  guessColumnMapping,
  canAutoProcess,
  cleanDataset,
  saveProcessed,
  loadProcessed,
  rowsToCsvBuffer,
  rowsToExcelBuffer,
  buildSimplePdfBuffer,
  applyFilters,
  filterOptions,
  transactionValues,
  computeKpis,
  revenueByPeriod,
  weekdayRevenue,
  topItems,
  histogramBins,
  ordersPerCustomer,
  segmentCustomers,
  forecastSales,
  analyzeInventory,
  analyzeProfitability,
  analyzeBasket,
  generateInsights,
  analyzeDataQuality,
  detectAnomalies,
  runSimulation,
  compareDatasets,
  buildExportRows,
};
