import { useRef, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { CheckCircle2, Download, Sparkles, UploadCloud } from 'lucide-react';
import { api } from '../api/client';
import { useAuth } from '../context/AuthContext';
import { ErrorBanner, PageHeader, SuccessBanner } from '../components/States';

export default function UploadPage() {
  const { refresh } = useAuth();
  const navigate = useNavigate();
  const fileRef = useRef(null);
  const [dragOver, setDragOver] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [readyResult, setReadyResult] = useState(null);
  const [mappingState, setMappingState] = useState(null);
  const [selectedMap, setSelectedMap] = useState({});
  const [calendarMode, setCalendarMode] = useState('gc');
  const [dateFormat, setDateFormat] = useState('auto');

  async function processFile(file) {
    if (!file) return;
    setBusy(true);
    setError('');
    setReadyResult(null);
    setMappingState(null);
    try {
      const res = await api.uploadDataset(file);
      if (res.auto_processed) {
        setReadyResult(res);
        await refresh();
      } else if (res.needs_mapping) {
        setMappingState(res);
        setSelectedMap(res.guessed_mapping || {});
        setCalendarMode(res.calendar_mode || 'gc');
      }
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  async function handleSample() {
    setBusy(true);
    setError('');
    try {
      const res = await api.loadSample();
      setReadyResult({ ...res, auto_processed: true });
      await refresh();
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  async function handleConfirmMapping(e) {
    e.preventDefault();
    if (!mappingState?.dataset?.id) return;
    setBusy(true);
    setError('');
    try {
      const res = await api.submitMapping(mappingState.dataset.id, {
        mapping: selectedMap,
        calendar_mode: calendarMode,
        date_format: dateFormat,
      });
      setMappingState(null);
      setReadyResult({ ...res, auto_processed: false });
      await refresh();
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div>
      <PageHeader
        title="Upload Data"
        subtitle="Upload CSV, XLSX, XLS, TXT, JSON, PDF tables, or receipt images (PNG/JPG/WEBP)."
        actions={
          <button className="btn" type="button" onClick={handleSample} disabled={busy}>
            <Sparkles size={16} /> Load Sample Dataset
          </button>
        }
      />

      <ErrorBanner message={error} onClose={() => setError('')} />

      {readyResult && (
        <div className="card mb-2" style={{ borderColor: 'rgba(32, 201, 151, 0.5)' }}>
          <div className="card-header">
            <h2 style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', color: 'var(--primary)' }}>
              <CheckCircle2 size={22} /> YOUR FILE IS READY
            </h2>
            <div className="btn-group">
              <a
                className="btn btn-sm"
                href={api.cleanedDownloadUrl(readyResult.dataset.id, 'csv')}
              >
                <Download size={14} /> Cleaned CSV
              </a>
              <a
                className="btn btn-sm"
                href={api.cleanedDownloadUrl(readyResult.dataset.id, 'excel')}
              >
                <Download size={14} /> Cleaned Excel
              </a>
              <button className="btn btn-primary btn-sm" type="button" onClick={() => navigate('/dashboard')}>
                Open Dashboard
              </button>
            </div>
          </div>
          <p>
            <strong>{readyResult.dataset?.original_filename}</strong> has been cleaned, verified, and activated.
          </p>
          {readyResult.report && (
            <div className="grid-kpis" style={{ marginBottom: 0 }}>
              <div className="kpi-card">
                <span className="kpi-label">Rows Kept</span>
                <span className="kpi-value">{readyResult.report.rows_after ?? readyResult.dataset?.row_count ?? '—'}</span>
              </div>
              <div className="kpi-card">
                <span className="kpi-label">Calendar</span>
                <span className="kpi-value">{String(readyResult.report.calendar_used || 'GC').toUpperCase()}</span>
              </div>
              <div className="kpi-card">
                <span className="kpi-label">Currency</span>
                <span className="kpi-value">{String(readyResult.report.currency_used || 'ETB').toUpperCase()}</span>
              </div>
            </div>
          )}
        </div>
      )}

      {!mappingState && (
        <div className="card">
          <div
            className={`dropzone ${dragOver ? 'dragover' : ''}`}
            onClick={() => fileRef.current?.click()}
            onDragOver={(e) => { e.preventDefault(); setDragOver(true); }}
            onDragLeave={() => setDragOver(false)}
            onDrop={(e) => {
              e.preventDefault();
              setDragOver(false);
              processFile(e.dataTransfer.files?.[0]);
            }}
          >
            <UploadCloud size={40} style={{ color: 'var(--primary)', marginBottom: '0.6rem' }} />
            <h2>{busy ? 'Uploading & inspecting your file…' : 'Drop your sales file here or click to browse'}</h2>
            <p className="muted small">
              Structured files with clear columns auto-clean directly to your dashboard.
              PDF tables, OCR images, or ambiguous calendars pause for quick review.
            </p>
            <input
              ref={fileRef}
              type="file"
              hidden
              accept=".csv,.xlsx,.xls,.txt,.json,.pdf,.png,.jpg,.jpeg,.webp,.bmp,.tiff"
              onChange={(e) => processFile(e.target.files?.[0])}
            />
          </div>
        </div>
      )}

      {mappingState && (
        <form className="card" onSubmit={handleConfirmMapping}>
          <div className="card-header">
            <div>
              <h2>Confirm Column Mapping & Calendar</h2>
              <p className="muted small" style={{ margin: 0 }}>{mappingState.dataset?.original_filename}</p>
            </div>
            <button className="btn btn-sm" type="button" onClick={() => setMappingState(null)}>Cancel</button>
          </div>

          {mappingState.reasons?.length > 0 && (
            <div className="alert alert-info">
              <div>
                <strong>Review needed:</strong>
                <ul style={{ margin: '0.3rem 0 0', paddingInlineStart: '1.2rem' }}>
                  {mappingState.reasons.map((r, i) => <li key={i}>{r}</li>)}
                </ul>
              </div>
            </div>
          )}

          {mappingState.warnings?.length > 0 && (
            <SuccessBanner message={mappingState.warnings.join(' · ')} />
          )}

          <div className="grid-2">
            <div className="field">
              <label>Date Calendar</label>
              <select value={calendarMode} onChange={(e) => setCalendarMode(e.target.value)}>
                <option value="gc">Gregorian Calendar (G.C.)</option>
                <option value="ec">Ethiopian Calendar (E.C.)</option>
                <option value="auto">Auto-detect</option>
              </select>
            </div>
            <div className="field">
              <label>Date Order</label>
              <select value={dateFormat} onChange={(e) => setDateFormat(e.target.value)}>
                <option value="auto">Auto-detect</option>
                <option value="day_first">Day first (DD/MM/YYYY)</option>
                <option value="month_first">Month first (MM/DD/YYYY)</option>
              </select>
            </div>
          </div>

          <div className="form-grid mb-2">
            {(mappingState.fields || []).map((field) => (
              <div className="field" key={field}>
                <label>{field.replace(/_/g, ' ')}</label>
                <select
                  value={selectedMap[field] || ''}
                  onChange={(e) => setSelectedMap({ ...selectedMap, [field]: e.target.value })}
                >
                  <option value="">— Skip / Not in file —</option>
                  {(mappingState.columns || []).map((col) => (
                    <option key={col} value={col}>{col}</option>
                  ))}
                </select>
              </div>
            ))}
          </div>

          <div className="btn-group mb-2">
            <button className="btn btn-primary" type="submit" disabled={busy}>
              {busy ? 'Cleaning & activating…' : 'Clean & Activate Dataset'}
            </button>
            <Link className="btn" to="/workspace">Go to Workspace</Link>
          </div>

          {mappingState.preview_rows?.length > 0 && (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    {(mappingState.columns || []).map((c) => <th key={c}>{c}</th>)}
                  </tr>
                </thead>
                <tbody>
                  {mappingState.preview_rows.map((row, idx) => (
                    <tr key={idx}>
                      {row.map((cell, ci) => <td key={ci}>{String(cell)}</td>)}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </form>
      )}
    </div>
  );
}
