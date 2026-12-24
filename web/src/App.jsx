import { Routes, Route, Navigate, useLocation, useNavigate, NavLink } from 'react-router-dom';
import { useState, useEffect, lazy, Suspense } from 'react';
import { AuthProvider, useAuth } from './context/AuthContext';
import { AppDataProvider, useAppData } from './context/AppDataContext';
import { LanguageProvider, useLanguage } from './context/LanguageContext';
import { PreviewProvider, usePreview } from './context/PreviewContext';
import { SubscriptionProvider } from './context/SubscriptionContext';
import SubscriptionBanner from './components/SubscriptionBanner';
import ErrorBoundary from './components/ErrorBoundary';
import { ToastProvider } from './components/Toast';
import MoreSheet from './components/MoreSheet';
import BottomSheet from './components/BottomSheet';
import { apiFetch, getBooks, saveBooks, getBusiness, setBusiness } from './utils/api';
import { Bell, Menu, LayoutDashboard, Users, CreditCard, BookOpen, UserCheck, Check, X, Wallet, ChevronDown, Plus, ArrowLeft } from 'lucide-react';

import Dashboard from './pages/admin/Dashboard';
import Ledger from './pages/admin/Ledger';
import Staff from './pages/admin/Staff';
import Expenses from './pages/admin/Expenses';
import Members from './pages/admin/Members';
import CollectionEntry from './pages/admin/CollectionEntry';
import Profile from './pages/admin/Profile';
import Transactions from './pages/admin/Transactions';
import RecycleBin from './pages/admin/RecycleBin';
import Subscription from './pages/admin/Subscription';
import Platform from './pages/admin/Platform';

import Login from './pages/Login';

// Heavier screens (charts, PDF/receipt export) load on demand to keep the first load small on phones
const Reports = lazy(() => import('./pages/admin/Reports'));
const CollectPayment = lazy(() => import('./pages/collector/CollectPayment'));
const CollectorHistory = lazy(() => import('./pages/collector/CollectorHistory'));
const MyLoan = lazy(() => import('./pages/user/MyLoan'));

function ScreenLoader() {
  return <div className="customer-skeleton-list"><div className="skeleton customer-skeleton-row" /><div className="skeleton customer-skeleton-row" /></div>;
}

const ADMIN_TABS = [
  { to: '/',           icon: LayoutDashboard, labelKey: 'home' },
  { to: '/borrowers',  icon: Users,           labelKey: 'borrowers' },
  { to: '/collection', icon: CreditCard,      labelKey: 'collect' },
  { to: '/ledger',     icon: BookOpen,        labelKey: 'ledger' },
];

const COLLECTOR_TABS = [
  { to: '/collector',           icon: CreditCard, labelKey: 'collect' },
  { to: '/collector/borrowers', icon: Users,      labelKey: 'borrowers' },
  { to: '/collector/history',   icon: BookOpen,   labelKey: 'history' },
];

const ROLE_BADGE = { OWNER: 'Owner', ADMIN: 'Admin', COLLECTOR: 'Collector', BORROWER: 'Borrower' };

const HOME_FOR_ROLE = { admin: '/', collector: '/collector', borrower: '/my-loan' };

const PAGE_TITLES = {
  '/': 'dashboard', '/borrowers': 'borrowers', '/ledger': 'ledger', '/expenses': 'expenses',
  '/reports': 'reports', '/staff': 'staff', '/recycle-bin': 'recycleBin', '/collection': 'collection',
  '/profile': 'profile', '/transactions': 'ledgerBook', '/subscription': 'subscription', '/platform': 'platform',
  '/collector': 'collectPayment', '/collector/borrowers': 'borrowers', '/collector/history': 'history',
  '/collector/account': 'profile',
};

// Routes are decided by the REAL role. An admin only gets into the collector / borrower screens while an
// in-memory preview of that kind is active (started from the More menu), never by typing the URL.
function ProtectedRoute({ children, roles, previewMode }) {
  const { user, loading } = useAuth();
  const { preview, getReturnPath } = usePreview();
  if (loading) return null;
  if (!user) return <Navigate to="/login" replace />;
  const previewing = user.role === 'admin' && previewMode && preview?.mode === previewMode;
  if (roles && !roles.includes(user.role) && !previewing) {
    // an admin leaving a preview goes back to where they were; anyone else goes to their own home
    return <Navigate to={user.role === 'admin' ? getReturnPath() : (HOME_FOR_ROLE[user.role] || '/login')} replace />;
  }
  return children;
}

function NotificationsSheet({ open, onClose, accessRequests, onRespond }) {
  const { state } = useAppData();
  const { user } = useAuth();
  const { t } = useLanguage();
  const isOwner = user?.member_role === 'OWNER';
  return (
    <BottomSheet open={open} onClose={onClose} title={t('notifications')}>
      {accessRequests.map(req => (
        <div key={req.id} className="notif-card notif-request">
          <div className="notif-title"><UserCheck size={15} /> Request to join</div>
          <div className="notif-text"><strong>{req.name}</strong> ({req.phone}) wants to join your organisation.</div>
          <div className="notif-actions">
            <button type="button" className="btn btn-success" onClick={() => onRespond(req.id, true, 'collector')}><Check size={15} /> Approve as collector</button>
            {isOwner && <button type="button" className="btn btn-primary" onClick={() => onRespond(req.id, true, 'admin')}><Check size={15} /> Approve as admin</button>}
            <button type="button" className="btn btn-secondary" onClick={() => onRespond(req.id, false)}><X size={15} /> Deny</button>
          </div>
        </div>
      ))}
      {state.notifications.slice(0, 8).map(n => (
        <div key={n.id} className="notif-card">
          <div className="notif-text" style={{ fontWeight: 600, color: 'var(--text)' }}>{n.message}</div>
          <div className="notif-time">{n.time}</div>
        </div>
      ))}
      {accessRequests.length === 0 && state.notifications.length === 0 && (
        <div className="mh-empty">No notifications</div>
      )}
    </BottomSheet>
  );
}

// One mobile app shell for every role and every screen size.
function MobileShell({ collectorMode = false }) {
  const [moreOpen, setMoreOpen] = useState(false);
  const [notifOpen, setNotifOpen] = useState(false);
  const [accessRequests, setAccessRequests] = useState([]);
  const { user } = useAuth();
  const { preview, exitPreview } = usePreview();
  const navigate = useNavigate();
  const { state, derived, actions } = useAppData();
  const { t } = useLanguage();
  const location = useLocation();
  const business = getBusiness();
  const [books, setBooks] = useState(getBooks);
  const [bookSheet, setBookSheet] = useState(false);
  const [newBook, setNewBook] = useState('');
  const [bookError, setBookError] = useState('');
  const bookName = books.find(b => b.id === business)?.name || 'Finance';

  useEffect(() => {
    apiFetch('/api/books').then(r => r.ok ? r.json() : null).then(list => {
      if (Array.isArray(list)) { saveBooks(list); setBooks(list); }
    }).catch(() => {});
  }, []);

  const createBook = async () => {
    setBookError('');
    try {
      const res = await apiFetch('/api/books', { method: 'POST', body: JSON.stringify({ name: newBook }) });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || 'Could not create book');
      saveBooks([...books, data]);
      setBusiness(data.id);
    } catch (err) { setBookError(err.message); }
  };

  useEffect(() => {
    if (collectorMode || user?.role !== 'admin') return;
    let cancelled = false;
    const load = () => {
      apiFetch('/api/organizations/join-requests')
        .then(r => (r.ok ? r.json() : []))
        .then(data => { if (!cancelled) setAccessRequests(Array.isArray(data) ? data : []); })
        .catch(() => {});
    };
    load();
    const interval = setInterval(load, 20000);
    return () => { cancelled = true; clearInterval(interval); };
  }, [collectorMode, user?.role]);

  async function respondToAccessRequest(id, approve, role = 'collector') {
    try {
      const res = await apiFetch(`/api/organizations/join-requests/${encodeURIComponent(id)}/${approve ? 'approve' : 'deny'}`,
        { method: 'POST', body: approve ? JSON.stringify({ role }) : undefined });
      if (res.ok) { setAccessRequests(current => current.filter(r => r.id !== id)); return; }
      const data = await res.json().catch(() => ({}));
      window.alert(data.detail || 'Could not update this request.');     // e.g. a collector with that name already exists
    } catch {
      // leave it in the list; the admin can retry
    }
  }

  const path = location.pathname.replace(/\/+$/, '') || '/';
  const titleKey = PAGE_TITLES[path]
    || (path.startsWith('/borrowers/') || path.startsWith('/collector/borrowers/') ? 'borrowers' : null);
  const pageTitle = titleKey ? t(titleKey) : t('appName');
  // While an admin previews the collector flow, the badge says so instead of showing their real role
  const roleBadge = collectorMode ? 'Collector' : (ROLE_BADGE[user?.member_role] || ROLE_BADGE[(user?.role || '').toUpperCase()] || '');
  const tabs = collectorMode ? COLLECTOR_TABS : ADMIN_TABS;
  const badgeCount = derived.unreadNotifications + accessRequests.length;

  return (
    <div className="app-shell">
      <header className="app-bar">
        <div className="app-bar-brand"><Wallet size={16} /></div>
        <div className="app-bar-titles">
          <div className="app-bar-title">{pageTitle}</div>
          <div className="app-bar-sub">{user?.organization?.name || t('appName')} · {bookName}
            {roleBadge && <span style={{ marginLeft: 6, padding: '1px 7px', borderRadius: 999, fontSize: 10, fontWeight: 800, background: 'var(--surface-2)', border: '1px solid var(--border)' }}>{roleBadge}</span>}
          </div>
        </div>
        <div className="app-bar-actions">
          {!collectorMode && (
            <span className="today-chip">₹{derived.todayCollected.toLocaleString('en-IN')} {t('today')}</span>
          )}
          {!collectorMode && (
            <button type="button" className="icon-btn" aria-label={t('notifications')}
              onClick={() => { setNotifOpen(true); actions.markNotificationsRead(); }}>
              <Bell size={18} />
              {badgeCount > 0 && <span className="icon-badge">{badgeCount}</span>}
            </button>
          )}
        </div>
      </header>

      <button type="button" className="biz-switch" onClick={() => setBookSheet(true)} aria-label="Switch book">
        <span className="biz-avatar">{bookName.slice(0, 2).toUpperCase()}</span>
        <span className="biz-name">{bookName}</span>
        <ChevronDown size={18} />
      </button>
      <BottomSheet open={bookSheet} title="Select book" onClose={() => setBookSheet(false)}>
        {books.map(b => (
          <button key={b.id} type="button" className={`biz-row${b.id === business ? ' active' : ''}`} onClick={() => setBusiness(b.id)}>
            <span className="biz-avatar">{b.name.slice(0, 2).toUpperCase()}</span>
            <span className="biz-name">{b.name}</span>
            {b.id === business && <Check size={18} />}
          </button>
        ))}
        {user?.role === 'admin' && (
          <div className="biz-new">
            <input className="form-input" placeholder="New book name (e.g. Pongal Fund)" value={newBook}
              maxLength={40} onChange={e => setNewBook(e.target.value)} />
            {bookError && <div className="biz-error">{bookError}</div>}
            <button type="button" className="btn btn-primary" disabled={!newBook.trim()} onClick={createBook}>
              <Plus size={16} /> Create new book
            </button>
          </div>
        )}
      </BottomSheet>

      {collectorMode && user?.role === 'admin' && (
        <button type="button" className="biz-switch" style={{ justifyContent: 'center', gap: 8 }}
          onClick={() => { const to = preview?.returnPath || '/'; exitPreview(); navigate(to); }}>
          <ArrowLeft size={16} /> Viewing as collector · back to admin
        </button>
      )}

      <SubscriptionBanner />
      {!collectorMode && state.error && (
        // Without this the admin screens would quietly show ₹0 / "nothing due" when loading failed
        <div className="form-alert" role="alert" style={{ margin: '8px 16px 0', display: 'flex', alignItems: 'center', gap: 10 }}>
          <span style={{ flex: 1 }}>Could not load the latest data. {state.error}</span>
          <button type="button" className="btn btn-secondary btn-sm" disabled={state.loading} onClick={() => actions.refresh()}>
            {state.loading ? 'Loading…' : 'Retry'}
          </button>
        </div>
      )}
      <main className="page-area">
        <ErrorBoundary key={location.pathname}>
        <Suspense fallback={<ScreenLoader />}>
        <Routes>
          {!collectorMode ? (
            <>
              <Route path="/"             element={<Dashboard />} />
              <Route path="/borrowers/*"  element={<Members />} />
              <Route path="/new-loan"     element={<Navigate to="/borrowers?add=1" replace />} />
              <Route path="/ledger"       element={<Ledger />} />
              <Route path="/expenses"     element={<Expenses />} />
              <Route path="/reports"      element={<Reports />} />
              <Route path="/staff"        element={<Staff />} />
              <Route path="/collection"   element={<CollectionEntry />} />
              <Route path="/profile"      element={<Profile />} />
              <Route path="/transactions" element={<Transactions />} />
              <Route path="/recycle-bin"  element={<RecycleBin />} />
              <Route path="/subscription" element={<Subscription />} />
              <Route path="/platform"    element={<Platform />} />
              <Route path="/settings"     element={<Navigate to="/profile" replace />} />
              <Route path="*"             element={<Navigate to="/" replace />} />
            </>
          ) : (
            <>
              <Route path="/"            element={<CollectPayment />} />
              <Route path="/borrowers/*" element={<Members readOnly basePath="/collector/borrowers" />} />
              <Route path="/history"     element={<CollectorHistory />} />
              <Route path="/account"     element={<Profile />} />
              <Route path="*"            element={<Navigate to="/collector" replace />} />
            </>
          )}
        </Routes>
        </Suspense>
        </ErrorBoundary>
      </main>

      <nav className="bottom-nav" aria-label="Main navigation">
        {tabs.map(tab => (
          <NavLink key={tab.to} to={tab.to} end={tab.to === '/' || tab.to === '/collector'}
            className={({ isActive }) => `nav-item${isActive ? ' active' : ''}`}>
            <tab.icon size={21} />
            <span>{t(tab.labelKey)}</span>
          </NavLink>
        ))}
        <button type="button" className={`nav-item${moreOpen ? ' active' : ''}`} onClick={() => setMoreOpen(true)}>
          <Menu size={21} />
          <span>{t('more')}</span>
        </button>
      </nav>

      <MoreSheet open={moreOpen} onClose={() => setMoreOpen(false)} collectorMode={collectorMode} />
      {!collectorMode && (
        <NotificationsSheet open={notifOpen} onClose={() => setNotifOpen(false)}
          accessRequests={accessRequests} onRespond={respondToAccessRequest} />
      )}
    </div>
  );
}

function AppRoutes() {
  const { user, loading } = useAuth();
  if (loading) return null;
  return (
    <Routes>
      <Route path="/login" element={
        user ? <Navigate to={HOME_FOR_ROLE[user.role] || '/'} replace /> : <Login />
      } />
      <Route path="/my-loan" element={
        <ProtectedRoute roles={['borrower']} previewMode="borrower">
          <div className="app-scroll"><ErrorBoundary><Suspense fallback={<ScreenLoader />}><MyLoan /></Suspense></ErrorBoundary></div>
        </ProtectedRoute>
      } />
      <Route path="/collector/*" element={
        <ProtectedRoute roles={['collector']} previewMode="collector">
          <MobileShell collectorMode />
        </ProtectedRoute>
      } />
      <Route path="/*" element={
        <ProtectedRoute roles={['admin']}>
          <MobileShell />
        </ProtectedRoute>
      } />
    </Routes>
  );
}

export default function App() {
  return (
    <LanguageProvider>
      <AuthProvider>
        <PreviewProvider>
        <SubscriptionProvider>
          <AppDataProvider>
            <div className="app-frame">
              <ToastProvider>
                <AppRoutes />
              </ToastProvider>
            </div>
          </AppDataProvider>
        </SubscriptionProvider>
        </PreviewProvider>
      </AuthProvider>
    </LanguageProvider>
  );
}
