import { Navigate, Route, Routes } from 'react-router-dom';
import { useAuth } from './context/AuthContext';
import Layout from './components/Layout';
import { LoadingState } from './components/States';
import AuthPage from './pages/AuthPage';
import DashboardPage from './pages/DashboardPage';
import UploadPage from './pages/UploadPage';
import AnalyticsPage from './pages/AnalyticsPage';
import CustomersPage from './pages/CustomersPage';
import InventoryPage from './pages/InventoryPage';
import { BasketPage, ForecastingPage, InsightsPage, ProfitabilityPage, SimulatorPage } from './pages/BiPages';
import { AnomaliesPage, ComparePage, DataQualityPage, MarketReferencePage, WorkspacePage } from './pages/DataPages';
import { NotificationsPage, ReportsPage, SchedulerPage, SettingsPage } from './pages/OpsPages';

export default function App() {
  const { loading, authenticated } = useAuth();

  if (loading) {
    return (
      <div className="auth-screen">
        <LoadingState text="Connecting to MarketMind backend…" />
      </div>
    );
  }

  if (!authenticated) {
    return (
      <Routes>
        <Route path="*" element={<AuthPage />} />
      </Routes>
    );
  }

  return (
    <Routes>
      <Route element={<Layout />}>
        <Route path="/" element={<Navigate to="/dashboard" replace />} />
        <Route path="/dashboard" element={<DashboardPage />} />
        <Route path="/upload" element={<UploadPage />} />
        <Route path="/analytics" element={<AnalyticsPage />} />
        <Route path="/customers" element={<CustomersPage />} />
        <Route path="/inventory" element={<InventoryPage />} />
        <Route path="/forecasting" element={<ForecastingPage />} />
        <Route path="/profitability" element={<ProfitabilityPage />} />
        <Route path="/basket" element={<BasketPage />} />
        <Route path="/insights" element={<InsightsPage />} />
        <Route path="/simulator" element={<SimulatorPage />} />
        <Route path="/data-quality" element={<DataQualityPage />} />
        <Route path="/anomalies" element={<AnomaliesPage />} />
        <Route path="/compare" element={<ComparePage />} />
        <Route path="/market-reference" element={<MarketReferencePage />} />
        <Route path="/workspace" element={<WorkspacePage />} />
        <Route path="/notifications" element={<NotificationsPage />} />
        <Route path="/scheduler" element={<SchedulerPage />} />
        <Route path="/reports" element={<ReportsPage />} />
        <Route path="/exports" element={<ReportsPage />} />
        <Route path="/settings" element={<SettingsPage />} />
        <Route path="*" element={<Navigate to="/dashboard" replace />} />
      </Route>
    </Routes>
  );
}
