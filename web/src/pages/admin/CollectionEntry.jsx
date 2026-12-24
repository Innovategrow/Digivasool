import { useState, useEffect, useMemo, useRef } from 'react';
import { ArrowLeft, Wallet, Banknote, Search, Filter, MapPin } from 'lucide-react';
import { useNavigate } from 'react-router-dom';
import { apiFetch, fetchList, newIdempotencyKey, readCachedList, readError } from '../../utils/api';
import { useLanguage } from '../../context/LanguageContext';
import { useAuth } from '../../context/AuthContext';
import { useToast } from '../../components/Toast';
import { useCanWrite, READ_ONLY_HINT } from '../../context/SubscriptionContext';

export default function CollectionEntry() {
  const navigate = useNavigate();
  const { t } = useLanguage();
  const SORT_OPTIONS = [
    { value: 'balance',  icon: null,   label: t('highestBalance') },
    { value: 'name',     icon: null,   label: t('nameAZ') },
    { value: 'location', icon: MapPin, label: t('byArea') },
    { value: 'newest',   icon: null,   label: t('newestFirst') },
  ];
  const [loans, setLoans] = useState(() => readCachedList('/api/loans/') || []);
  const [selectedLoan, setSelectedLoan] = useState(null);
  const [amount, setAmount] = useState('');
  const [paymentMethod, setPaymentMethod] = useState('Cash');
  const [loading, setLoading] = useState(false);
  const [searchQuery, setSearchQuery] = useState('');
  const [sortBy, setSortBy] = useState('balance');
  const [showFilters, setShowFilters] = useState(false);
  const { user } = useAuth();
  const { showToast } = useToast();
  const canWrite = useCanWrite();
  const paymentKeyRef = useRef(null);
  // Changing the entry makes it a new payment; retrying the same entry reuses its key
  useEffect(() => { paymentKeyRef.current = null; }, [selectedLoan?.id, amount, paymentMethod]);

  useEffect(() => {
    fetchList('/api/loans/', 'Could not load borrowers.')
      .then(setLoans)
      .catch(err => showToast(err.message || 'Could not load borrowers. Check your connection.', 'error'));
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const processedLoans = useMemo(() => {
    // Only borrowers who still owe money can be collected from (settled loans can't be "collected" again)
    let filtered = loans.filter(l => l.status === 'active' && Number(l.pending_amount) > 0);
    if (searchQuery) {
      filtered = filtered.filter(l =>
        l.customer_name.toLowerCase().includes(searchQuery.toLowerCase()) ||
        (l.customer_address || '').toLowerCase().includes(searchQuery.toLowerCase())
      );
    }
    return [...filtered].sort((a, b) => {
      if (sortBy === 'balance') return b.pending_amount - a.pending_amount;
      if (sortBy === 'name') return a.customer_name.localeCompare(b.customer_name);
      if (sortBy === 'location') return (a.zone || a.customer_address || '').localeCompare(b.zone || b.customer_address || '');
      if (sortBy === 'newest') return new Date(b.created_at) - new Date(a.created_at);
      return 0;
    });
  }, [loans, searchQuery, sortBy]);

  const owed = Number(selectedLoan?.pending_amount) || 0;
  const overLimit = Number(amount) > owed;

  const handleSave = async () => {
    if (loading || !amount || !selectedLoan || overLimit || !(Number(amount) > 0)) return;
    if (!paymentKeyRef.current) paymentKeyRef.current = newIdempotencyKey();
    setLoading(true);
    try {
      const res = await apiFetch(`/api/loans/${selectedLoan.id}/payments`, {
        method: 'POST',
        headers: { 'Idempotency-Key': paymentKeyRef.current },
        body: JSON.stringify({ amount: parseFloat(amount), payment_method: paymentMethod, collector_name: user?.name }),
      });
      if (!res.ok) throw new Error(await readError(res));
      const data = await res.json();
      const updated = { ...selectedLoan, ...(data.data || {}) };
      paymentKeyRef.current = null;
      setSelectedLoan(updated);
      setLoans(current => current.map(l => l.id === updated.id ? updated : l));
      showToast(`Payment of ₹${Number(amount).toLocaleString('en-IN')} recorded`);
      setAmount('');
    } catch (err) {
      showToast(err.message || 'Something went wrong. Please try again.', 'error');
    } finally {
      setLoading(false);
    }
  };

  if (!selectedLoan) {
    return (
      <div className="screen-container pt-4">
        <div style={{ display: 'flex', alignItems: 'center', gap: '16px', marginBottom: '24px' }}>
          <button onClick={() => navigate(-1)} style={{ background: 'var(--surface)', border: '1px solid var(--border)', borderRadius: '12px', padding: '8px', color: 'var(--text)', cursor: 'pointer', display: 'flex' }}>
            <ArrowLeft size={20} />
          </button>
          <h2 style={{ fontSize: '20px', fontWeight: 800 }}>{t('selectBorrower')}</h2>
        </div>

        {loans.length === 0 ? (
          <p className="text-muted text-center mt-4">{t('noActiveLoans')}</p>
        ) : (
          <>
            <div style={{ display: 'flex', gap: '12px', marginBottom: '16px' }}>
              <div style={{ position: 'relative', flex: 1 }}>
                <Search size={18} style={{ position: 'absolute', left: '14px', top: '50%', transform: 'translateY(-50%)', color: 'var(--text-2)' }} />
                <input type="text" value={searchQuery} onChange={e => setSearchQuery(e.target.value)}
                  placeholder={t('searchNameLocation')} className="form-input" style={{ paddingLeft: '40px', borderRadius: '16px' }} />
              </div>
              <button onClick={() => setShowFilters(!showFilters)}
                style={{ background: showFilters ? 'var(--brand-soft)' : 'var(--surface)', border: `1px solid ${showFilters ? 'var(--brand)' : 'var(--border)'}`, color: showFilters ? 'var(--brand)' : 'var(--text)', padding: '0 16px', borderRadius: '16px', cursor: 'pointer', transition: 'all 0.2s' }}>
                <Filter size={18} />
              </button>
            </div>

            {showFilters && (
              <div style={{ display: 'flex', gap: '8px', marginBottom: '16px', overflowX: 'auto', paddingBottom: '4px' }}>
                {SORT_OPTIONS.map(opt => (
                  <button key={opt.value} onClick={() => setSortBy(opt.value)}
                    style={{ padding: '6px 14px', borderRadius: '20px', fontSize: '13px', fontWeight: 600, border: 'none', cursor: 'pointer', whiteSpace: 'nowrap',
                      background: sortBy === opt.value ? 'var(--text)' : 'var(--surface)',
                      color: sortBy === opt.value ? 'var(--bg)' : 'var(--text-2)', display: 'inline-flex', alignItems: 'center', gap: 6 }}>
                    {opt.icon && <opt.icon size={13} />}{opt.label}
                  </button>
                ))}
              </div>
            )}

            <div style={{ display: 'grid', gridTemplateColumns: '1fr', gap: '12px' }}>
              {processedLoans.map(loan => (
                <div key={loan.id} className="card" onClick={() => setSelectedLoan(loan)}
                  style={{ padding: '16px', cursor: 'pointer', margin: 0, display: 'flex', alignItems: 'center', gap: '16px', transition: 'transform 0.2s', border: '1px solid var(--border)' }}>
                  <div className="party-avatar">{loan.customer_name.charAt(0).toUpperCase()}</div>
                  <div style={{ flex: 1 }}>
                    <h3 style={{ fontSize: '16px', fontWeight: 700 }}>{loan.customer_name}</h3>
                    <div className="text-muted" style={{ fontSize: '12px', marginTop: '2px' }}>Due: {loan.closing_date}</div>
                    {loan.customer_address && (
                      <div style={{ fontSize: '11px', color: 'var(--text-2)', marginTop: 2, display: 'flex', alignItems: 'center', gap: 4 }}>
                        <MapPin size={10} /> {loan.customer_address.split(',')[0]}
                      </div>
                    )}
                  </div>
                  <div style={{ textAlign: 'right' }}>
                    <div className="text-muted" style={{ fontSize: '11px', textTransform: 'uppercase', letterSpacing: '0.5px' }}>Balance</div>
                    <div className={loan.pending_amount > 0 ? 'text-warning' : 'text-green'} style={{ fontWeight: 800, fontSize: '15px' }}>₹{loan.pending_amount.toLocaleString()}</div>
                  </div>
                </div>
              ))}
              {processedLoans.length === 0 && <p className="text-center text-muted">{t('noMembersMatch')}</p>}
            </div>
          </>
        )}
      </div>
    );
  }

  const progress = selectedLoan.due_amount > 0 ? Math.min((selectedLoan.collected_amount / selectedLoan.due_amount) * 100, 100) : 0;
  const clampedProgress = Math.min(Math.max(progress, 0), 100);

  return (
    <div className="screen-container pt-4">
      <div style={{ display: 'flex', alignItems: 'center', gap: '16px', marginBottom: '24px' }}>
        <button onClick={() => setSelectedLoan(null)} style={{ background: 'var(--surface)', border: '1px solid var(--border)', borderRadius: '12px', padding: '8px', color: 'var(--text)', cursor: 'pointer', display: 'flex' }}>
          <ArrowLeft size={20} />
        </button>
        <h2 style={{ fontSize: '20px', fontWeight: 800 }}>{t('capturePayment')}</h2>
      </div>

      <div className="card">
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '20px' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: '12px' }}>
            <div className="party-avatar">{selectedLoan.customer_name.charAt(0).toUpperCase()}</div>
            <div>
              <h3 style={{ fontSize: '18px', fontWeight: 800 }}>{selectedLoan.customer_name}</h3>
              <div style={{ fontSize: '12px', color: 'var(--text-2)' }}>
                {t('statusColon')} <span className="text-green" style={{ textTransform: 'uppercase' }}>{selectedLoan.status}</span>
              </div>
              {selectedLoan.customer_address && (
                <div style={{ fontSize: '11px', color: 'var(--text-2)', marginTop: 2, display: 'flex', alignItems: 'center', gap: 4 }}><MapPin size={10} /> {selectedLoan.customer_address.split(',')[0]}</div>
              )}
            </div>
          </div>
        </div>

        <div style={{ background: 'var(--bg)', borderRadius: '12px', padding: '16px', marginBottom: '20px' }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: '8px', fontSize: '13px' }}>
            <span className="text-muted">{t('recoveryProgress')}</span>
            <span style={{ fontWeight: 700, color: 'var(--green)' }}>{clampedProgress.toFixed(1)}%</span>
          </div>
          <div style={{ height: '8px', background: 'var(--surface-3)', borderRadius: '4px', overflow: 'hidden' }}>
            <div style={{ width: `${clampedProgress}%`, height: '100%', background: 'var(--green)', transition: 'width 0.5s ease' }} />
          </div>
        </div>

        <div className="detail-grid">
          <div className="detail-row">
            <span className="detail-label">{t('principalAmount')}</span>
            <span className="detail-value text-muted">₹{selectedLoan.loan_amount?.toLocaleString()}</span>
          </div>
          <div className="detail-row">
            <span className="detail-label">{t('totalDueLabel')}</span>
            <span className="detail-value">₹{selectedLoan.due_amount?.toLocaleString()}</span>
          </div>
          <div className="detail-row">
            <span className="detail-label">{t('recovered')}</span>
            <span className="detail-value text-green">₹{selectedLoan.collected_amount?.toLocaleString()}</span>
          </div>
          <div className="detail-row pt-2" style={{ borderTop: '1px solid var(--border)', paddingTop: '12px' }}>
            <span className="detail-label text-warning" style={{ fontWeight: 700 }}>{t('outstandingBalance')}</span>
            <span className="detail-value text-warning" style={{ fontSize: '18px' }}>₹{selectedLoan.pending_amount?.toLocaleString()}</span>
          </div>
        </div>
      </div>

      <div className="card" style={{ padding: '24px' }}>
        <h3 style={{ fontSize: '14px', marginBottom: '16px', color: 'var(--text-2)', textTransform: 'uppercase', letterSpacing: '0.5px' }}>{t('paymentDetails')}</h3>

        <div style={{ position: 'relative', marginBottom: '20px' }}>
          <span style={{ position: 'absolute', left: '16px', top: '50%', transform: 'translateY(-50%)', fontSize: '24px', color: 'var(--text-2)', fontWeight: 800 }}>₹</span>
          <input type="number" value={amount} onChange={e => setAmount(e.target.value)} placeholder="0.00"
            style={{ width: '100%', background: 'var(--bg)', border: '2px solid var(--brand-soft)', borderRadius: '16px', padding: '20px 20px 20px 48px', fontSize: '32px', fontWeight: 800, color: 'var(--text)', outline: 'none', transition: 'border-color 0.2s' }} />
        </div>

        <div className="payment-toggle" style={{ marginBottom: '24px' }}>
          <button className={`payment-btn ${paymentMethod === 'Cash' ? 'active' : ''}`} onClick={() => setPaymentMethod('Cash')}>
            <Banknote size={20} /> {t('cashFlow')}
          </button>
          <button className={`payment-btn ${paymentMethod === 'GPay' ? 'active' : ''}`} onClick={() => setPaymentMethod('GPay')}>
            <Wallet size={20} /> {t('upiGpay')}
          </button>
        </div>

        {overLimit && <div className="form-alert" role="alert">That is more than the ₹{owed.toLocaleString('en-IN')} still owed.</div>}
        {!canWrite && <div className="form-alert" role="alert">{READ_ONLY_HINT}</div>}
        <button className="save-btn" onClick={handleSave} disabled={loading || !canWrite || !(Number(amount) > 0) || overLimit || owed <= 0}>
          {loading ? t('processing') : `${t('record')} ₹${amount || '0'} ${t('payment')}`}
        </button>
      </div>
    </div>
  );
}
