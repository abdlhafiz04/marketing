import { useEffect, useRef, useState } from 'react';
import { Upload } from 'lucide-react';
import { api, formatNum } from '../api/client';
import { EmptyDatasetState, ErrorBanner, KpiCard, LoadingState, PageHeader, SuccessBanner } from '../components/States';

export default function InventoryPage() {
  const fileRef = useRef(null);
  const [threshold, setThreshold] = useState(15);
  const [targetDays, setTargetDays] = useState(30);
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [msg, setMsg] = useState('');

  async function load(t = threshold, d = targetDays) {
    setLoading(true);
    setError('');
    try {
      setData(await api.inventory({ threshold: t, target_days: d }));
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    load();
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  async function handleUploadInventory(file) {
    if (!file) return;
    setError('');
    setMsg('');
    try {
      const res = await api.uploadInventory(file);
      setMsg(`Uploaded inventory snapshot with ${res.row_count} products.`);
      await load();
    } catch (err) {
      setError(err.message);
    }
  }

  if (loading && !data) return <LoadingState />;
  if (error && !data) return <ErrorBanner message={error} />;
  if (data?.needs_dataset) {
    return (
      <>
        <PageHeader title="Inventory & Products" subtitle="Stock levels, velocity, and reorder alerts." />
        <EmptyDatasetState onLoaded={() => load()} />
      </>
    );
  }

  const result = data?.result || {};
  const products = result.products || [];

  return (
    <div>
      <PageHeader
        title="Inventory & Products"
        subtitle={result.inventory_source || 'Sales velocity movement analysis'}
        actions={
          <>
            <button className="btn btn-primary" type="button" onClick={() => fileRef.current?.click()}>
              <Upload size={16} /> Attach Inventory CSV/Excel
            </button>
            <input
              ref={fileRef}
              type="file"
              hidden
              accept=".csv,.xlsx,.xls"
              onChange={(e) => handleUploadInventory(e.target.files?.[0])}
            />
          </>
        }
      />

      <ErrorBanner message={error} onClose={() => setError('')} />
      <SuccessBanner message={msg} onClose={() => setMsg('')} />

      {result.warnings?.length > 0 && (
        <div className="alert alert-warn">{result.warnings.join(' · ')}</div>
      )}

      <div className="card mb-2">
        <div className="form-grid">
          <div className="field">
            <label>Low-Stock Threshold (units)</label>
            <input type="number" min={1} max={1000} value={threshold} onChange={(e) => setThreshold(Number(e.target.value))} />
          </div>
          <div className="field">
            <label>Target Coverage (days)</label>
            <input type="number" min={7} max={180} value={targetDays} onChange={(e) => setTargetDays(Number(e.target.value))} />
          </div>
          <button className="btn btn-primary" type="button" onClick={() => load(threshold, targetDays)}>
            Recalculate
          </button>
        </div>
      </div>

      {result.status !== 'ok' ? (
        <div className="alert alert-info">{result.reason || 'Inventory analysis unavailable for this dataset.'}</div>
      ) : (
        <>
          <div className="grid-kpis">
            <KpiCard label="Products Tracked" value={formatNum(result.total_products ?? products.length)} />
            <KpiCard label="Has Stock Balances" value={result.has_stock_data ? 'Yes' : 'Velocity Only'} accent={result.has_stock_data ? '#20c997' : '#f59e0b'} />
            <KpiCard label="Low-Stock Items" value={formatNum(result.low_stock_count ?? 0)} accent="#ef4444" />
            <KpiCard label="Fast-Moving" value={formatNum(result.fast_moving_count ?? 0)} accent="#52beff" />
          </div>

          <div className="card">
            <div className="card-header"><h2>Product Movement & Stock Table</h2></div>
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Product</th>
                    <th>Units Sold</th>
                    <th>Daily Velocity</th>
                    <th>Movement</th>
                    {result.has_stock_data && (
                      <>
                        <th>Stock Qty</th>
                        <th>Days Left</th>
                        <th>Reorder Qty</th>
                      </>
                    )}
                  </tr>
                </thead>
                <tbody>
                  {products.slice(0, 60).map((p, idx) => (
                    <tr key={idx}>
                      <td><strong>{p.product}</strong></td>
                      <td>{formatNum(p.units_sold)}</td>
                      <td>{formatNum(p.daily_velocity, 2)}</td>
                      <td>
                        <span className={`pill ${p.low_stock ? 'pill-danger' : 'pill-accent'}`}>
                          {p.movement}
                        </span>
                      </td>
                      {result.has_stock_data && (
                        <>
                          <td>{p.stock_qty !== null && p.stock_qty !== undefined ? formatNum(p.stock_qty) : '—'}</td>
                          <td>{p.days_to_stockout ?? '—'}</td>
                          <td>{p.reorder_qty ?? '—'}</td>
                        </>
                      )}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </>
      )}
    </div>
  );
}
