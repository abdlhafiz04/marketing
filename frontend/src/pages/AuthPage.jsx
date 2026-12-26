import { useState } from 'react';
import { KeyRound, ShieldAlert } from 'lucide-react';
import { api } from '../api/client';
import { useAuth } from '../context/AuthContext';
import { ErrorBanner, SuccessBanner } from '../components/States';

export default function AuthPage() {
  const { login, register, backendOnline, backendError } = useAuth();
  const [mode, setMode] = useState('login');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');
  const [recoveryCode, setRecoveryCode] = useState('');

  const [loginForm, setLoginForm] = useState({ email: '', password: '' });
  const [regForm, setRegForm] = useState({
    full_name: '',
    business_name: '',
    business_size: 'small',
    email: '',
    phone: '',
    password: '',
    confirm_password: '',
  });
  const [forgotForm, setForgotForm] = useState({
    email: '',
    recovery_code: '',
    new_password: '',
    confirm_password: '',
  });

  async function handleLogin(e) {
    e.preventDefault();
    setBusy(true);
    setError('');
    try {
      await login(loginForm.email, loginForm.password);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  async function handleRegister(e) {
    e.preventDefault();
    setBusy(true);
    setError('');
    try {
      const data = await register(regForm);
      if (data?.recovery_code) {
        setRecoveryCode(data.recovery_code);
      }
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  async function handleForgot(e) {
    e.preventDefault();
    setBusy(true);
    setError('');
    setMessage('');
    try {
      const data = await api.forgotPassword(forgotForm);
      setMessage(data.message || 'Password reset successfully.');
      setRecoveryCode(data.recovery_code || '');
      setMode('login');
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="auth-screen">
      <div className="auth-card">
        <div className="brand" style={{ borderBottom: 'none', padding: 0, marginBottom: '0.5rem' }}>
          <div className="brand-mark">MM</div>
          <div className="brand-text">
            <strong>MarketMind DuoFace 21</strong>
            <span>Ethiopian Supermarket Business Intelligence</span>
          </div>
        </div>

        <div className="pill" style={{ marginTop: '0.4rem' }}>
          <span className={`status-dot ${backendOnline ? '' : 'off'}`} />
          {backendOnline ? 'Connected to MarketMind backend (/api)' : 'Backend offline — run npm run dev in backend/'}
        </div>

        {!backendOnline && backendError && (
          <div className="alert alert-warn mt-1">
            <span style={{ display: 'flex', gap: '0.45rem', alignItems: 'center' }}>
              <ShieldAlert size={16} /> {backendError}
            </span>
          </div>
        )}

        <div className="auth-tabs" role="tablist">
          <button
            type="button"
            className={`auth-tab ${mode === 'login' ? 'active' : ''}`}
            onClick={() => { setMode('login'); setError(''); }}
          >
            Sign In
          </button>
          <button
            type="button"
            className={`auth-tab ${mode === 'register' ? 'active' : ''}`}
            onClick={() => { setMode('register'); setError(''); }}
          >
            Create Account
          </button>
          <button
            type="button"
            className={`auth-tab ${mode === 'forgot' ? 'active' : ''}`}
            onClick={() => { setMode('forgot'); setError(''); }}
          >
            Recover
          </button>
        </div>

        <ErrorBanner message={error} onClose={() => setError('')} />
        <SuccessBanner message={message} onClose={() => setMessage('')} />

        {recoveryCode && (
          <div className="alert alert-info" style={{ flexDirection: 'column', gap: '0.4rem' }}>
            <strong style={{ display: 'flex', alignItems: 'center', gap: '0.4rem' }}>
              <KeyRound size={15} /> Save Your Recovery Code
            </strong>
            <span className="mono" style={{ fontSize: '0.96rem', letterSpacing: '0.06em' }}>
              {recoveryCode}
            </span>
            <span className="small muted">Keep this somewhere safe in case you forget your password.</span>
          </div>
        )}

        {mode === 'login' && (
          <form onSubmit={handleLogin} style={{ display: 'grid', gap: '0.85rem' }}>
            <div className="field">
              <label htmlFor="login-email">Email</label>
              <input
                id="login-email"
                type="email"
                required
                autoComplete="email"
                placeholder="owner@supermarket.et"
                value={loginForm.email}
                onChange={(e) => setLoginForm({ ...loginForm, email: e.target.value })}
              />
            </div>
            <div className="field">
              <label htmlFor="login-password">Password</label>
              <input
                id="login-password"
                type="password"
                required
                autoComplete="current-password"
                value={loginForm.password}
                onChange={(e) => setLoginForm({ ...loginForm, password: e.target.value })}
              />
            </div>
            <button className="btn btn-primary" type="submit" disabled={busy}>
              {busy ? 'Signing in…' : 'Sign In'}
            </button>
          </form>
        )}

        {mode === 'register' && (
          <form onSubmit={handleRegister} style={{ display: 'grid', gap: '0.75rem' }}>
            <div className="field">
              <label>Full Name</label>
              <input
                required
                value={regForm.full_name}
                onChange={(e) => setRegForm({ ...regForm, full_name: e.target.value })}
              />
            </div>
            <div className="field">
              <label>Business Name</label>
              <input
                required
                placeholder="e.g. Addis Fresh Mart"
                value={regForm.business_name}
                onChange={(e) => setRegForm({ ...regForm, business_name: e.target.value })}
              />
            </div>
            <div className="grid-2" style={{ marginBottom: 0, gap: '0.65rem' }}>
              <div className="field">
                <label>Business Size</label>
                <select
                  value={regForm.business_size}
                  onChange={(e) => setRegForm({ ...regForm, business_size: e.target.value })}
                >
                  <option value="micro">Micro</option>
                  <option value="small">Small</option>
                  <option value="medium">Medium</option>
                  <option value="large">Large</option>
                </select>
              </div>
              <div className="field">
                <label>Phone (optional)</label>
                <input
                  value={regForm.phone}
                  onChange={(e) => setRegForm({ ...regForm, phone: e.target.value })}
                />
              </div>
            </div>
            <div className="field">
              <label>Email</label>
              <input
                type="email"
                required
                value={regForm.email}
                onChange={(e) => setRegForm({ ...regForm, email: e.target.value })}
              />
            </div>
            <div className="grid-2" style={{ marginBottom: 0, gap: '0.65rem' }}>
              <div className="field">
                <label>Password (min 8 chars)</label>
                <input
                  type="password"
                  minLength={8}
                  required
                  value={regForm.password}
                  onChange={(e) => setRegForm({ ...regForm, password: e.target.value })}
                />
              </div>
              <div className="field">
                <label>Confirm Password</label>
                <input
                  type="password"
                  minLength={8}
                  required
                  value={regForm.confirm_password}
                  onChange={(e) => setRegForm({ ...regForm, confirm_password: e.target.value })}
                />
              </div>
            </div>
            <button className="btn btn-primary" type="submit" disabled={busy}>
              {busy ? 'Creating account…' : 'Create Business Account'}
            </button>
          </form>
        )}

        {mode === 'forgot' && (
          <form onSubmit={handleForgot} style={{ display: 'grid', gap: '0.8rem' }}>
            <div className="field">
              <label>Email</label>
              <input
                type="email"
                required
                value={forgotForm.email}
                onChange={(e) => setForgotForm({ ...forgotForm, email: e.target.value })}
              />
            </div>
            <div className="field">
              <label>Recovery Code</label>
              <input
                className="mono"
                placeholder="XXXX-XXXX-XXXX-XXXX-XXXX"
                required
                value={forgotForm.recovery_code}
                onChange={(e) => setForgotForm({ ...forgotForm, recovery_code: e.target.value })}
              />
            </div>
            <div className="field">
              <label>New Password</label>
              <input
                type="password"
                minLength={8}
                required
                value={forgotForm.new_password}
                onChange={(e) => setForgotForm({ ...forgotForm, new_password: e.target.value })}
              />
            </div>
            <div className="field">
              <label>Confirm New Password</label>
              <input
                type="password"
                minLength={8}
                required
                value={forgotForm.confirm_password}
                onChange={(e) => setForgotForm({ ...forgotForm, confirm_password: e.target.value })}
              />
            </div>
            <button className="btn btn-primary" type="submit" disabled={busy}>
              {busy ? 'Resetting…' : 'Reset Password'}
            </button>
          </form>
        )}
      </div>
    </div>
  );
}
