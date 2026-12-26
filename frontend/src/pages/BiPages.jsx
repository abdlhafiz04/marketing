import { useEffect, useState } from 'react';
import {
  Area,
  Bar,
  BarChart,
  CartesianGrid,
  ComposedChart,
  Legend,
  Line,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { Lightbulb } from 'lucide-react';
import { api, formatMoney, formatNum } from '../api/client';
import { useAuth } from '../context/AuthContext';
import { EmptyDatasetState, ErrorBanner, KpiCard, LoadingState, PageHeader } from '../components/States';

const TOOLTIP_STYLE = {
  backgroundColor: '#0c1526',
  border: '1px solid #314d7a',
  borderRadius: '10px',
  color: '#f4f7fb',
};

export function ForecastingPage() {
  const { preferences } = useAuth();
  const currency = preferences.currency || 'ETB';
  const [frequency, setFrequency] = useState('weekly');
  const [horizon, setHorizon] = useState(8);
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  async function load(freq = frequency, h = horizon) {
    setLoading(true);
    setError('');
    try {
      setData(await api.forecasting({ frequency: freq, horizon: h }));
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    load(frequency, horizon);
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  if (loading && !data) return <LoadingState />;
  if (error) return <ErrorBanner message={error} />;
  if (data?.needs_dataset) {
    return (
      <>
        <PageHeader title="Sales Forecasting" subtitle="Multi-model sales forecasting with chronological validation." />
        <EmptyDatasetState onLoaded={() => load()} />
      </>
    );
  }

  const combined = [];
  if (data?.status === 'ok') {
    (data.history || []).forEach((pt) => combined.push({ date: pt.label, actual: pt.value }));
    (data.test_prediction || []).forEach((pt) => {
      const existing = combined.find((c) => c.date === pt.label);
      if (existing) existing.test_pred = pt.value;
    });
    (data.forecast || []).forEach((r) => {
      combined.push({
        date: String(r.period_start).slice(0, 10),
        forecast: Number(r.forecast),
        lower: Number(r.lower),
        upper: Number(r.upper),
      });
    });
  }

  return (
    <div>
      <PageHeader
        title="Sales Forecasting"
        subtitle="Compares Linear Regression, Random Forest, and Gradient Boosting using chronological hold-out MAE."
        actions={
          <div className="btn-group">
            <select
              style={{ width: 120 }}
              value={frequency}
              onChange={(e) => {
                const next = e.target.value;
                const h = next === 'monthly' ? 3 : 8;
                setFrequency(next);
                setHorizon(h);
                load(next, h);
              }}
            >
              <option value="weekly">Weekly</option>
              <option value="monthly">Monthly</option>
            </select>
            <input
              type="number"
              style={{ width: 80 }}
              min={1}
              max={frequency === 'monthly' ? 12 : 26}
              value={horizon}
              onChange={(e) => setHorizon(Number(e.target.value))}
            />
            <button className="btn btn-primary btn-sm" type="button" onClick={() => load(frequency, horizon)}>
              Run Forecast
            </button>
          </div>
        }
      />

      {data?.status !== 'ok' ? (
        <div className="alert alert-warn">{data?.message || 'Not enough history for forecasting yet.'}</div>
      ) : (
        <>
          <div className="grid-kpis">
            <KpiCard label="Winning Model" value={data.selected_model} accent="#20c997" />
            <KpiCard label="Test MAE" value={formatMoney(data.metrics?.mae, currency)} sub={`Baseline MAE: ${formatMoney(data.baseline_metrics?.mae, currency)}`} />
            <KpiCard label="Test RMSE" value={formatMoney(data.metrics?.rmse, currency)} />
            <KpiCard label="Periods Used" value={`${data.periods_train} / ${data.periods_test}`} sub="Train / chronological test" accent="#52beff" />
          </div>

          {data.notes?.length > 0 && <div className="alert alert-info">{data.notes.join(' · ')}</div>}

          <div className="card mb-2">
            <div className="card-header"><h2>Actual History & Future Forecast ({currency})</h2></div>
            <div className="chart-box" style={{ height: 330 }}>
              <ResponsiveContainer width="100%" height="100%">
                <ComposedChart data={combined}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#243a5e" />
                  <XAxis dataKey="date" stroke="#a2b6cf" fontSize={11} />
                  <YAxis stroke="#a2b6cf" fontSize={11} />
                  <Tooltip contentStyle={TOOLTIP_STYLE} formatter={(v) => formatMoney(v, currency)} />
                  <Legend />
                  <Area type="monotone" dataKey="upper" stroke="none" fill="rgba(32,201,151,0.14)" name="Upper Band" />
                  <Line type="monotone" dataKey="actual" stroke="#52beff" strokeWidth={2} dot={false} name="Actual Sales" />
                  <Line type="monotone" dataKey="test_pred" stroke="#f59e0b" strokeWidth={2} strokeDasharray="4 4" dot={false} name="Model Test" />
                  <Line type="monotone" dataKey="forecast" stroke="#20c997" strokeWidth={2.5} dot={{ r: 3 }} name="Forecast" />
                </ComposedChart>
              </ResponsiveContainer>
            </div>
          </div>

          <div className="card">
            <div className="card-header"><h3>Model Validation Comparison</h3></div>
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Model</th>
                    <th>Test MAE</th>
                    <th>Test RMSE</th>
                    <th>MAPE</th>
                    <th>Expanding CV MAE</th>
                    <th>Status</th>
                  </tr>
                </thead>
                <tbody>
                  {(data.model_comparison || []).map((m) => (
                    <tr key={m.model}>
                      <td><strong>{m.model}</strong></td>
                      <td>{formatMoney(m.mae, currency)}</td>
                      <td>{formatMoney(m.rmse, currency)}</td>
                      <td>{m.mape !== null ? `${formatNum(m.mape, 1)}%` : '—'}</td>
                      <td>{m.tscv_mae !== null ? formatMoney(m.tscv_mae, currency) : '—'}</td>
                      <td>{m.selected ? <span className="pill pill-primary">Selected</span> : <span className="muted small">Candidate</span>}</td>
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

export function ProfitabilityPage() {
  const { preferences } = useAuth();
  const currency = preferences.currency || 'ETB';
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  async function load() {
    setLoading(true);
    try { setData(await api.profitability()); } catch (err) { setError(err.message); } finally { setLoading(false); }
  }
  useEffect(() => { load(); }, []);

  if (loading) return <LoadingState />;
  if (error) return <ErrorBanner message={error} />;
  if (data?.needs_dataset) return <><PageHeader title="Profitability" /><EmptyDatasetState onLoaded={load} /></>;

  const res = data?.result || {};
  return (
    <div>
      <PageHeader title="Profitability Analysis" subtitle="True gross profit and margins computed strictly from real unit_cost data." />
      {res.status !== 'ok' ? (
        <div className="alert alert-info">{res.reason}</div>
      ) : (
        <>
          <div className="grid-kpis">
            <KpiCard label="Total Revenue" value={formatMoney(res.total_revenue, currency)} />
            <KpiCard label="Total Cost (COGS)" value={formatMoney(res.total_cost, currency)} />
            <KpiCard label="Gross Profit" value={formatMoney(res.total_profit, currency)} accent="#20c997" />
            <KpiCard label="Gross Margin" value={`${formatNum(res.margin_pct, 1)}%`} accent="#52beff" />
          </div>

          {res.monthly_trend?.length > 0 && (
            <div className="card mb-2">
              <div className="card-header"><h3>Monthly Revenue vs Cost vs Profit</h3></div>
              <div className="chart-box">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={res.monthly_trend}>
                    <CartesianGrid strokeDasharray="3 3" stroke="#243a5e" />
                    <XAxis dataKey="period" stroke="#a2b6cf" fontSize={12} />
                    <YAxis stroke="#a2b6cf" fontSize={12} />
                    <Tooltip contentStyle={TOOLTIP_STYLE} formatter={(v) => formatMoney(v, currency)} />
                    <Legend />
                    <Bar dataKey="revenue" fill="#52beff" name="Revenue" />
                    <Bar dataKey="cost" fill="#f59e0b" name="Cost" />
                    <Bar dataKey="profit" fill="#20c997" name="Profit" />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </div>
          )}

          <div className="card">
            <div className="card-header"><h3>Top Margin Products</h3></div>
            <div className="table-wrap">
              <table>
                <thead>
                  <tr><th>Product</th><th>Revenue</th><th>Cost</th><th>Profit</th><th>Margin %</th></tr>
                </thead>
                <tbody>
                  {(res.top_products || []).map((p, i) => (
                    <tr key={i}>
                      <td><strong>{p.product}</strong></td>
                      <td>{formatMoney(p.revenue, currency)}</td>
                      <td>{formatMoney(p.cost, currency)}</td>
                      <td style={{ color: 'var(--primary)' }}>{formatMoney(p.profit, currency)}</td>
                      <td>{formatNum(p.margin_pct, 1)}%</td>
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

export function BasketPage() {
  const [minSupport, setMinSupport] = useState(0.01);
  const [minConfidence, setMinConfidence] = useState(0.15);
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  async function load(sup = minSupport, conf = minConfidence) {
    setLoading(true);
    try { setData(await api.basket({ min_support: sup, min_confidence: conf })); }
    catch (err) { setError(err.message); }
    finally { setLoading(false); }
  }
  useEffect(() => { load(); }, []); // eslint-disable-line react-hooks/exhaustive-deps

  if (loading && !data) return <LoadingState />;
  if (error) return <ErrorBanner message={error} />;
  if (data?.needs_dataset) return <><PageHeader title="Market Basket Analysis" /><EmptyDatasetState onLoaded={() => load()} /></>;

  const res = data?.result || {};
  return (
    <div>
      <PageHeader title="Market Basket Analysis" subtitle="Apriori association rules showing items frequently bought together." />
      <div className="card mb-2">
        <div className="form-grid">
          <div className="field">
            <label>Min Support ({(minSupport * 100).toFixed(1)}%)</label>
            <input type="range" min="0.005" max="0.2" step="0.005" value={minSupport} onChange={(e) => setMinSupport(Number(e.target.value))} />
          </div>
          <div className="field">
            <label>Min Confidence ({(minConfidence * 100).toFixed(0)}%)</label>
            <input type="range" min="0.05" max="0.9" step="0.05" value={minConfidence} onChange={(e) => setMinConfidence(Number(e.target.value))} />
          </div>
          <button className="btn btn-primary" type="button" onClick={() => load(minSupport, minConfidence)}>Apply</button>
        </div>
      </div>

      {res.status !== 'ok' ? (
        <div className="alert alert-info">{res.reason}</div>
      ) : (
        <div className="card">
          <div className="card-header"><h3>Association Rules ({res.rules?.length || 0})</h3></div>
          <div className="table-wrap">
            <table>
              <thead><tr><th>If customer buys…</th><th>They also buy…</th><th>Receipts</th><th>Support</th><th>Confidence</th><th>Lift</th></tr></thead>
              <tbody>
                {(res.rules || []).map((r, i) => (
                  <tr key={i}>
                    <td><strong>{r.antecedent}</strong></td>
                    <td>{r.consequent}</td>
                    <td>{r.count}</td>
                    <td>{r.support_pct}%</td>
                    <td>{r.confidence_pct}%</td>
                    <td><span className="pill pill-primary">{formatNum(r.lift, 2)}×</span></td>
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

export function InsightsPage() {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  async function load() {
    setLoading(true);
    try { setData(await api.insights()); } catch (err) { setError(err.message); } finally { setLoading(false); }
  }
  useEffect(() => { load(); }, []);

  if (loading) return <LoadingState />;
  if (error) return <ErrorBanner message={error} />;
  if (data?.needs_dataset) return <><PageHeader title="Business Insights" /><EmptyDatasetState onLoaded={load} /></>;

  return (
    <div>
      <PageHeader title="Business Insights" subtitle="Plain-language findings computed directly from your sales data." />
      <div className="grid-2">
        {(data?.items || []).map((item, i) => (
          <div className="card" key={i}>
            <h3 style={{ display: 'flex', alignItems: 'center', gap: '0.45rem', color: 'var(--primary)' }}>
              <Lightbulb size={18} /> {item.title}
            </h3>
            <p>{item.text}</p>
            {item.how && <p className="small muted" style={{ marginBottom: 0 }}><strong>How we found this:</strong> {item.how}</p>}
          </div>
        ))}
      </div>
    </div>
  );
}

export function SimulatorPage() {
  const { preferences } = useAuth();
  const currency = preferences.currency || 'ETB';
  const [inputs, setInputs] = useState({ price_pct: 5, volume_pct: 0, cost_pct: 0, demand_pct: 0, customer_pct: 0 });
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  async function load(params = inputs) {
    setLoading(true);
    try { setData(await api.simulator(params)); } catch (err) { setError(err.message); } finally { setLoading(false); }
  }
  useEffect(() => { load(inputs); }, []); // eslint-disable-line react-hooks/exhaustive-deps

  if (loading && !data) return <LoadingState />;
  if (error) return <ErrorBanner message={error} />;
  if (data?.needs_dataset) return <><PageHeader title="What-If Simulator" /><EmptyDatasetState onLoaded={() => load()} /></>;

  const res = data?.result || {};
  return (
    <div>
      <PageHeader title="What-If Business Simulator" subtitle="Hypothetical scenario modeling — never modifies your real dataset." />
      <div className="card mb-2">
        <div className="form-grid">
          {[
            ['price_pct', 'Price Change', -50, 100],
            ['volume_pct', 'Volume Change', -50, 150],
            ['cost_pct', 'Cost Change', -50, 100],
            ['demand_pct', 'Demand Shift', -50, 100],
            ['customer_pct', 'Customer Growth', -50, 100],
          ].map(([key, label, min, max]) => (
            <div className="field" key={key}>
              <label>{label}: {inputs[key] > 0 ? `+${inputs[key]}` : inputs[key]}%</label>
              <input
                type="range"
                min={min}
                max={max}
                value={inputs[key]}
                onChange={(e) => setInputs({ ...inputs, [key]: Number(e.target.value) })}
              />
            </div>
          ))}
          <button className="btn btn-primary" type="button" onClick={() => load(inputs)}>Simulate</button>
        </div>
      </div>

      {res.status === 'ok' && (
        <>
          <div className="grid-kpis">
            <KpiCard label="Baseline Revenue" value={formatMoney(res.baseline?.revenue, currency)} />
            <KpiCard label="Simulated Revenue" value={formatMoney(res.simulated?.revenue, currency)} accent="#20c997" />
            <KpiCard
              label="Revenue Delta"
              value={formatMoney(res.delta?.revenue, currency)}
              sub={`${res.delta?.revenue_pct > 0 ? '+' : ''}${formatNum(res.delta?.revenue_pct, 1)}%`}
              accent={res.delta?.revenue >= 0 ? '#20c997' : '#ef4444'}
            />
            <KpiCard
              label={res.has_cost ? 'Simulated Profit' : 'Simulated Qty'}
              value={res.has_cost ? formatMoney(res.simulated?.profit, currency) : formatNum(res.simulated?.quantity)}
              accent="#52beff"
            />
          </div>

          {res.categories?.length > 0 && (
            <div className="card">
              <div className="card-header"><h3>Category Revenue Comparison</h3></div>
              <div className="chart-box">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={res.categories}>
                    <CartesianGrid strokeDasharray="3 3" stroke="#243a5e" />
                    <XAxis dataKey="category" stroke="#a2b6cf" fontSize={11} />
                    <YAxis stroke="#a2b6cf" fontSize={11} />
                    <Tooltip contentStyle={TOOLTIP_STYLE} formatter={(v) => formatMoney(v, currency)} />
                    <Legend />
                    <Bar dataKey="base_revenue" fill="#52beff" name="Baseline" />
                    <Bar dataKey="sim_revenue" fill="#20c997" name="Simulated" />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </div>
          )}
        </>
      )}
    </div>
  );
}
