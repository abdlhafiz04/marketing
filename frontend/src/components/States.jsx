import { useState } from 'react';
import { Link } from 'react-router-dom';
import { AlertCircle, Database, Sparkles, Upload } from 'lucide-react';
import { api } from '../api/client';
import { useAuth } from '../context/AuthContext';

export function PageHeader({ title, subtitle, actions }) {
  return (
    <div className="page-header">
      <div>
        <h1>{title}</h1>
        {subtitle && <p>{subtitle}</p>}
      </div>
      {actions && <div className="btn-group">{actions}</div>}
    </div>
  );
}

export function KpiCard({ label, value, sub, accent }) {
  return (
    <div className="kpi-card">
      <span className="kpi-label">{label}</span>
      <span className="kpi-value" style={accent ? { color: accent } : undefined}>{value}</span>
      {sub && <span className="kpi-sub">{sub}</span>}
    </div>
  );
}

export function LoadingState({ text = 'Loading live data from backend…' }) {
  return (
    <div className="card empty-state">
      <div className="spinner" />
      <span className="muted">{text}</span>
    </div>
  );
}

export function ErrorBanner({ message, onClose }) {
  if (!message) return null;
  return (
    <div className="alert alert-error" role="alert">
      <span style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
        <AlertCircle size={17} /> {message}
      </span>
      {onClose && (
        <button className="btn btn-sm" onClick={onClose} type="button">Dismiss</button>
      )}
    </div>
  );
}

export function SuccessBanner({ message, onClose }) {
  if (!message) return null;
  return (
    <div className="alert alert-success" role="status">
      <span>{message}</span>
      {onClose && (
        <button className="btn btn-sm" onClick={onClose} type="button">Dismiss</button>
      )}
    </div>
  );
}

export function EmptyDatasetState({ onLoaded }) {
  const { refresh } = useAuth();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  async function handleLoadSample() {
    setBusy(true);
    setError('');
    try {
      await api.loadSample();
      await refresh();
      if (onLoaded) onLoaded();
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="card empty-state">
      <div className="empty-icon">
        <Database size={28} />
      </div>
      <h2>No Active Dataset Yet</h2>
      <p className="muted" style={{ maxWidth: 520 }}>
        Upload your supermarket sales file (CSV, Excel, JSON, TXT, PDF, or receipt image) or load the built-in
        synthetic Ethiopian supermarket dataset to explore all MarketMind tools right away.
      </p>
      {error && <div className="alert alert-error" style={{ maxWidth: 520 }}>{error}</div>}
      <div className="btn-group">
        <Link className="btn btn-primary" to="/upload">
          <Upload size={16} /> Upload Sales File
        </Link>
        <button className="btn" type="button" onClick={handleLoadSample} disabled={busy}>
          <Sparkles size={16} /> {busy ? 'Loading sample…' : 'Load Sample Dataset'}
        </button>
      </div>
    </div>
  );
}
