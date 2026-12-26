import { createContext, useCallback, useContext, useEffect, useState } from 'react';
import { api } from '../api/client';

const AuthContext = createContext(null);

export function AuthProvider({ children }) {
  const [loading, setLoading] = useState(true);
  const [authenticated, setAuthenticated] = useState(false);
  const [customer, setCustomer] = useState(null);
  const [activeDataset, setActiveDataset] = useState(null);
  const [unreadNotifications, setUnreadNotifications] = useState(0);
  const [preferences, setPreferences] = useState({
    currency: 'ETB',
    calendar: 'GC',
    language: 'en',
    direction: 'ltr',
    location: 'Addis Ababa, Ethiopia',
    supported_currencies: [],
    languages: {},
  });
  const [backendOnline, setBackendOnline] = useState(true);
  const [backendError, setBackendError] = useState('');

  const applySessionPayload = useCallback((data) => {
    setAuthenticated(Boolean(data?.authenticated));
    setCustomer(data?.customer || null);
    setActiveDataset(data?.active_dataset || null);
    setUnreadNotifications(Number(data?.unread_notifications || 0));
    if (data?.preferences) {
      setPreferences(data.preferences);
      document.documentElement.lang = data.preferences.language || 'en';
      document.documentElement.dir = data.preferences.direction || 'ltr';
    }
    setBackendOnline(true);
    setBackendError('');
  }, []);

  const refresh = useCallback(async () => {
    try {
      const data = await api.me();
      applySessionPayload(data);
    } catch (err) {
      setBackendOnline(false);
      setBackendError(err.message);
    } finally {
      setLoading(false);
    }
  }, [applySessionPayload]);

  useEffect(() => {
    refresh();
  }, [refresh]);

  const login = useCallback(async (email, password) => {
    const data = await api.login({ email, password });
    applySessionPayload(data);
    return data;
  }, [applySessionPayload]);

  const register = useCallback(async (payload) => {
    const data = await api.register(payload);
    applySessionPayload(data);
    return data;
  }, [applySessionPayload]);

  const logout = useCallback(async () => {
    await api.logout();
    setAuthenticated(false);
    setCustomer(null);
    setActiveDataset(null);
    setUnreadNotifications(0);
  }, []);

  return (
    <AuthContext.Provider
      value={{
        loading,
        authenticated,
        customer,
        activeDataset,
        unreadNotifications,
        preferences,
        backendOnline,
        backendError,
        refresh,
        login,
        register,
        logout,
        setActiveDataset,
        setUnreadNotifications,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error('useAuth must be used inside AuthProvider');
  return ctx;
}
