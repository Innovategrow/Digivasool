import { useState } from 'react';
import { Building2, UserPlus, Plus } from 'lucide-react';
import BottomSheet from './BottomSheet';
import { useAuth } from '../context/AuthContext';
import { apiFetch, readError } from '../utils/api';

// Start your own organisation, or ask to join another one, without signing out (works for staff and borrowers).
export default function OtherOrgSheet({ open, onClose }) {
  const { user, login } = useAuth();
  const [mode, setMode] = useState('join');            // 'join' | 'create'
  const [code, setCode] = useState('');
  const [orgName, setOrgName] = useState('');
  const [name, setName] = useState(user?.name || '');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [sent, setSent] = useState('');

  const close = () => { if (!busy) { setError(''); setSent(''); onClose(); } };
  const submit = async (e) => {
    e.preventDefault();
    setBusy(true); setError('');
    try {
      if (mode === 'create') {
        const res = await apiFetch('/api/organizations/create-another', {
          method: 'POST', body: JSON.stringify({ organization_name: orgName.trim(), admin_name: name.trim() }),
        });
        if (!res.ok) throw new Error(await readError(res));
        login(await res.json());                       // signed in to the new organisation as its owner
        window.location.replace('/');
        return;
      }
      const res = await apiFetch('/api/organizations/join-another', {
        method: 'POST', body: JSON.stringify({ organization_code: code.trim().toUpperCase(), name: name.trim() }),
      });
      if (!res.ok) throw new Error(await readError(res));
      setSent((await res.json()).message);
    } catch (err) { setError(err.message || 'Something went wrong. Please try again.'); }
    setBusy(false);
  };

  const tab = (key, Icon, label) => (
    <button type="button" className={`btn btn-sm ${mode === key ? 'btn-primary' : 'btn-secondary'}`} style={{ flex: 1 }}
      onClick={() => { setMode(key); setError(''); setSent(''); }}><Icon size={15} /> {label}</button>
  );

  return (
    <BottomSheet open={open} title="Another organisation" onClose={close}>
      <div style={{ display: 'flex', gap: 8, marginBottom: 14 }}>
        {tab('join', UserPlus, 'Join one')}
        {tab('create', Plus, 'Start my own')}
      </div>
      {sent ? (
        <div className="login-sub" role="status" style={{ textAlign: 'left' }}>{sent}</div>
      ) : (
        <form onSubmit={submit}>
          {mode === 'join' ? (
            <div className="form-group">
              <label className="form-label" htmlFor="oo-code">Organisation code</label>
              <input id="oo-code" className="form-input" style={{ textTransform: 'uppercase' }} required minLength={3} maxLength={20}
                placeholder="e.g. ORG_005" value={code} onChange={e => setCode(e.target.value)} />
              <p className="acct-note" style={{ margin: '6px 0 0' }}>Ask its owner or an admin for the code. They must approve your request.</p>
            </div>
          ) : (
            <div className="form-group">
              <label className="form-label" htmlFor="oo-org">Organisation name</label>
              <div style={{ position: 'relative' }}>
                <Building2 size={18} className="login-field-icon" />
                <input id="oo-org" className="form-input" style={{ paddingLeft: 42 }} required minLength={2} maxLength={80}
                  placeholder="e.g. Sri Lakshmi Finance" value={orgName} onChange={e => setOrgName(e.target.value)} />
              </div>
              <p className="acct-note" style={{ margin: '6px 0 0' }}>You become its owner, with its own borrowers, loans and staff and a free trial.</p>
            </div>
          )}
          <div className="form-group">
            <label className="form-label" htmlFor="oo-name">Your name</label>
            <input id="oo-name" className="form-input" required minLength={2} maxLength={100} value={name} onChange={e => setName(e.target.value)} />
          </div>
          {error && <div className="form-alert" role="alert">{error}</div>}
          <button type="submit" className="btn btn-primary" style={{ width: '100%' }}
            disabled={busy || name.trim().length < 2 || (mode === 'join' ? code.trim().length < 3 : orgName.trim().length < 2)}>
            {busy ? 'Please wait…' : mode === 'join' ? 'Send request' : 'Create organisation'}
          </button>
        </form>
      )}
    </BottomSheet>
  );
}
