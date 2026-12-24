import { useEffect, useRef, useState } from 'react';
import { todayLocal } from '../../utils/dates';
import { newIdempotencyKey } from '../../utils/api';
import { useAppData } from '../../context/AppDataContext';
import { useToast } from '../../components/Toast';
import ConfirmDialog from '../../components/ConfirmDialog';
import { useCanWrite, READ_ONLY_HINT } from '../../context/SubscriptionContext';
import { useLanguage } from '../../context/LanguageContext';
import { X, TrendingDown, TrendingUp, Briefcase, Inbox, Send, Pencil, Trash2 } from 'lucide-react';

// Runs an async save, keeping the modal open (with the error shown) if it fails.
function useSave(onSave, onClose) {
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const save = async (payload) => {
    if (saving) return;
    setSaving(true); setError('');
    try { await onSave(payload); onClose(); }
    catch (err) { setError(err.message || 'Something went wrong. Please try again.'); setSaving(false); }
  };
  return { saving, error, save };
}

const CATEGORIES = ['Staff Salary', 'Fuel', 'Office Rent', 'Printing', 'Miscellaneous'];
const CAT_COLORS = { 'Staff Salary': '#6366f1', 'Fuel': '#f59e0b', 'Office Rent': '#10b981', 'Printing': '#ec4899', 'Miscellaneous': '#06b6d4' };

// Add a new expense, or correct one (`entry` given).
function ExpenseModal({ entry, onClose, onSave }) {
  const { t } = useLanguage();
  const [form, setForm] = useState(() => (entry
    ? { category: entry.category, amount: String(entry.amount), date: entry.date || todayLocal(), description: entry.description || '' }
    : { category: 'Staff Salary', amount: '', date: todayLocal(), description: '' }));
  const set = (k, v) => setForm(f => ({ ...f, [k]: v }));
  const { saving, error, save } = useSave(onSave, onClose);
  const categories = entry && !CATEGORIES.includes(entry.category) ? [entry.category, ...CATEGORIES] : CATEGORIES;
  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal" onClick={e => e.stopPropagation()}>
        <div className="modal-header">
          <div className="modal-title">{entry ? 'Edit expense' : t('logExpense')}</div>
          <button className="modal-close" onClick={onClose} aria-label="Close"><X size={16} /></button>
        </div>
        <div className="form-row">
          <div className="form-group">
            <label className="form-label">{t('category')}</label>
            <select className="form-input" value={form.category} onChange={e => set('category', e.target.value)}>
              {categories.map(c => <option key={c} value={c}>{c}</option>)}
            </select>
          </div>
          <div className="form-group">
            <label className="form-label">{t('amountRs')}</label>
            <input className="form-input" type="number" inputMode="decimal" value={form.amount} onChange={e => set('amount', e.target.value)} placeholder="e.g. 5000" />
          </div>
        </div>
        <div className="form-group">
          <label className="form-label">{t('dateLabel')}</label>
          <input className="form-input" type="date" required max={todayLocal()} value={form.date} onChange={e => set('date', e.target.value)} />
        </div>
        <div className="form-group">
          <label className="form-label">{t('descriptionLabel')}</label>
          <input className="form-input" value={form.description} maxLength={300} onChange={e => set('description', e.target.value)} placeholder="Brief description..." />
        </div>
        {error && <div className="form-alert" role="alert">{error}</div>}
        <button className="btn btn-primary w-full" disabled={saving || !(Number(form.amount) > 0) || !form.date} onClick={() => save({ ...form, amount: Number(form.amount) })}>
          <TrendingDown size={16} /> {saving ? 'Saving...' : entry ? 'Save changes' : t('logExpense')}
        </button>
      </div>
    </div>
  );
}

// Log a capital investment, or correct one (`entry` given).
function CapitalModal({ entry, onClose, onSave }) {
  const { t } = useLanguage();
  const [amount, setAmount] = useState(entry ? String(entry.amount) : '');
  const [note, setNote] = useState(entry?.note || '');
  const [date, setDate] = useState(entry?.date || todayLocal());
  const { saving, error, save } = useSave(onSave, onClose);
  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal" onClick={e => e.stopPropagation()}>
        <div className="modal-header">
          <div className="modal-title">{entry ? 'Edit investment' : t('logCapitalInvestment')}</div>
          <button className="modal-close" onClick={onClose} aria-label="Close"><X size={16} /></button>
        </div>
        <div className="form-group">
          <label className="form-label">{t('amountInvested')}</label>
          <input className="form-input" type="number" inputMode="decimal" value={amount} onChange={e => setAmount(e.target.value)} placeholder="e.g. 100000" />
        </div>
        <div className="form-group">
          <label className="form-label">{t('dateLabel')}</label>
          <input className="form-input" type="date" required max={todayLocal()} value={date} onChange={e => setDate(e.target.value)} />
        </div>
        <div className="form-group">
          <label className="form-label">{t('noteLabel')}</label>
          <input className="form-input" value={note} maxLength={300} onChange={e => setNote(e.target.value)} placeholder="Capital round description" />
        </div>
        {error && <div className="form-alert" role="alert">{error}</div>}
        <button className="btn btn-success w-full" disabled={saving || !(Number(amount) > 0) || !date} onClick={() => save({ amount: Number(amount), note, date })}>
          <TrendingUp size={16} /> {saving ? 'Saving...' : entry ? 'Save changes' : t('logInvestment')}
        </button>
      </div>
    </div>
  );
}

export default function Expenses() {
  const { state, actions, derived } = useAppData();
  const { showToast } = useToast();
  useEffect(() => { actions.refresh(); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  const { t } = useLanguage();
  const canWrite = useCanWrite();
  const [editor, setEditor] = useState(null);        // { kind: 'expenses' | 'capital', entry?: row }
  const [removing, setRemoving] = useState(null);    // { kind, entry }
  const [busy, setBusy] = useState(false);
  const [activeTab, setActiveTab] = useState('expenses');
  const createKey = useRef(null);                    // one key per new entry, reused if the save is retried

  const { totalExpenses, totalCapital, totalCollected } = derived;

  const openNew = (kind) => { createKey.current = newIdempotencyKey(); setEditor({ kind }); };
  const saveEntry = async (payload) => {
    const { kind, entry } = editor;
    if (entry) {
      await actions.updateEntry(kind, entry.id, payload);
      showToast(kind === 'expenses' ? 'Expense updated' : 'Investment updated');
    } else if (kind === 'expenses') {
      await actions.addExpense(payload, createKey.current);
      showToast('Expense saved');
    } else {
      await actions.addCapital(payload, createKey.current);
      showToast('Investment saved');
    }
  };
  const confirmRemove = async () => {
    setBusy(true);
    try {
      await actions.deleteEntry(removing.kind, removing.entry.id);
      showToast(removing.kind === 'expenses' ? 'Expense deleted' : 'Investment deleted');
      setRemoving(null);
    } catch (err) { showToast(err.message || 'Could not delete it. Please try again.', 'error'); }
    setBusy(false);
  };
  const rowActions = (kind, entry) => canWrite && (
    <div style={{ display: 'flex', gap: 6 }}>
      <button type="button" className="icon-btn" aria-label="Edit" title="Edit" onClick={() => setEditor({ kind, entry })}><Pencil size={15} /></button>
      <button type="button" className="icon-btn" aria-label="Delete" title="Delete" onClick={() => setRemoving({ kind, entry })}><Trash2 size={15} /></button>
    </div>
  );

  return (
    <div style={{ animation: 'fadeUp .4s ease' }}>
      <div className="page-header">
        <div>
          <div className="page-title">{t('expensesAndCapital')}</div>
          <div className="page-subtitle">{t('businessFinancialHealth')}</div>
        </div>
        {canWrite ? (
          <div className="page-header-actions">
            <button className="btn btn-secondary" onClick={() => openNew('capital')}><TrendingUp size={16} />{t('logInvestment')}</button>
            <button className="btn btn-primary" onClick={() => openNew('expenses')}><TrendingDown size={16} />{t('addExpense')}</button>
          </div>
        ) : <div className="form-alert" role="status">{READ_ONLY_HINT}</div>}
      </div>

      {/* P&L Summary */}
      <div className="grid-cols-4" style={{ gap: 12, marginBottom: 24 }}>
        {[
          { id: 'totalInvested', label: t('totalInvested'),  value: totalCapital,   color: 'var(--brand-light)', bg: 'var(--brand-soft)', icon: Briefcase },
          { id: 'totalCollected', label: t('totalCollected'), value: totalCollected, color: 'var(--green)',        bg: 'var(--green-soft)', icon: Inbox },
          { id: 'totalExpenses', label: t('totalExpenses'),  value: totalExpenses,  color: 'var(--red)',          bg: 'var(--red-soft)',   icon: Send },
        ].map(s => (
          <div key={s.id} style={{ background: s.bg, border: `1px solid ${s.color}33`, borderRadius: 16, padding: 18 }}>
            <div style={{ marginBottom: 8, color: s.color }}><s.icon size={22} /></div>
            <div style={{ fontSize: 11, color: 'var(--text-2)', fontWeight: 700, marginBottom: 4 }}>{s.label}</div>
            <div style={{ fontSize: 22, fontWeight: 900, color: s.color, fontFamily: 'var(--mono)' }}>₹{s.value.toLocaleString('en-IN')}</div>
          </div>
        ))}
      </div>

      {/* Tabs: Expenses / Capital */}
      <div className="chip-row" style={{ marginBottom: 16 }}>
        {[{ id: 'expenses', icon: Send, label: t('expenses') }, { id: 'capital', icon: Briefcase, label: t('capitalInvestments') }].map(tab => (
          <button key={tab.id} onClick={() => setActiveTab(tab.id)} className="btn btn-secondary btn-sm"
            style={{ background: activeTab === tab.id ? 'var(--brand-soft)' : undefined, color: activeTab === tab.id ? 'var(--brand-light)' : undefined, borderColor: activeTab === tab.id ? 'var(--brand)' : undefined }}>
            <tab.icon size={13} /> {tab.label}
          </button>
        ))}
      </div>

      {activeTab === 'expenses' && (
        <div className="table-wrap">
          <table>
            <thead>
              <tr><th>{t('dateLabel')}</th><th>{t('category')}</th><th>{t('amountRs')}</th><th>{t('descriptionLabel')}</th>{canWrite && <th />}</tr>
            </thead>
            <tbody>
              {state.expenses.length === 0 && <tr><td colSpan={5} style={{ textAlign: 'center', padding: 28, color: 'var(--text-2)' }}>No expenses yet.</td></tr>}
              {state.expenses.map(e => (
                <tr key={e.id}>
                  <td data-label={t('dateLabel')} style={{ fontSize: 13 }}>{e.date}</td>
                  <td data-label={t('category')}><span className="badge" style={{ background: `${CAT_COLORS[e.category] || '#64748b'}22`, color: CAT_COLORS[e.category] || '#64748b' }}>{e.category}</span></td>
                  <td data-label={t('amountRs')} style={{ fontWeight: 700, color: 'var(--red)', fontFamily: 'var(--mono)' }}>₹{Number(e.amount).toLocaleString('en-IN')}</td>
                  <td data-label={t('descriptionLabel')} style={{ fontSize: 13, color: 'var(--text-2)' }}>{e.description}</td>
                  {canWrite && <td data-label="">{rowActions('expenses', e)}</td>}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {activeTab === 'capital' && (
        <div className="table-wrap">
          <table>
            <thead>
              <tr><th>{t('dateLabel')}</th><th>{t('amountRs')}</th><th>{t('noteLabel')}</th>{canWrite && <th />}</tr>
            </thead>
            <tbody>
              {state.capital.length === 0 && <tr><td colSpan={4} style={{ textAlign: 'center', padding: 28, color: 'var(--text-2)' }}>No investments yet.</td></tr>}
              {state.capital.map(c => (
                <tr key={c.id}>
                  <td data-label={t('dateLabel')} style={{ fontSize: 13 }}>{c.date}</td>
                  <td data-label={t('amountRs')} style={{ fontWeight: 700, color: 'var(--green)', fontFamily: 'var(--mono)' }}>₹{Number(c.amount).toLocaleString('en-IN')}</td>
                  <td data-label={t('noteLabel')} style={{ fontSize: 13, color: 'var(--text-2)' }}>{c.note}</td>
                  {canWrite && <td data-label="">{rowActions('capital', c)}</td>}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {editor?.kind === 'expenses' && <ExpenseModal entry={editor.entry} onClose={() => setEditor(null)} onSave={saveEntry} />}
      {editor?.kind === 'capital' && <CapitalModal entry={editor.entry} onClose={() => setEditor(null)} onSave={saveEntry} />}
      <ConfirmDialog open={Boolean(removing)} title={removing?.kind === 'expenses' ? 'Delete this expense?' : 'Delete this investment?'}
        confirmLabel="Delete" busy={busy} onConfirm={confirmRemove} onCancel={() => setRemoving(null)}>
        {removing && <>₹{Number(removing.entry.amount).toLocaleString('en-IN')} on {removing.entry.date}
          {removing.entry.category ? ` (${removing.entry.category})` : ''} will be removed. The deletion is recorded in the audit log.</>}
      </ConfirmDialog>
    </div>
  );
}
