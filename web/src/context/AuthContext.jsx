import { createContext, useCallback, useContext, useEffect, useState } from 'react';
import { API_BASE_URL } from '../config';
import { clearSession } from '../utils/api';

const AuthContext = createContext(null);
const REFRESH_WITHIN_MS = 2 * 24 * 3600 * 1000;   // renew a session that ends within 2 days (sessions last 7)

// Expiry (ms) written inside the session token, or 0 when it cannot be read.
function tokenExpiry(token) {
  try {
    const part = String(token || '').split('.')[1] || '';
    const json = atob(part.replace(/-/g, '+').replace(/_/g, '/').padEnd(Math.ceil(part.length / 4) * 4, '='));
    const exp = Number(JSON.parse(json).exp);
    return exp > 0 ? exp * 1000 : 0;
  } catch { return 0; }
}

// The saved session only holds what the server gave us at login (token + display details).
// Which organisation you are in, and what you may do, is always decided by the server from the token.
function loadSession() {
  try {
    const parsed = JSON.parse(localStorage.getItem('dk_user') || 'null');
    const expiry = tokenExpiry(parsed?.token);
    // Sessions from before organisation-scoped login, and expired ones, can't call the API any more
    if (parsed?.token && parsed?.organization?.id && !(expiry && expiry <= Date.now())) return parsed;
    if (parsed) clearSession();
  } catch { /* ignore a corrupted saved session */ }
  return null;
}

export function AuthProvider({ children }) {
  const [user, setUser] = useState(loadSession);

  // `data` is the server's login response: { role, member_role, name, phone, token, organization, business? }
  const login = (data) => {
    const u = {
      role: data.role, member_role: data.member_role || '', name: data.name, phone: data.phone || '',
      token: data.token, organization: data.organization,
    };
    clearSession();                       // never carry the previous organisation's cached state over
    if (data.business) { try { localStorage.setItem('dk_business', data.business); } catch { /* ignore */ } }
    localStorage.setItem('dk_user', JSON.stringify(u));
    setUser(u);
  };

  // Swap the session for a fresh one in the SAME organisation (new expiry, and the role as the server has it now,
  // e.g. after an ownership transfer). Returns the updated user, or null when the session is no longer valid.
  const refreshSession = useCallback(async () => {
    const current = (() => { try { return JSON.parse(localStorage.getItem('dk_user') || 'null'); } catch { return null; } })();
    if (!current?.token) return null;
    try {
      const res = await fetch(`${API_BASE_URL}/api/auth/refresh`, { method: 'POST', headers: { Authorization: `Bearer ${current.token}` } });
      if (!res.ok) return null;
      const data = await res.json();
      const u = { ...current, role: data.role, member_role: data.member_role || '', name: data.name, token: data.token,
        organization: data.organization || current.organization };
      localStorage.setItem('dk_user', JSON.stringify(u));
      setUser(u);
      return u;
    } catch { return null; }      // offline: keep the current session
  }, []);

  // Keep an active person signed in: renew the session when it is close to its 7-day end (on start and on return).
  useEffect(() => {
    if (!user?.token) return undefined;
    const check = () => {
      const expiry = tokenExpiry(user.token);
      if (expiry && expiry - Date.now() < REFRESH_WITHIN_MS && document.visibilityState !== 'hidden') refreshSession();
    };
    check();
    document.addEventListener('visibilitychange', check);
    const timer = setInterval(check, 6 * 3600 * 1000);
    return () => { document.removeEventListener('visibilitychange', check); clearInterval(timer); };
  }, [user?.token, refreshSession]);

  // Another tab signed in elsewhere or switched book: reload, so this tab never writes to a different
  // organisation or book than the one it shows.
  useEffect(() => {
    const onStorage = (e) => {
      if (e.key === 'dk_business' || e.key === null) { window.location.reload(); return; }
      if (e.key !== 'dk_user') return;
      let next = null;
      try { next = JSON.parse(e.newValue || 'null'); } catch { /* ignore */ }
      if (!next) { window.location.replace('/login'); return; }
      if (next.organization?.id !== user?.organization?.id || next.phone !== user?.phone || next.role !== user?.role) window.location.reload();
    };
    window.addEventListener('storage', onStorage);
    return () => window.removeEventListener('storage', onStorage);
  }, [user?.organization?.id, user?.phone, user?.role]);

  const logout = async () => {
    const token = user?.token;
    // Forget the session on this device FIRST, so closing the app right away can't leave it signed in
    clearSession();
    setUser(null);
    if (token) {   // end the session on the server too (best effort; keepalive lets it finish after we navigate)
      try {
        fetch(`${API_BASE_URL}/api/auth/logout`, { method: 'POST', keepalive: true, headers: { Authorization: `Bearer ${token}` } })
          .catch(() => {});
      } catch { /* offline */ }
    }
    window.location.replace('/login');     // full reload, and Back can't return to the signed-in screen
  };

  return (
    <AuthContext.Provider value={{ user, login, logout, refreshSession, loading: false }}>
      {children}
    </AuthContext.Provider>
  );
}

// eslint-disable-next-line react-refresh/only-export-components
export const useAuth = () => useContext(AuthContext);
