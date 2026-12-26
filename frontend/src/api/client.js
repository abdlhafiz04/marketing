const API_BASE = (import.meta.env.VITE_API_BASE_URL || '').replace(/\/$/, '');

export function apiUrl(path) {
  return `${API_BASE}${path.startsWith('/') ? path : `/${path}`}`;
}

function buildQuery(params = {}) {
  const sp = new URLSearchParams();
  Object.entries(params).forEach(([k, v]) => {
    if (v !== undefined && v !== null && String(v).trim() !== '') {
      sp.set(k, String(v));
    }
  });
  const qs = sp.toString();
  return qs ? `?${qs}` : '';
}

export async function request(path, options = {}) {
  const { method = 'GET', body, isFormData = false, headers = {} } = options;
  const fetchOptions = {
    method,
    credentials: 'include',
    headers: isFormData ? { ...headers } : { 'Content-Type': 'application/json', ...headers },
  };
  if (body !== undefined) {
    fetchOptions.body = isFormData ? body : JSON.stringify(body);
  }

  let response;
  try {
    response = await fetch(apiUrl(path), fetchOptions);
  } catch (networkErr) {
    const err = new Error('Cannot reach the MarketMind backend server. Make sure the backend is running on port 5000 (npm run dev in backend/).');
    err.isNetworkError = true;
    err.cause = networkErr;
    throw err;
  }

  const contentType = response.headers.get('content-type') || '';
  const data = contentType.includes('application/json') ? await response.json() : null;

  if (!response.ok) {
    const err = new Error(data?.error || `Request failed (${response.status})`);
    err.status = response.status;
    err.payload = data;
    throw err;
  }
  return data;
}

export const api = {
  // Health & Auth
  health: () => request('/api/health'),
  me: () => request('/api/auth/me'),
  login: (payload) => request('/api/auth/login', { method: 'POST', body: payload }),
  register: (payload) => request('/api/auth/register', { method: 'POST', body: payload }),
  logout: () => request('/api/auth/logout', { method: 'POST' }),
  forgotPassword: (payload) => request('/api/auth/forgot', { method: 'POST', body: payload }),
  updateProfile: (payload) => request('/api/auth/profile', { method: 'PUT', body: payload }),
  updatePreferences: (payload) => request('/api/auth/preferences', { method: 'PUT', body: payload }),

  // Datasets
  listDatasets: () => request('/api/datasets'),
  loadSample: () => request('/api/datasets/load-sample', { method: 'POST' }),
  uploadDataset: (file) => {
    const form = new FormData();
    form.append('dataset', file);
    return request('/api/datasets/upload', { method: 'POST', body: form, isFormData: true });
  },
  getMapping: (id) => request(`/api/datasets/${id}/mapping`),
  submitMapping: (id, payload) => request(`/api/datasets/${id}/mapping`, { method: 'POST', body: payload }),
  datasetOverview: (id) => request(`/api/datasets/${id}/overview`),
  activateDataset: (id) => request(`/api/datasets/${id}/activate`, { method: 'POST' }),
  renameDataset: (id, name) => request(`/api/datasets/${id}`, { method: 'PATCH', body: { name } }),
  deleteDataset: (id) => request(`/api/datasets/${id}`, { method: 'DELETE' }),
  cleanedDownloadUrl: (id, fmt) => apiUrl(`/api/datasets/${id}/download/${fmt}`),

  // Analytics & BI
  dashboard: (filters) => request(`/api/dashboard${buildQuery(filters)}`),
  analytics: (filters) => request(`/api/analytics${buildQuery(filters)}`),
  insights: () => request('/api/insights'),
  customers: (k) => request(`/api/customers${buildQuery({ k })}`),
  forecasting: (params) => request(`/api/forecasting${buildQuery(params)}`),
  inventory: (params) => request(`/api/inventory${buildQuery(params)}`),
  uploadInventory: (file) => {
    const form = new FormData();
    form.append('inventory_file', file);
    return request('/api/inventory/upload', { method: 'POST', body: form, isFormData: true });
  },
  profitability: () => request('/api/profitability'),
  basket: (params) => request(`/api/basket${buildQuery(params)}`),

  // Data Management & Tools
  dataQuality: () => request('/api/data-quality'),
  anomalies: (severity) => request(`/api/anomalies${buildQuery({ severity })}`),
  compare: (params) => request(`/api/compare${buildQuery(params)}`),
  resetCompare: () => request('/api/compare/reset', { method: 'POST' }),
  simulator: (params) => request(`/api/simulator${buildQuery(params)}`),
  marketReference: () => request('/api/market-reference'),
  uploadMarketReference: (file) => {
    const form = new FormData();
    form.append('reference_file', file);
    return request('/api/market-reference/upload', { method: 'POST', body: form, isFormData: true });
  },

  // Notifications & Scheduler
  notifications: () => request('/api/notifications'),
  markNotificationRead: (id) => request(`/api/notifications/${id}/read`, { method: 'POST' }),
  markAllNotificationsRead: () => request('/api/notifications/read-all', { method: 'POST' }),
  deleteNotification: (id) => request(`/api/notifications/${id}`, { method: 'DELETE' }),
  scheduler: () => request('/api/scheduler'),
  createSchedule: (payload) => request('/api/scheduler', { method: 'POST', body: payload }),
  toggleSchedule: (id) => request(`/api/scheduler/${id}/toggle`, { method: 'POST' }),
  runScheduleNow: (id) => request(`/api/scheduler/${id}/run`, { method: 'POST' }),
  deleteSchedule: (id) => request(`/api/scheduler/${id}`, { method: 'DELETE' }),

  // Reports & Exports
  exportsList: () => request('/api/exports'),
  exportDownloadUrl: (type, fmt) => apiUrl(`/api/exports/download/${type}/${fmt}`),
  biReportUrl: (fmt, type = 'summary') => apiUrl(`/api/reports/export/${fmt}${buildQuery({ type })}`),
};

export function formatMoney(value, currency = 'ETB') {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return '—';
  return `${currency} ${Number(value).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

export function formatNum(value, decimals = 0) {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return '—';
  return Number(value).toLocaleString(undefined, { minimumFractionDigits: decimals, maximumFractionDigits: decimals });
}
