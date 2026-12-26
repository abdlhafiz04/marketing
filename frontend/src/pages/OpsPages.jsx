import { useEffect, useState } from 'react';
import { Bell, Check, Download, Play, Trash2 } from 'lucide-react';
import { api } from '../api/client';
import { useAuth } from '../context/AuthContext';
import { EmptyDatasetState, ErrorBanner, LoadingState, PageHeader, SuccessBanner } from '../components/States';

export function NotificationsPage() {
  const { setUnreadNotifications } = useAuth();
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  async function load() {
    setLoading(true);
    try {
      const res = await api.notifications();
      setData(res);
      setUnreadNotifications(res.unread_count || 0);
    } catch (err) { setError(err.message); }
    finally { setLoading(false); }
  }
  useEffect(() => { load(); }, []); // eslint-disable-line react-hooks/exhaustive-deps

  if (loading && !data) return <LoadingState />;
  if (error) return <ErrorBanner message={error} />;

  return (
    <div>
      <PageHeader
        title="Notifications"
        subtitle="Dataset processing alerts, quality updates, and scheduled report logs."
        actions={
          <button
            className="btn btn-sm"
            type="button"
            onClick={async () => { await api.markAllNotificationsRead(); await load(); }}
          >
            <Check size={14} /> Mark All Read
          </button>
        }
      />

      <div className="card">
        {!data?.items?.length ? (
          <p className="muted">No notifications yet.</p>
        ) : (
          <div style={{ display: 'grid', gap: '0.65rem' }}>
            {data.items.map((n) => (
              <div
                key={n.id}
                className={`alert ${n.severity === 'warning' ? 'alert-warn' : n.severity === 'success' ? 'alert-success' : 'alert-info'}`}
                style={{ opacity: n.is_read ? 0.7 : 1, marginBottom: 0 }}
              >
                <div>
                  <strong style={{ display: 'flex', alignItems: 'center', gap: '0.4rem' }}>
                    <Bell size={14} /> {n.title}
                  </strong>
                  <div className="small">{n.message}</div>
                </div>
                <div className="btn-group">
                  {!n.is_read && (
                    <button className="btn btn-sm" type="button" onClick={async () => { await api.markNotificationRead(n.id); await load(); }}>
                      Read
                    </button>
                  )}
                  <button className="btn btn-danger btn-sm" type="button" onClick={async () => { await api.deleteNotification(n.id); await load(); }}>
                    <Trash2 size={13} />
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}

export function SchedulerPage() {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [msg, setMsg] = useState('');
  const [form, setForm] = useState({ dataset_id: '', report_type: 'summary', format: 'pdf', frequency: 'weekly', run_time: '08:00' });

  async function load() {
    setLoading(true);
    try { setData(await api.scheduler()); } catch (err) { setError(err.message); } finally { setLoading(false); }
  }
  useEffect(() => { load(); }, []);

  async function create(e) {
    e.preventDefault();
    setError('');
    try {
      await api.createSchedule(form);
      setMsg('Schedule created.');
      await load();
    } catch (err) { setError(err.message); }
  }

  if (loading && !data) return <LoadingState />;

  return (
    <div>
      <PageHeader title="Report Scheduler" subtitle="Automate recurring PDF, Excel, or CSV report generation." />
      <ErrorBanner message={error} onClose={() => setError('')} />
      <SuccessBanner message={msg} onClose={() => setMsg('')} />

      <form className="card mb-2" onSubmit={create}>
        <div className="form-grid">
          <div className="field">
            <label>Dataset</label>
            <select value={form.dataset_id} onChange={(e) => setForm({ ...form, dataset_id: e.target.value })}>
              <option value="">Active Dataset</option>
              {(data?.datasets || []).map((d) => <option key={d.id} value={d.id}>{d.original_filename}</option>)}
            </select>
          </div>
          <div className="field">
            <label>Report Type</label>
            <select value={form.report_type} onChange={(e) => setForm({ ...form, report_type: e.target.value })}>
              {(data?.export_types || ['summary']).map((t) => <option key={t} value={t}>{t}</option>)}
            </select>
          </div>
          <div className="field">
            <label>Format</label>
            <select value={form.format} onChange={(e) => setForm({ ...form, format: e.target.value })}>
              <option value="pdf">PDF</option>
              <option value="excel">Excel</option>
              <option value="csv">CSV</option>
            </select>
          </div>
          <div className="field">
            <label>Frequency</label>
            <select value={form.frequency} onChange={(e) => setForm({ ...form, frequency: e.target.value })}>
              <option value="daily">Daily</option>
              <option value="weekly">Weekly</option>
              <option value="monthly">Monthly</option>
            </select>
          </div>
          <div className="field">
            <label>Time (EAT)</label>
            <input type="time" value={form.run_time} onChange={(e) => setForm({ ...form, run_time: e.target.value })} />
          </div>
          <button className="btn btn-primary" type="submit">Create Schedule</button>
        </div>
      </form>

      <div className="card">
        <div className="table-wrap">
          <table>
            <thead><tr><th>Type</th><th>Format</th><th>Frequency</th><th>Time</th><th>Status</th><th>Actions</th></tr></thead>
            <tbody>
              {(data?.schedules || []).map((s) => (
                <tr key={s.id}>
                  <td><strong>{s.report_type}</strong></td>
                  <td>{String(s.format).toUpperCase()}</td>
                  <td>{s.frequency}</td>
                  <td>{s.run_time}</td>
                  <td><span className={`pill ${s.status === 'active' ? 'pill-primary' : 'pill-warn'}`}>{s.status}</span></td>
                  <td>
                    <div className="btn-group">
                      <button className="btn btn-sm" type="button" onClick={async () => { await api.toggleSchedule(s.id); await load(); }}>
                        Toggle
                      </button>
                      <button
                        className="btn btn-primary btn-sm"
                        type="button"
                        onClick={async () => {
                          try {
                            const r = await api.runScheduleNow(s.id);
                            setMsg(`Generated: ${r.message}`);
                            await load();
                          } catch (err) { setError(err.message); }
                        }}
                      >
                        <Play size={13} /> Run
                      </button>
                      <button className="btn btn-danger btn-sm" type="button" onClick={async () => { await api.deleteSchedule(s.id); await load(); }}>
                        <Trash2 size={13} />
                      </button>
                    </div>
                  </td>
                </tr>
              ))}
              {!data?.schedules?.length && (
                <tr><td colSpan={6} className="muted" style={{ textAlign: 'center', padding: '1.25rem' }}>No schedules yet.</td></tr>
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}

export function ReportsPage() {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  async function load() {
    setLoading(true);
    try { setData(await api.exportsList()); } catch (err) { setError(err.message); } finally { setLoading(false); }
  }
  useEffect(() => { load(); }, []);

  if (loading) return <LoadingState />;
  if (error) return <ErrorBanner message={error} />;
  if (data?.needs_dataset) return <><PageHeader title="Reports & Downloads" /><EmptyDatasetState onLoaded={load} /></>;

  return (
    <div>
      <PageHeader
        title="Reports & Downloads"
        subtitle="Download executive PDF, Excel (.xlsx), and UTF-8 CSV reports for your active dataset."
        actions={
          <div className="btn-group">
            <a className="btn btn-primary btn-sm" href={api.biReportUrl('pdf', 'summary')}>
              <Download size={14} /> Executive PDF
            </a>
            <a className="btn btn-sm" href={api.biReportUrl('excel', 'summary')}>
              <Download size={14} /> Executive Excel
            </a>
          </div>
        }
      />

      {(data?.export_groups || []).map((group) => (
        <div className="card" key={group.title}>
          <div className="card-header"><h2>{group.title}</h2></div>
          <div className="grid-2" style={{ marginBottom: 0 }}>
            {group.items.map((item) => (
              <div key={item.key} style={{ border: '1px solid var(--border)', borderRadius: 'var(--radius-sm)', padding: '0.85rem 1rem', background: 'rgba(12,21,38,0.28)' }}>
                <h3 style={{ marginBottom: '0.2rem' }}>{item.title}</h3>
                <p className="small muted">{item.description}</p>
                <div className="btn-group">
                  <a className="btn btn-sm" href={api.exportDownloadUrl(item.key, 'csv')}>CSV</a>
                  <a className="btn btn-sm" href={api.exportDownloadUrl(item.key, 'excel')}>Excel</a>
                  <a className="btn btn-primary btn-sm" href={api.exportDownloadUrl(item.key, 'pdf')}>PDF</a>
                </div>
              </div>
            ))}
          </div>
        </div>
      ))}
    </div>
  );
}

export function SettingsPage() {
  const { customer, preferences, refresh } = useAuth();
  const [profile, setProfile] = useState({
    full_name: customer?.full_name || '',
    business_name: customer?.business_name || '',
    business_size: customer?.business_size || 'small',
    phone: customer?.phone || '',
  });
  const [prefs, setPrefs] = useState({
    currency: preferences.currency || 'ETB',
    calendar: preferences.calendar || 'GC',
    language: preferences.language || 'en',
    business_location: preferences.location || 'Addis Ababa, Ethiopia',
  });
  const [msg, setMsg] = useState('');
  const [error, setError] = useState('');

  async function saveProfile(e) {
    e.preventDefault();
    setError('');
    setMsg('');
    try {
      await api.updateProfile(profile);
      await refresh();
      setMsg('Business profile updated.');
    } catch (err) { setError(err.message); }
  }

  async function savePrefs(e) {
    e.preventDefault();
    setError('');
    setMsg('');
    try {
      await api.updatePreferences(prefs);
      await refresh();
      setMsg('Currency, calendar, and language preferences saved.');
    } catch (err) { setError(err.message); }
  }

  return (
    <div>
      <PageHeader title="Settings" subtitle="Manage your business profile, Ethiopian calendar (E.C./G.C.), currency, and language." />
      <ErrorBanner message={error} onClose={() => setError('')} />
      <SuccessBanner message={msg} onClose={() => setMsg('')} />

      <div className="grid-2">
        <form className="card" onSubmit={saveProfile}>
          <div className="card-header"><h2>Business Profile</h2></div>
          <div style={{ display: 'grid', gap: '0.8rem' }}>
            <div className="field">
              <label>Full Name</label>
              <input value={profile.full_name} onChange={(e) => setProfile({ ...profile, full_name: e.target.value })} required />
            </div>
            <div className="field">
              <label>Business Name</label>
              <input value={profile.business_name} onChange={(e) => setProfile({ ...profile, business_name: e.target.value })} required />
            </div>
            <div className="field">
              <label>Business Size</label>
              <select value={profile.business_size} onChange={(e) => setProfile({ ...profile, business_size: e.target.value })}>
                <option value="micro">Micro</option>
                <option value="small">Small</option>
                <option value="medium">Medium</option>
                <option value="large">Large</option>
              </select>
            </div>
            <div className="field">
              <label>Phone</label>
              <input value={profile.phone} onChange={(e) => setProfile({ ...profile, phone: e.target.value })} />
            </div>
            <button className="btn btn-primary" type="submit">Save Profile</button>
          </div>
        </form>

        <form className="card" onSubmit={savePrefs}>
          <div className="card-header"><h2>Regional Preferences</h2></div>
          <div style={{ display: 'grid', gap: '0.8rem' }}>
            <div className="field">
              <label>Default Currency</label>
              <select value={prefs.currency} onChange={(e) => setPrefs({ ...prefs, currency: e.target.value })}>
                {(preferences.supported_currencies?.length
                  ? preferences.supported_currencies
                  : [{ code: 'ETB', name: 'Ethiopian Birr (ETB)' }]
                ).map((c) => <option key={c.code} value={c.code}>{c.name}</option>)}
              </select>
            </div>
            <div className="field">
              <label>Calendar Display</label>
              <select value={prefs.calendar} onChange={(e) => setPrefs({ ...prefs, calendar: e.target.value })}>
                <option value="GC">Gregorian Calendar (G.C.)</option>
                <option value="EC">Ethiopian Calendar (E.C.)</option>
              </select>
            </div>
            <div className="field">
              <label>Language</label>
              <select value={prefs.language} onChange={(e) => setPrefs({ ...prefs, language: e.target.value })}>
                <option value="en">English</option>
                <option value="am">አማርኛ (Amharic)</option>
                <option value="om">Afaan Oromoo</option>
                <option value="ar">العربية (Arabic RTL)</option>
              </select>
            </div>
            <div className="field">
              <label>Business Location</label>
              <input value={prefs.business_location} onChange={(e) => setPrefs({ ...prefs, business_location: e.target.value })} />
            </div>
            <button className="btn btn-primary" type="submit">Save Preferences</button>
          </div>
        </form>
      </div>
    </div>
  );
}
