import { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { RotateCcw, Upload } from 'lucide-react';
import { api, formatMoney, formatNum } from '../api/client';
import { useAuth } from '../context/AuthContext';
import { EmptyDatasetState, ErrorBanner, KpiCard, LoadingState, PageHeader } from '../components/States';

const TOOLTIP_STYLE = {
  backgroundColor: '#0c1526',
  border: '1px solid #314d7a',
  borderRadius: '10px',
  color: '#f4f7fb',
};

export default function DashboardPage() {
  const { preferences } = useAuth();
  const [filters, setFilters] = useState({ start: '', end: '', category: '', product: '' });
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  const load = useCallback(async (activeFilters = filters) => {
    setLoading(true);
    setError('');
    try {
      const res = await api.dashboard(activeFilters);
      setData(res);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }, [filters]);

  useEffect(() => {
    load(filters);
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  function applyFilters(e) {
    e.preventDefault();
    load(filters);
  }

  function resetFilters() {
    const empty = { start: '', end: '', category: '', product: '' };
    setFilters(empty);
    load(empty);
  }

  if (loading && !data) return <LoadingState />;
  if (error && !data) return <ErrorBanner message={error} />;
  if (data?.needs_dataset) {
    return (
      <>
        <PageHeader title="Dashboard" subtitle="Your store's live KPIs and sales overview." />
        <EmptyDatasetState onLoaded={() => load(filters)} />
      </>
    );
  }

  const kpis = data?.kpis;
  const options = data?.options || { categories: [], products: [] };
  const charts = data?.charts || {};
  const currency = preferences.currency || 'ETB';

  return (
    <div>
      <PageHeader
        title="Dashboard"
        subtitle={`Active dataset: ${data?.dataset?.original_filename || '—'}`}
        actions={
          <Link className="btn btn-primary" to="/upload">
            <Upload size={16} /> Upload New Data
          </Link>
        }
      />

      <ErrorBanner message={error} onClose={() => setError('')} />

      <form className="card mb-2" onSubmit={applyFilters}>
        <div className="form-grid">
          <div className="field">
            <label>Start Date</label>
            <input
              type="date"
              value={filters.start}
              min={options.min_date}
              max={options.max_date}
              onChange={(e) => setFilters({ ...filters, start: e.target.value })}
            />
          </div>
          <div className="field">
            <label>End Date</label>
            <input
              type="date"
              value={filters.end}
              min={options.min_date}
              max={options.max_date}
              onChange={(e) => setFilters({ ...filters, end: e.target.value })}
            />
          </div>
          <div className="field">
            <label>Category</label>
            <select
              value={filters.category}
              onChange={(e) => setFilters({ ...filters, category: e.target.value })}
            >
              <option value="">All Categories</option>
              {options.categories.map((c) => <option key={c} value={c}>{c}</option>)}
            </select>
          </div>
          <div className="field">
            <label>Product</label>
            <select
              value={filters.product}
              onChange={(e) => setFilters({ ...filters, product: e.target.value })}
            >
              <option value="">All Products</option>
              {options.products.map((p) => <option key={p} value={p}>{p}</option>)}
            </select>
          </div>
          <div className="btn-group">
            <button className="btn btn-primary" type="submit">Apply</button>
            <button className="btn" type="button" onClick={resetFilters}>
              <RotateCcw size={15} /> Reset
            </button>
          </div>
        </div>
      </form>

      {!data?.has_rows ? (
        <div className="card empty-state">
          <h3>No matching sales rows</h3>
          <p className="muted">Try widening your date range or clearing your filters.</p>
          <button className="btn" onClick={resetFilters} type="button">Reset Filters</button>
        </div>
      ) : (
        <>
          <div className="grid-kpis">
            <KpiCard
              label="Net Revenue"
              value={formatMoney(kpis.revenue, currency)}
              sub={kpis.refund_count > 0 ? `Refunds: ${kpis.refund_count} (${formatMoney(kpis.refund_amount, currency)})` : 'Gross equals net'}
              accent="#20c997"
            />
            <KpiCard
              label="Transactions"
              value={formatNum(kpis.transactions)}
              sub={`Avg basket: ${formatMoney(kpis.average_transaction, currency)}`}
            />
            <KpiCard
              label="Unique Customers"
              value={kpis.customers !== null ? formatNum(kpis.customers) : 'N/A'}
              sub="From customer_id column"
              accent="#52beff"
            />
            <KpiCard
              label="Products Sold"
              value={kpis.products !== null ? formatNum(kpis.products) : 'N/A'}
              sub={kpis.average_quantity !== null ? `Avg qty/receipt: ${formatNum(kpis.average_quantity, 1)}` : 'Distinct items'}
            />
          </div>

          <div className="card mb-2">
            <div className="card-header">
              <h2>Monthly Revenue Trend ({currency})</h2>
            </div>
            <div className="chart-box">
              <ResponsiveContainer width="100%" height="100%">
                <AreaChart data={charts.monthly || []}>
                  <defs>
                    <linearGradient id="revGrad" x1="0" y1="0" x2="0" y2="1">
                      <stop offset="5%" stopColor="#20c997" stopOpacity={0.45} />
                      <stop offset="95%" stopColor="#20c997" stopOpacity={0.02} />
                    </linearGradient>
                  </defs>
                  <CartesianGrid strokeDasharray="3 3" stroke="#243a5e" />
                  <XAxis dataKey="label" stroke="#a2b6cf" fontSize={12} />
                  <YAxis stroke="#a2b6cf" fontSize={12} />
                  <Tooltip contentStyle={TOOLTIP_STYLE} formatter={(v) => formatMoney(v, currency)} />
                  <Area type="monotone" dataKey="value" stroke="#20c997" strokeWidth={2.5} fill="url(#revGrad)" />
                </AreaChart>
              </ResponsiveContainer>
            </div>
          </div>

          <div className="grid-2">
            {charts.products?.length > 0 && (
              <div className="card">
                <div className="card-header"><h3>Top Products by Revenue</h3></div>
                <div className="chart-box">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={charts.products} layout="vertical" margin={{ left: 20 }}>
                      <CartesianGrid strokeDasharray="3 3" stroke="#243a5e" />
                      <XAxis type="number" stroke="#a2b6cf" fontSize={12} />
                      <YAxis dataKey="label" type="category" width={115} stroke="#a2b6cf" fontSize={11} />
                      <Tooltip contentStyle={TOOLTIP_STYLE} formatter={(v) => formatMoney(v, currency)} />
                      <Bar dataKey="value" fill="#52beff" radius={[0, 6, 6, 0]} />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              </div>
            )}

            {charts.categories?.length > 0 && (
              <div className="card">
                <div className="card-header"><h3>Revenue by Category</h3></div>
                <div className="chart-box">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={charts.categories} layout="vertical" margin={{ left: 20 }}>
                      <CartesianGrid strokeDasharray="3 3" stroke="#243a5e" />
                      <XAxis type="number" stroke="#a2b6cf" fontSize={12} />
                      <YAxis dataKey="label" type="category" width={115} stroke="#a2b6cf" fontSize={11} />
                      <Tooltip contentStyle={TOOLTIP_STYLE} formatter={(v) => formatMoney(v, currency)} />
                      <Bar dataKey="value" fill="#20c997" radius={[0, 6, 6, 0]} />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              </div>
            )}
          </div>

          {charts.weekday?.length > 0 && (
            <div className="card">
              <div className="card-header"><h3>Sales by Day of Week</h3></div>
              <div className="chart-box">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={charts.weekday}>
                    <CartesianGrid strokeDasharray="3 3" stroke="#243a5e" />
                    <XAxis dataKey="label" stroke="#a2b6cf" fontSize={12} />
                    <YAxis stroke="#a2b6cf" fontSize={12} />
                    <Tooltip contentStyle={TOOLTIP_STYLE} formatter={(v) => formatMoney(v, currency)} />
                    <Bar dataKey="value" fill="#f59e0b" radius={[6, 6, 0, 0]} />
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
