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
import { api, formatMoney, formatNum } from '../api/client';
import { useAuth } from '../context/AuthContext';
import { EmptyDatasetState, ErrorBanner, KpiCard, LoadingState, PageHeader } from '../components/States';

const TOOLTIP_STYLE = {
  backgroundColor: '#0c1526',
  border: '1px solid #314d7a',
  borderRadius: '10px',
  color: '#f4f7fb',
};

export default function CustomersPage() {
  const { preferences } = useAuth();
  const currency = preferences.currency || 'ETB';
  const [k, setK] = useState(4);
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  async function load(nextK = k) {
    setLoading(true);
    setError('');
    try {
      setData(await api.customers(nextK));
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    load(k);
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  if (loading && !data) return <LoadingState />;
  if (error) return <ErrorBanner message={error} />;
  if (data?.needs_dataset) {
    return (
      <>
        <PageHeader title="Customer Segmentation" subtitle="RFM + K-Means unsupervised grouping." />
        <EmptyDatasetState onLoaded={() => load(k)} />
      </>
    );
  }

  return (
    <div>
      <PageHeader
        title="Customer Segmentation"
        subtitle="Unsupervised K-Means clustering on Recency, Frequency, and Monetary value (RFM)."
        actions={
          <div className="btn-group">
            <label className="small muted">Groups (k):</label>
            <select
              style={{ width: 82 }}
              value={k}
              onChange={(e) => {
                const next = Number(e.target.value);
                setK(next);
                load(next);
              }}
            >
              {[2, 3, 4, 5, 6, 7, 8].filter((n) => n <= (data?.max_k || 8)).map((n) => (
                <option key={n} value={n}>{n}</option>
              ))}
            </select>
          </div>
        }
      />

      {data?.problem ? (
        <div className="alert alert-warn">{data.problem}</div>
      ) : (
        <>
          <div className="grid-kpis">
            <KpiCard label="Customers Analyzed" value={formatNum(data.customer_count)} accent="#52beff" />
            <KpiCard label="Silhouette Score" value={formatNum(data.silhouette, 3)} sub={data.separation_band || 'Cluster separation'} accent="#20c997" />
            <KpiCard label="Cluster Stability (ARI)" value={formatNum(data.stability_ari, 3)} sub="Across 5 random seeds" />
            <KpiCard label="PCA Explained Var." value={`${formatNum(data.explained_variance, 1)}%`} sub="2D projection fidelity" />
          </div>

          <div className="grid-2">
            <div className="card">
              <div className="card-header"><h3>Segment Sizes</h3></div>
              <div className="chart-box">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={data.summary || []}>
                    <CartesianGrid strokeDasharray="3 3" stroke="#243a5e" />
                    <XAxis dataKey="display_segment" stroke="#a2b6cf" fontSize={11} />
                    <YAxis stroke="#a2b6cf" fontSize={11} />
                    <Tooltip contentStyle={TOOLTIP_STYLE} />
                    <Bar dataKey="customers" fill="#20c997" radius={[6, 6, 0, 0]} />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </div>

            {data.elbow?.length > 0 && (
              <div className="card">
                <div className="card-header"><h3>Silhouette Score by k</h3></div>
                <div className="chart-box">
                  <ResponsiveContainer width="100%" height="100%">
                    <LineChart data={data.elbow}>
                      <CartesianGrid strokeDasharray="3 3" stroke="#243a5e" />
                      <XAxis dataKey="k" stroke="#a2b6cf" fontSize={12} />
                      <YAxis stroke="#a2b6cf" fontSize={12} />
                      <Tooltip contentStyle={TOOLTIP_STYLE} />
                      <Line type="monotone" dataKey="silhouette" stroke="#52beff" strokeWidth={2.5} />
                    </LineChart>
                  </ResponsiveContainer>
                </div>
              </div>
            )}
          </div>

          <div className="card">
            <div className="card-header"><h2>Customer Groups & Practical Advice</h2></div>
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Group</th>
                    <th>Customers</th>
                    <th>Avg Recency</th>
                    <th>Avg Frequency</th>
                    <th>Avg Spend ({currency})</th>
                    <th>What to do</th>
                  </tr>
                </thead>
                <tbody>
                  {(data.summary || []).map((row) => (
                    <tr key={row.cluster}>
                      <td>
                        <strong>{row.display_segment}</strong>
                        <div className="small muted">{row.display_meaning}</div>
                      </td>
                      <td>{formatNum(row.customers)}</td>
                      <td>{formatNum(row.avg_recency, 0)} d</td>
                      <td>{formatNum(row.avg_frequency, 1)}</td>
                      <td>{formatMoney(row.avg_monetary, currency)}</td>
                      <td className="small">{row.display_advice}</td>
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
