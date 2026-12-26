import { useEffect, useState } from 'react';
import {
  Bar,
  BarChart,
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { api, formatMoney } from '../api/client';
import { useAuth } from '../context/AuthContext';
import { EmptyDatasetState, ErrorBanner, LoadingState, PageHeader } from '../components/States';

const TOOLTIP_STYLE = {
  backgroundColor: '#0c1526',
  border: '1px solid #314d7a',
  borderRadius: '10px',
  color: '#f4f7fb',
};

export default function AnalyticsPage() {
  const { preferences } = useAuth();
  const currency = preferences.currency || 'ETB';
  const [period, setPeriod] = useState('weekly');
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  async function load() {
    setLoading(true);
    setError('');
    try {
      setData(await api.analytics());
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    load();
  }, []);

  if (loading) return <LoadingState />;
  if (error) return <ErrorBanner message={error} />;
  if (data?.needs_dataset) {
    return (
      <>
        <PageHeader title="Analytics" subtitle="Deep sales trends, distributions, and product breakdowns." />
        <EmptyDatasetState onLoaded={load} />
      </>
    );
  }

  const charts = data?.charts || {};
  const trendSeries = charts[period] || [];

  return (
    <div>
      <PageHeader
        title="Sales Analytics"
        subtitle={`Detailed breakdown for ${data?.dataset?.original_filename || 'active dataset'}`}
        actions={
          <div className="btn-group">
            {['daily', 'weekly', 'monthly'].map((p) => (
              <button
                key={p}
                type="button"
                className={`btn btn-sm ${period === p ? 'btn-primary' : ''}`}
                onClick={() => setPeriod(p)}
              >
                {p[0].toUpperCase() + p.slice(1)}
              </button>
            ))}
          </div>
        }
      />

      {data?.notes?.length > 0 && (
        <div className="alert alert-info">{data.notes.join(' · ')}</div>
      )}

      <div className="card mb-2">
        <div className="card-header"><h2>Revenue Over Time ({period})</h2></div>
        <div className="chart-box">
          <ResponsiveContainer width="100%" height="100%">
            <LineChart data={trendSeries}>
              <CartesianGrid strokeDasharray="3 3" stroke="#243a5e" />
              <XAxis dataKey="label" stroke="#a2b6cf" fontSize={12} />
              <YAxis stroke="#a2b6cf" fontSize={12} />
              <Tooltip contentStyle={TOOLTIP_STYLE} formatter={(v) => formatMoney(v, currency)} />
              <Line type="monotone" dataKey="value" stroke="#20c997" strokeWidth={2.2} dot={false} />
            </LineChart>
          </ResponsiveContainer>
        </div>
      </div>

      <div className="grid-2">
        {charts.best_selling?.length > 0 && (
          <div className="card">
            <div className="card-header">
              <h3>Best-Selling Products ({charts.best_selling_metric === 'quantity' ? 'Units' : currency})</h3>
            </div>
            <div className="chart-box">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={charts.best_selling} layout="vertical" margin={{ left: 20 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#243a5e" />
                  <XAxis type="number" stroke="#a2b6cf" fontSize={11} />
                  <YAxis dataKey="label" type="category" width={115} stroke="#a2b6cf" fontSize={11} />
                  <Tooltip contentStyle={TOOLTIP_STYLE} />
                  <Bar dataKey="value" fill="#52beff" radius={[0, 6, 6, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          </div>
        )}

        {charts.weekday?.length > 0 && (
          <div className="card">
            <div className="card-header"><h3>Weekday Revenue</h3></div>
            <div className="chart-box">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={charts.weekday}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#243a5e" />
                  <XAxis dataKey="label" stroke="#a2b6cf" fontSize={11} />
                  <YAxis stroke="#a2b6cf" fontSize={11} />
                  <Tooltip contentStyle={TOOLTIP_STYLE} formatter={(v) => formatMoney(v, currency)} />
                  <Bar dataKey="value" fill="#f59e0b" radius={[6, 6, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          </div>
        )}

        {charts.distribution?.length > 0 && (
          <div className="card">
            <div className="card-header"><h3>Transaction Value Distribution</h3></div>
            <div className="chart-box">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={charts.distribution}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#243a5e" />
                  <XAxis dataKey="label" stroke="#a2b6cf" fontSize={10} interval={1} />
                  <YAxis stroke="#a2b6cf" fontSize={11} />
                  <Tooltip contentStyle={TOOLTIP_STYLE} />
                  <Bar dataKey="count" fill="#20c997" radius={[6, 6, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          </div>
        )}

        {charts.customer_orders?.length > 0 && (
          <div className="card">
            <div className="card-header"><h3>Orders per Customer</h3></div>
            <div className="chart-box">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={charts.customer_orders}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#243a5e" />
                  <XAxis dataKey="label" stroke="#a2b6cf" fontSize={10} interval={1} />
                  <YAxis stroke="#a2b6cf" fontSize={11} />
                  <Tooltip contentStyle={TOOLTIP_STYLE} />
                  <Bar dataKey="count" fill="#52beff" radius={[6, 6, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
