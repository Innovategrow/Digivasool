import { API_BASE_URL } from '../config';

function savedUser() {
  try { return JSON.parse(localStorage.getItem('dk_user') || 'null'); } catch { return null; }
}

const DEFAULT_BOOKS = [{ id: 'finance', name: 'Finance' }, { id: 'fund', name: 'Fund' }];

// Books (Finance, Fund, and any the admin creates) are cached locally and refreshed from /api/books.
export function getBooks() {
  try {
    const saved = JSON.parse(localStorage.getItem('dk_books') || 'null');
    if (Array.isArray(saved) && saved.length) return saved;
  } catch { /* ignore */ }
  return DEFAULT_BOOKS;
}

export function saveBooks(books) {
  try { localStorage.setItem('dk_books', JSON.stringify(books)); } catch { /* ignore */ }
}

export function getBusiness() {
  try {
    const saved = localStorage.getItem('dk_business');
    return saved && /^[a-z0-9]{1,30}$/.test(saved) ? saved : 'finance';
  } catch { return 'finance'; }
}

// Switching business reloads the app so every screen refetches that business's data.
export function setBusiness(id) {
  if (id === getBusiness()) return;
  try { localStorage.setItem('dk_business', id); } catch { /* ignore */ }
  window.location.reload();
}

// Forget everything tied to the signed-in organisation (session, chosen book, cached books).
export function clearSession() {
  ['dk_user', 'dk_business', 'dk_books', 'dk_notifications_read_at'].forEach(k => { try { localStorage.removeItem(k); } catch { /* ignore */ } });
  // Cached app data belongs to ONE organisation: never let the next sign-in on this device paint it.
  try {
    Object.keys(localStorage).filter(k => k.startsWith('dk_app_data')).forEach(k => localStorage.removeItem(k));
  } catch { /* ignore */ }
}

// The organisation of the saved session (display/cache namespacing only - the server decides access).
export function getOrgId() {
  return savedUser()?.organization?.id || '';
}

export function getAuthHeaders() {
  const headers = { 'Content-Type': 'application/json', 'X-Business': getBusiness() };
  const token = savedUser()?.token;
  if (token) headers.Authorization = `Bearer ${token}`;
  return headers;
}

// A fresh key per user action; resend the SAME key when retrying that action so the
// server can recognise duplicates (slow network, double taps).
export function newIdempotencyKey() {
  if (typeof crypto !== 'undefined' && crypto.randomUUID) return crypto.randomUUID();
  return `${Date.now()}-${Math.random().toString(36).slice(2)}`;
}

// Read the error message out of an API response without throwing on non-JSON bodies.
export async function readError(res, fallback = 'Something went wrong. Please try again.') {
  try {
    const data = await res.json();
    return typeof data?.detail === 'string' ? data.detail : fallback;
  } catch {
    return fallback;
  }
}

const READ_TIMEOUT_MS = 70000;

export async function apiFetch(path, options = {}) {
  const isFormData = typeof FormData !== 'undefined' && options.body instanceof FormData;
  const headers = { ...getAuthHeaders(), ...(options.headers || {}) };
  if (isFormData) delete headers['Content-Type']; // let the browser set the multipart boundary
  // Reads give up after 70s (longer than the free server's cold start) so a screen never loads forever.
  // Writes are left alone: they carry idempotency keys and the person retries them deliberately.
  const method = (options.method || 'GET').toUpperCase();
  const ctrl = !options.signal && method === 'GET' && typeof AbortController !== 'undefined' ? new AbortController() : null;
  const timer = ctrl ? setTimeout(() => ctrl.abort(), READ_TIMEOUT_MS) : null;
  let res;
  try {
    res = await fetch(`${API_BASE_URL}${path}`, { ...options, headers, ...(ctrl ? { signal: ctrl.signal } : {}) });
  } catch (err) {
    if (ctrl?.signal.aborted) throw new Error('The server is taking too long to respond. Please check your internet and try again.');
    throw new Error('Could not reach the server. Please check your internet and try again.', { cause: err });
  } finally {
    if (timer) clearTimeout(timer);
  }
  if (res.status === 401 && !path.startsWith('/api/auth/')) {
    // Session missing or expired — send the user back to the login screen.
    clearSession();
    if (!window.location.pathname.startsWith('/login')) window.location.assign('/login');
  }
  if (res.status === 402) {
    // The server refused a write because the trial/subscription ended: let the app refresh its banner.
    try { window.dispatchEvent(new Event('dv:subscription-blocked')); } catch { /* ignore */ }
  }
  return res;
}

// ── Saved lists: open screens instantly with the last data, refresh in the background ──
// Keyed by organisation, book and signed-in person (the server filters lists by role), and
// prefixed "dk_app_data" so clearSession() wipes them on sign-out.
function listCacheKey(path) {
  const u = savedUser();
  return `dk_app_data_list_${getOrgId()}_${getBusiness()}_${u?.role || ''}_${u?.phone || u?.name || ''}_${path}`;
}

export function readCachedList(path) {
  try {
    const rows = JSON.parse(localStorage.getItem(listCacheKey(path)) || 'null');
    return Array.isArray(rows) ? rows : null;
  } catch { return null; }
}

export function writeCachedList(path, rows) {
  try { localStorage.setItem(listCacheKey(path), JSON.stringify(rows)); } catch { /* storage full or blocked */ }
}

// GET a list, throwing a readable error on failure, and save it for next time.
export async function fetchList(path, fallbackError = 'Could not load data.') {
  const res = await apiFetch(path);
  if (!res.ok) throw new Error(await readError(res, fallbackError));
  const data = await res.json();
  const rows = Array.isArray(data) ? data : [];
  writeCachedList(path, rows);
  return rows;
}
