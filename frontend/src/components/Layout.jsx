import { useState } from 'react';
import { NavLink, Outlet, useLocation } from 'react-router-dom';
import {
  Activity,
  BarChart3,
  Bell,
  Boxes,
  CalendarClock,
  ChevronDown,
  ChevronRight,
  Download,
  FileBarChart2,
  FolderKanban,
  GitCompareArrows,
  LayoutDashboard,
  Lightbulb,
  LogOut,
  Menu,
  Scale,
  Settings,
  ShieldCheck,
  ShoppingBasket,
  SlidersHorizontal,
  TrendingUp,
  Upload,
  Users,
  Wallet,
  X,
} from 'lucide-react';
import { useAuth } from '../context/AuthContext';

const PRIMARY_NAV = [
  { to: '/dashboard', label: 'Dashboard', icon: LayoutDashboard },
  { to: '/upload', label: 'Upload Data', icon: Upload },
  { to: '/analytics', label: 'Analytics', icon: BarChart3 },
  { to: '/customers', label: 'Customers', icon: Users },
  { to: '/inventory', label: 'Inventory & Products', icon: Boxes },
  { to: '/reports', label: 'Reports', icon: FileBarChart2 },
];

const MORE_GROUPS = [
  {
    id: 'bi',
    label: 'Business Intelligence',
    items: [
      { to: '/forecasting', label: 'Sales Forecasting', icon: TrendingUp },
      { to: '/profitability', label: 'Profitability', icon: Wallet },
      { to: '/basket', label: 'Basket Analysis', icon: ShoppingBasket },
      { to: '/insights', label: 'Business Insights', icon: Lightbulb },
      { to: '/simulator', label: 'What-If Simulator', icon: SlidersHorizontal },
    ],
  },
  {
    id: 'data',
    label: 'Data Management',
    items: [
      { to: '/data-quality', label: 'Data Quality', icon: ShieldCheck },
      { to: '/anomalies', label: 'Anomaly Detection', icon: Activity },
      { to: '/compare', label: 'Dataset Comparison', icon: GitCompareArrows },
      { to: '/market-reference', label: 'Market Reference', icon: Scale },
      { to: '/workspace', label: 'Workspace', icon: FolderKanban },
    ],
  },
  {
    id: 'ops',
    label: 'Operations',
    items: [
      { to: '/notifications', label: 'Notifications', icon: Bell },
      { to: '/scheduler', label: 'Report Scheduler', icon: CalendarClock },
      { to: '/exports', label: 'Reports & Downloads', icon: Download },
    ],
  },
];

export default function Layout() {
  const { customer, activeDataset, unreadNotifications, preferences, backendOnline, logout } = useAuth();
  const location = useLocation();
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [moreOpen, setMoreOpen] = useState(() => localStorage.getItem('mm_more_tools_open') !== 'false');
  const [openGroups, setOpenGroups] = useState({ bi: true, data: true, ops: true });

  function toggleMore() {
    const next = !moreOpen;
    setMoreOpen(next);
    localStorage.setItem('mm_more_tools_open', String(next));
  }

  function toggleGroup(id) {
    setOpenGroups((prev) => ({ ...prev, [id]: !prev[id] }));
  }

  const closeDrawer = () => setDrawerOpen(false);

  return (
    <div className="app-shell">
      <div className={`sidebar-backdrop ${drawerOpen ? 'open' : ''}`} onClick={closeDrawer} />

      <aside className={`sidebar ${drawerOpen ? 'open' : ''}`}>
        <div className="brand">
          <div className="brand-mark">MM</div>
          <div className="brand-text">
            <strong>MarketMind</strong>
            <span>DuoFace 21 · {preferences.currency}</span>
          </div>
          <button
            className="menu-toggle"
            type="button"
            aria-label="Close menu"
            onClick={closeDrawer}
            style={{ marginInlineStart: 'auto' }}
          >
            <X size={18} />
          </button>
        </div>

        <nav className="nav-list" aria-label="Main navigation">
          {PRIMARY_NAV.map((item) => {
            const Icon = item.icon;
            return (
              <NavLink
                key={item.to}
                to={item.to}
                onClick={closeDrawer}
                className={({ isActive }) => `nav-item ${isActive ? 'active' : ''}`}
              >
                <Icon size={17} />
                <span>{item.label}</span>
              </NavLink>
            );
          })}

          <button className="nav-accordion-btn" type="button" onClick={toggleMore}>
            <span>More Tools</span>
            {moreOpen ? <ChevronDown size={15} /> : <ChevronRight size={15} />}
          </button>

          {moreOpen && (
            <div className="nav-subgroup">
              {MORE_GROUPS.map((group) => (
                <div key={group.id}>
                  <button className="nav-subgroup-label" type="button" onClick={() => toggleGroup(group.id)}>
                    <span>{group.label}</span>
                    {openGroups[group.id] ? <ChevronDown size={13} /> : <ChevronRight size={13} />}
                  </button>
                  {openGroups[group.id] && (
                    <div className="nav-subgroup-items">
                      {group.items.map((item) => {
                        const Icon = item.icon;
                        return (
                          <NavLink
                            key={item.to}
                            to={item.to}
                            onClick={closeDrawer}
                            className={({ isActive }) => `nav-item ${isActive ? 'active' : ''}`}
                          >
                            <Icon size={15} />
                            <span>{item.label}</span>
                            {item.to === '/notifications' && unreadNotifications > 0 && (
                              <span className="nav-badge">{unreadNotifications}</span>
                            )}
                          </NavLink>
                        );
                      })}
                    </div>
                  )}
                </div>
              ))}
            </div>
          )}
        </nav>

        <div className="sidebar-footer">
          <NavLink
            to="/settings"
            onClick={closeDrawer}
            className={({ isActive }) => `nav-item ${isActive ? 'active' : ''}`}
          >
            <Settings size={17} />
            <span>Settings</span>
          </NavLink>
          <button className="nav-item" type="button" onClick={logout}>
            <LogOut size={17} />
            <span>Sign Out</span>
          </button>
        </div>
      </aside>

      <div className="main-area">
        <header className="topbar">
          <div className="topbar-left">
            <button
              className="menu-toggle"
              type="button"
              aria-label="Open menu"
              onClick={() => setDrawerOpen(true)}
            >
              <Menu size={19} />
            </button>
            <NavLink to="/workspace" className={`pill ${activeDataset ? 'pill-primary' : 'pill-warn'}`}>
              <span className={`status-dot ${activeDataset ? '' : 'off'}`} />
              {activeDataset ? activeDataset.original_filename : 'No active dataset'}
            </NavLink>
          </div>

          <div className="topbar-right">
            <span className="pill" title="Backend API status">
              <span className={`status-dot ${backendOnline ? '' : 'off'}`} />
              {backendOnline ? 'API Connected' : 'API Offline'}
            </span>
            <span className="pill pill-accent">{preferences.currency} · {preferences.calendar}</span>
            <NavLink to="/notifications" className="pill" title="Notifications">
              <Bell size={14} />
              {unreadNotifications}
            </NavLink>
            <span className="small muted" style={{ display: 'inline-block' }}>
              {customer?.business_name || customer?.full_name}
            </span>
          </div>
        </header>

        <main className="page-content" key={location.pathname}>
          <Outlet />
        </main>
      </div>
    </div>
  );
}
