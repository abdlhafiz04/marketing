import { useEffect, useRef, useState } from 'react';
import { CheckCircle2, Download, Pencil, RotateCcw, Trash2, Upload } from 'lucide-react';
import { api, formatMoney, formatNum } from '../api/client';
import { useAuth } from '../context/AuthContext';
import { EmptyDatasetState, ErrorBanner, KpiCard, LoadingState, PageHeader, SuccessBanner } from '../components/States';

export function DataQualityPage() {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  async function load() {
    setLoading(true);
    try { setData(await api.dataQuality()); } catch (err) { setError(err.message); } finally { setLoading(false); }
  }
  useEffect(() => { load(); }, []);

  if (loading) return <LoadingState />;
  if (error) return <ErrorBanner message={error} />;
  if (data?.needs_dataset) return <><PageHeader title="Data Quality" /><EmptyDatasetState onLoaded={load} /></>;

  const rep = data?.report || {};
  return (
    <div>
      <PageHeader title="Data Quality Checker" subtitle="Automatic audit of completeness, duplicates, dates, and outliers." />
      <div className="grid-kpis">
        <KpiCard label="Quality Score" value={`${rep.score ?? 0}/100`} sub={`Grade ${rep.grade || '—'}`} accent={rep.score >= 80 ? '#20c997' : '#f59e0b'} />
        <KpiCard label="Total Rows" value={formatNum(rep.total_rows)} />
        <KpiCard label="Duplicates" value={formatNum(rep.duplicate_count)} sub={`${rep.duplicate_pct ?? 0}%`} />
        <KpiCard label="Critical Rows" value={formatNum(rep.critical_rows)} accent={rep.critical_rows > 0 ? '#ef4444' : '#20c997'} />
      </div>

      <div className="grid-2">
        <div className="card">
          <div className="card-header"><h3>Issues Detected ({rep.issues?.length || 0})</h3></div>
          {!rep.issues?.length ? (
            <p className="muted">No data quality issues detected.</p>
          ) : (
            <div style={{ display: 'grid', gap: '0.6rem' }}>
              {rep.issues.map((iss, i) => (
                <div key={i} className={`alert ${iss.severity === 'critical' ? 'alert-error' : 'alert-warn'}`} style={{ marginBottom: 0 }}>
                  <div><strong>{iss.type.replace(/_/g, ' ')}</strong> — {iss.detail}</div>
                </div>
              ))}
            </div>
          )}
        </div>

        <div className="card">
          <div className="card-header"><h3>Recommendations</h3></div>
          <ul style={{ margin: 0, paddingInlineStart: '1.2rem', color: 'var(--ink-soft)' }}>
            {(rep.recommendations || []).map((r, i) => <li key={i} style={{ marginBottom: '0.45rem' }}>{r}</li>)}
          </ul>
        </div>
      </div>

      {rep.missing_by_column?.length > 0 && (
        <div className="card">
          <div className="card-header"><h3>Missing Values by Column</h3></div>
          <div className="table-wrap">
            <table>
              <thead><tr><th>Column</th><th>Missing Count</th><th>Missing %</th><th>Type</th></tr></thead>
              <tbody>
                {rep.missing_by_column.map((c) => (
                  <tr key={c.column}><td><strong>{c.column}</strong></td><td>{formatNum(c.missing_count)}</td><td>{c.missing_pct}%</td><td>{c.dtype}</td></tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}

export function AnomaliesPage() {
  const { preferences } = useAuth();
  const currency = preferences.currency || 'ETB';
  const [severity, setSeverity] = useState('all');
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  async function load(sev = severity) {
    setLoading(true);
    try { setData(await api.anomalies(sev)); } catch (err) { setError(err.message); } finally { setLoading(false); }
  }
  useEffect(() => { load(); }, []); // eslint-disable-line react-hooks/exhaustive-deps

  if (loading && !data) return <LoadingState />;
  if (error) return <ErrorBanner message={error} />;
  if (data?.needs_dataset) return <><PageHeader title="Anomaly Detection" /><EmptyDatasetState onLoaded={() => load()} /></>;

  const res = data?.result || {};
  const summary = res.summary || {};
  return (
    <div>
      <PageHeader
        title="Anomaly Detection"
        subtitle="Statistical outliers (Z-score & IQR) — signals to investigate, not proof of fraud."
        actions={
          <div className="btn-group">
            {['all', 'high', 'medium', 'low'].map((s) => (
              <button
                key={s}
                type="button"
                className={`btn btn-sm ${severity === s ? 'btn-primary' : ''}`}
                onClick={() => { setSeverity(s); load(s); }}
              >
                {s[0].toUpperCase() + s.slice(1)}
              </button>
            ))}
          </div>
        }
      />

      <div className="grid-kpis">
        <KpiCard label="Total Alerts" value={formatNum(summary.total)} />
        <KpiCard label="High Severity" value={formatNum(summary.high)} accent="#ef4444" />
        <KpiCard label="Medium Severity" value={formatNum(summary.medium)} accent="#f59e0b" />
        <KpiCard label="Low Severity" value={formatNum(summary.low)} accent="#52beff" />
      </div>

      <div className="card">
        <div className="table-wrap">
          <table>
            <thead><tr><th>Type</th><th>Date</th><th>Target</th><th>Observed</th><th>Expected</th><th>Severity</th><th>Explanation</th></tr></thead>
            <tbody>
              {(res.anomalies || []).map((a, i) => (
                <tr key={i}>
                  <td><strong>{a.type}</strong></td>
                  <td>{a.date}</td>
                  <td>{a.target}</td>
                  <td>{formatMoney(a.observed, currency)}</td>
                  <td>{formatMoney(a.expected, currency)}</td>
                  <td><span className={`pill ${a.severity === 'high' ? 'pill-danger' : a.severity === 'medium' ? 'pill-warn' : 'pill-accent'}`}>{a.severity}</span></td>
                  <td className="small muted">{a.explanation}</td>
                </tr>
              ))}
              {!res.anomalies?.length && (
                <tr><td colSpan={7} className="muted" style={{ textAlign: 'center', padding: '1.5rem' }}>No anomalies match this filter.</td></tr>
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}

export function ComparePage() {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  async function load(params = {}) {
    setLoading(true);
    setError('');
    try { setData(await api.compare(params)); } catch (err) { setError(err.message); } finally { setLoading(false); }
  }
  useEffect(() => { load(); }, []);

  async function reset() {
    await api.resetCompare();
    await load();
  }

  if (loading && !data) return <LoadingState />;
  if (error) return <ErrorBanner message={error} />;

  const datasets = data?.datasets || [];
  const res = data?.result;

  return (
    <div>
      <PageHeader
        title="Dataset Comparison"
        subtitle="Select two different datasets side-by-side (selections persist in SQLite)."
        actions={
          <button className="btn btn-sm" type="button" onClick={reset}>
            <RotateCcw size={14} /> Reset Selections
          </button>
        }
      />

      {data?.error && <div className="alert alert-warn">{data.error}</div>}

      <div className="card mb-2">
        <div className="grid-2" style={{ marginBottom: 0 }}>
          <div className="field">
            <label>Dataset A</label>
            <select
              value={data?.id_a || ''}
              onChange={(e) => load({ dataset_a: e.target.value })}
            >
              <option value="">Choose Dataset A…</option>
              {datasets.map((d) => <option key={d.id} value={d.id}>{d.original_filename}</option>)}
            </select>
          </div>
          <div className="field">
            <label>Dataset B</label>
            <select
              value={data?.id_b || ''}
              onChange={(e) => load({ dataset_b: e.target.value })}
            >
              <option value="">Choose Dataset B…</option>
              {datasets.map((d) => <option key={d.id} value={d.id}>{d.original_filename}</option>)}
            </select>
          </div>
        </div>
      </div>

      {res && (
        <div className="card">
          <div className="card-header"><h3>Comparison Result</h3></div>
          <pre className="mono small" style={{ overflowX: 'auto', whiteSpace: 'pre-wrap' }}>
            {JSON.stringify(res, null, 2)}
          </pre>
        </div>
      )}
    </div>
  );
}

export function MarketReferencePage() {
  const fileRef = useRef(null);
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [msg, setMsg] = useState('');

  async function load() {
    setLoading(true);
    try { setData(await api.marketReference()); } catch (err) { setError(err.message); } finally { setLoading(false); }
  }
  useEffect(() => { load(); }, []);

  async function handleUpload(file) {
    if (!file) return;
    setError('');
    setMsg('');
    try {
      const res = await api.uploadMarketReference(file);
      setMsg(`Loaded ${res.ref_info?.rows} ETB reference rows.`);
      await load();
    } catch (err) {
      setError(err.message);
    }
  }

  if (loading && !data) return <LoadingState />;
  const info = data?.ref_info || {};
  const comp = data?.comparison || {};

  return (
    <div>
      <PageHeader
        title="Ethiopian Market-Price Reference"
        subtitle="Compare store prices against separate WFP/ESS public CSV benchmarks (never mixed with POS data)."
        actions={
          <>
            <button className="btn btn-primary" type="button" onClick={() => fileRef.current?.click()}>
              <Upload size={16} /> Upload Reference CSV
            </button>
            <input ref={fileRef} type="file" hidden accept=".csv" onChange={(e) => handleUpload(e.target.files?.[0])} />
          </>
        }
      />

      <ErrorBanner message={error} onClose={() => setError('')} />
      <SuccessBanner message={msg} onClose={() => setMsg('')} />

      <div className="card mb-2">
        <h3>Reference File Status</h3>
        <p className="muted small">
          {info.status === 'ok'
            ? `Loaded ${formatNum(info.rows)} rows · Latest date: ${info.latest_date || 'unknown'}`
            : (info.warning || 'No public market reference CSV uploaded yet.')}
        </p>
      </div>

      {comp.matches?.length > 0 && (
        <div className="card">
          <div className="card-header"><h3>Matched Store vs Public Market Prices (ETB)</h3></div>
          <div className="table-wrap">
            <table>
              <thead><tr><th>Store Product</th><th>Reference Item</th><th>Store Price</th><th>Ref Avg</th><th>Confidence</th><th>Status</th></tr></thead>
              <tbody>
                {comp.matches.map((m, i) => (
                  <tr key={i}>
                    <td><strong>{m.store_product}</strong></td>
                    <td>{m.ref_commodity}</td>
                    <td>{formatNum(m.store_avg_etb, 2)}</td>
                    <td>{formatNum(m.ref_avg_etb, 2)}</td>
                    <td>{m.confidence}%</td>
                    <td><span className="pill pill-accent">{m.match_quality || 'matched'}</span></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}

export function WorkspacePage() {
  const { refresh } = useAuth();
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [msg, setMsg] = useState('');
  const [renamingId, setRenamingId] = useState(null);
  const [renameValue, setRenameValue] = useState('');

  async function load() {
    setLoading(true);
    try { setData(await api.listDatasets()); } catch (err) { setError(err.message); } finally { setLoading(false); }
  }
  useEffect(() => { load(); }, []);

  async function activate(id) {
    try {
      await api.activateDataset(id);
      setMsg('Active dataset updated.');
      await Promise.all([load(), refresh()]);
    } catch (err) { setError(err.message); }
  }

  async function remove(id) {
    if (!window.confirm('Delete this dataset and its cleaned files?')) return;
    try {
      await api.deleteDataset(id);
      setMsg('Dataset deleted.');
      await Promise.all([load(), refresh()]);
    } catch (err) { setError(err.message); }
  }

  async function saveRename(id) {
    try {
      await api.renameDataset(id, renameValue);
      setRenamingId(null);
      setMsg('Dataset renamed.');
      await Promise.all([load(), refresh()]);
    } catch (err) { setError(err.message); }
  }

  if (loading && !data) return <LoadingState />;
  const datasets = data?.datasets || [];

  return (
    <div>
      <PageHeader title="Workspace" subtitle="Manage all uploaded datasets, rename, switch active file, or download cleaned copies." />
      <ErrorBanner message={error} onClose={() => setError('')} />
      <SuccessBanner message={msg} onClose={() => setMsg('')} />

      {!datasets.length ? (
        <EmptyDatasetState onLoaded={load} />
      ) : (
        <div className="card">
          <div className="table-wrap">
            <table>
              <thead><tr><th>Dataset Name</th><th>Rows</th><th>Status</th><th>Quality</th><th>Actions</th></tr></thead>
              <tbody>
                {datasets.map((d) => {
                  const isActive = d.id === data.active_dataset_id;
                  return (
                    <tr key={d.id}>
                      <td>
                        {renamingId === d.id ? (
                          <div className="btn-group">
                            <input
                              style={{ width: 200 }}
                              value={renameValue}
                              onChange={(e) => setRenameValue(e.target.value)}
                            />
                            <button className="btn btn-primary btn-sm" type="button" onClick={() => saveRename(d.id)}>Save</button>
                            <button className="btn btn-sm" type="button" onClick={() => setRenamingId(null)}>Cancel</button>
                          </div>
                        ) : (
                          <strong>{d.original_filename}</strong>
                        )}
                      </td>
                      <td>{formatNum(d.row_count)}</td>
                      <td>
                        <span className={`pill ${isActive ? 'pill-primary' : d.status === 'ready' ? 'pill-accent' : 'pill-warn'}`}>
                          {isActive ? 'Active' : d.status}
                        </span>
                      </td>
                      <td>{d.quality_score !== null && d.quality_score !== undefined ? `${d.quality_score}/100` : '—'}</td>
                      <td>
                        <div className="btn-group">
                          {!isActive && d.status === 'ready' && (
                            <button className="btn btn-primary btn-sm" type="button" onClick={() => activate(d.id)}>
                              <CheckCircle2 size={13} /> Activate
                            </button>
                          )}
                          <button
                            className="btn btn-sm"
                            type="button"
                            onClick={() => { setRenamingId(d.id); setRenameValue(d.original_filename); }}
                          >
                            <Pencil size={13} />
                          </button>
                          {d.status === 'ready' && (
                            <a className="btn btn-sm" href={api.cleanedDownloadUrl(d.id, 'csv')} title="Download cleaned CSV">
                              <Download size={13} />
                            </a>
                          )}
                          <button className="btn btn-danger btn-sm" type="button" onClick={() => remove(d.id)}>
                            <Trash2 size={13} />
                          </button>
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}
