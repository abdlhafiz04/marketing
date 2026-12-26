const crypto = require('node:crypto');
const { db } = require('./db');

const COOKIE_NAME = 'mm_session';
const SESSION_TTL_MS = Number(process.env.SESSION_TTL_HOURS || 24) * 3600 * 1000;
const RECOVERY_ALPHABET = 'ABCDEFGHJKMNPQRSTUVWXYZ23456789';

function hashPassword(plain) {
  const salt = crypto.randomBytes(16).toString('hex');
  const derived = crypto.scryptSync(String(plain), salt, 64).toString('hex');
  return `scrypt$${salt}$${derived}`;
}

function verifyPassword(plain, stored) {
  if (!stored || typeof stored !== 'string') return false;
  const parts = stored.split('$');
  if (parts.length !== 3 || parts[0] !== 'scrypt') return false;
  const [, salt, hex] = parts;
  const derived = crypto.scryptSync(String(plain), salt, 64);
  const target = Buffer.from(hex, 'hex');
  if (derived.length !== target.length) return false;
  return crypto.timingSafeEqual(derived, target);
}

function generateRecoveryCode() {
  const groups = [];
  for (let g = 0; g < 5; g += 1) {
    let part = '';
    for (let i = 0; i < 4; i += 1) {
      part += RECOVERY_ALPHABET[crypto.randomInt(0, RECOVERY_ALPHABET.length)];
    }
    groups.push(part);
  }
  return groups.join('-');
}

function normalizeRecoveryCode(code) {
  return String(code || '').toUpperCase().replace(/[^A-Z0-9]/g, '');
}

function createSession(res, customerId, prefs = {}) {
  const token = crypto.randomBytes(32).toString('hex');
  const expiresAt = Date.now() + SESSION_TTL_MS;
  db.prepare('INSERT INTO sessions (token, customer_id, currency, calendar, lang, expires_at) VALUES (?, ?, ?, ?, ?, ?)').run(
    token,
    customerId,
    prefs.currency || null,
    prefs.calendar || null,
    prefs.lang || null,
    expiresAt
  );
  res.cookie(COOKIE_NAME, token, {
    httpOnly: true,
    sameSite: process.env.VERCEL ? 'none' : 'lax',
    secure: process.env.VERCEL ? true : process.env.COOKIE_SECURE === '1',
    maxAge: SESSION_TTL_MS,
    path: '/',
  });
  return token;
}

function destroySession(req, res) {
  const token = req.cookies?.[COOKIE_NAME];
  if (token) {
    db.prepare('DELETE FROM sessions WHERE token = ?').run(token);
  }
  res.clearCookie(COOKIE_NAME, {
    httpOnly: true,
    sameSite: process.env.VERCEL ? 'none' : 'lax',
    secure: process.env.VERCEL ? true : process.env.COOKIE_SECURE === '1',
    path: '/',
  });
}

function getSessionCustomer(req) {
  const token = req.cookies?.[COOKIE_NAME];
  if (!token) return null;
  const sess = db.prepare('SELECT * FROM sessions WHERE token = ?').get(token);
  if (!sess) return null;
  if (sess.expires_at < Date.now()) {
    db.prepare('DELETE FROM sessions WHERE token = ?').run(token);
    return null;
  }
  const customer = db.prepare('SELECT * FROM customers WHERE id = ?').get(sess.customer_id);
  if (!customer || customer.account_status === 'disabled') {
    db.prepare('DELETE FROM sessions WHERE token = ?').run(token);
    return null;
  }
  return { session: sess, customer };
}

function requireCustomer(req, res, next) {
  const found = getSessionCustomer(req);
  if (!found) {
    return res.status(401).json({ error: 'Authentication required.', code: 'UNAUTHORIZED' });
  }
  req.authSession = found.session;
  req.customer = found.customer;
  return next();
}

const SUPPORTED_CURRENCIES = [
  { code: 'ETB', symbol: 'ETB', name: 'Ethiopian Birr (ETB)', decimals: 2 },
  { code: 'USD', symbol: '$', name: 'US Dollar (USD)', decimals: 2 },
  { code: 'EUR', symbol: '€', name: 'Euro (EUR)', decimals: 2 },
  { code: 'GBP', symbol: '£', name: 'British Pound (GBP)', decimals: 2 },
  { code: 'KES', symbol: 'KES', name: 'Kenyan Shilling (KES)', decimals: 2 },
  { code: 'SAR', symbol: 'SAR', name: 'Saudi Riyal (SAR)', decimals: 2 },
  { code: 'AED', symbol: 'AED', name: 'UAE Dirham (AED)', decimals: 2 },
];

const SUPPORTED_LANGUAGES = {
  en: { code: 'en', name: 'English', dir: 'ltr' },
  am: { code: 'am', name: 'አማርኛ', dir: 'ltr' },
  ar: { code: 'ar', name: 'العربية', dir: 'rtl' },
  om: { code: 'om', name: 'Afaan Oromoo', dir: 'ltr' },
};

function buildPreferences(customer, sess = null) {
  const currency = (sess?.currency || customer?.preferred_currency || 'ETB').toUpperCase();
  const calendar = (sess?.calendar || customer?.preferred_calendar || 'GC').toUpperCase() === 'EC' ? 'EC' : 'GC';
  const langRaw = (sess?.lang || customer?.preferred_lang || 'en').toLowerCase();
  const lang = SUPPORTED_LANGUAGES[langRaw] ? langRaw : 'en';
  return {
    currency,
    calendar,
    language: lang,
    direction: SUPPORTED_LANGUAGES[lang].dir,
    timezone: 'Africa/Addis_Ababa',
    location: customer?.business_location || 'Addis Ababa, Ethiopia',
    supported_currencies: SUPPORTED_CURRENCIES,
    languages: SUPPORTED_LANGUAGES,
  };
}

module.exports = {
  COOKIE_NAME,
  hashPassword,
  verifyPassword,
  generateRecoveryCode,
  normalizeRecoveryCode,
  createSession,
  destroySession,
  getSessionCustomer,
  requireCustomer,
  buildPreferences,
  SUPPORTED_CURRENCIES,
  SUPPORTED_LANGUAGES,
};
