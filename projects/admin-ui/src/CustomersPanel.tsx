import { FormEvent, useCallback, useEffect, useState } from 'react';
import { apiRequest } from './api';
import Modal from './Modal';

interface LeadItem {
  id: string;
  customer_name: string;
  contact_info: string;
  source_channel: string;
  intent_type: string;
  ai_score: string;
  ai_analysis_summary: string;
  budget_or_value: string;
  follow_up_at: string | null;
  follow_up_channel: string;
  status: string;
  created_at: string;
}

export interface CustomerProfileItem {
  id: string;
  external_user_id: string;
  audience_role?: string;
  channel: string;
  display_name: string;
  email: string;
  phone: string;
  has_password?: boolean;
  preferences_json: Record<string, unknown>;
  short_memory_json: { role: string; text: string }[];
  long_memory_summary: string;
  wallet_balance_minor: number;
  wallet_currency: string;
  last_seen_at: string;
}

interface LedgerEntry {
  id: string;
  entry_type: string;
  amount_minor: number;
  purpose: string;
  description: string;
  created_at: string;
}

export default function CustomersPanel({
  token,
  hasTenantContext,
  customers,
  rolesList,
  onRefresh,
}: {
  token: string;
  hasTenantContext: boolean;
  customers: CustomerProfileItem[];
  rolesList?: { id: string; role_key: string; display_name: string; role_scope?: string; is_default?: boolean }[];
  onRefresh: () => Promise<void>;
}) {
  const audienceRoles = (rolesList || []).filter((r) => (r.role_scope || 'audience') !== 'staff');
  const defaultRoleKey =
    audienceRoles.find((r) => r.is_default)?.role_key || audienceRoles[0]?.role_key || 'customer';
  const [notice, setNotice] = useState('');
  const [viewMode, setViewMode] = useState<'customers' | 'leads'>(() => {
    const parts = window.location.pathname.replace(/^\/+|\/+$/g, '').split('/').filter(Boolean);
    const seg = parts[0] === 'account' ? parts[2] : parts[1];
    return seg === 'leads' ? 'leads' : 'customers';
  });

  useEffect(() => {
    const targetPath = `/account/customers/${viewMode}`;
    if (window.location.pathname !== targetPath || window.location.search) {
      window.history.replaceState(null, '', targetPath);
    }
  }, [viewMode]);
  const [leads, setLeads] = useState<LeadItem[]>([]);
  const [showAdd, setShowAdd] = useState(false);
  const [editTarget, setEditTarget] = useState<CustomerProfileItem | null>(null);
  const [walletTarget, setWalletTarget] = useState<CustomerProfileItem | null>(null);
  const [passTarget, setPassTarget] = useState<CustomerProfileItem | null>(null);

  // Add Customer form
  const [cName, setCName] = useState('');
  const [cRole, setCRole] = useState(defaultRoleKey);
  const [cPhone, setCPhone] = useState('');
  const [cEmail, setCEmail] = useState('');
  const [cPass, setCPass] = useState('');
  const [cMemory, setCMemory] = useState('');

  // Edit Profile & Memory form
  const [eName, setEName] = useState('');
  const [eRole, setERole] = useState('customer');
  const [ePhone, setEPhone] = useState('');
  const [eEmail, setEEmail] = useState('');
  const [eLongMem, setELongMem] = useState('');

  // Wallet modal
  const [wAction, setWAction] = useState<'credit' | 'debit'>('credit');
  const [wAmountInr, setWAmountInr] = useState('500');
  const [wReason, setWReason] = useState('Manual admin adjustment');
  const [wLedger, setWLedger] = useState<LedgerEntry[]>([]);

  // Password modal
  const [newCustPass, setNewCustPass] = useState('');

  async function handleAddCustomer(e: FormEvent) {
    e.preventDefault();
    await apiRequest(
      '/api/v1/customers',
      {
        method: 'POST',
        body: JSON.stringify({
          display_name: cName,
          audience_role: cRole,
          phone: cPhone,
          email: cEmail,
          password: cPass,
          long_memory_summary: cMemory,
        }),
      },
      token
    );
    setCName('');
    setCPhone('');
    setCEmail('');
    setCPass('');
    setCMemory('');
    setShowAdd(false);
    setNotice('Customer added!');
    await onRefresh();
  }

  function openEdit(c: CustomerProfileItem) {
    setEditTarget(c);
    setEName(c.display_name);
    setERole(c.audience_role || 'customer');
    setEPhone(c.phone);
    setEEmail(c.email);
    setELongMem(c.long_memory_summary);
  }

  async function handleSaveEdit(e: FormEvent) {
    e.preventDefault();
    if (!editTarget) return;
    await apiRequest(
      `/api/v1/customers/${editTarget.id}`,
      {
        method: 'PATCH',
        body: JSON.stringify({
          display_name: eName,
          audience_role: eRole,
          phone: ePhone,
          email: eEmail,
          long_memory_summary: eLongMem,
        }),
      },
      token
    );
    setEditTarget(null);
    setNotice('Customer profile & long-term memory updated.');
    await onRefresh();
  }

  async function clearShortMemory(id: string) {
    await apiRequest(
      `/api/v1/customers/${id}`,
      { method: 'PATCH', body: JSON.stringify({ clear_short_memory: true }) },
      token
    );
    setNotice('Short-term memory cleared.');
    await onRefresh();
  }

  async function openWallet(c: CustomerProfileItem) {
    setWalletTarget(c);
    const res = await apiRequest<{ entries: LedgerEntry[] }>(
      `/api/v1/customers/${c.id}/wallet/ledger`,
      {},
      token
    ).catch(() => ({ entries: [] }));
    setWLedger(res.entries);
  }

  async function handleAdjustWallet(e: FormEvent) {
    e.preventDefault();
    if (!walletTarget) return;
    try {
      const minor = Math.max(100, Math.round(Number(wAmountInr) * 100));
      await apiRequest(
        `/api/v1/customers/${walletTarget.id}/wallet/adjust`,
        {
          method: 'POST',
          body: JSON.stringify({ action: wAction, amount_minor: minor, reason: wReason }),
        },
        token
      );
      setNotice(`Wallet ${wAction} of INR ${wAmountInr} applied!`);
      await openWallet(walletTarget);
      await onRefresh();
    } catch (err) {
      setNotice(`Error: ${(err as Error).message}`);
    }
  }

  async function handleSetPassword(e: FormEvent) {
    e.preventDefault();
    if (!passTarget) return;
    await apiRequest(
      `/api/v1/customers/${passTarget.id}/set-password`,
      { method: 'POST', body: JSON.stringify({ new_password: newCustPass }) },
      token
    );
    setNewCustPass('');
    setPassTarget(null);
    setNotice('Customer password updated!');
    await onRefresh();
  }

  const loadLeads = useCallback(async () => {
    if (!hasTenantContext) return;
    try {
      const rows = await apiRequest<LeadItem[]>('/api/v1/customers/leads', {}, token);
      setLeads(rows);
    } catch {
      // ignore if restricted
    }
  }, [hasTenantContext, token]);

  useEffect(() => {
    if (viewMode === 'leads') void loadLeads();
  }, [viewMode, loadLeads]);

  if (!hasTenantContext) {
    return (
      <div className="card">
        <h3 style={{ marginTop: 0 }}>Select a Tenant First</h3>
        <p style={{ color: '#64748b', fontSize: 13 }}>
          You are logged in as Platform Superuser without an active tenant. Click <strong>Silent Login</strong> on any tenant in <strong>Superuser Console</strong> (or use the top tenant switcher) to view &amp; manage that tenant&apos;s customers and wallets.
        </p>
      </div>
    );
  }

  return (
    <div>
      <div className="page-header">
        <div>
          <h2 style={{ margin: 0, fontSize: 20 }}>Customers, Memory &amp; Wallets ({customers.length})</h2>
          <div style={{ fontSize: 12, color: '#64748b' }}>Manage customer profiles, passwords, short/long memory, wallets &amp; AI Lead Pipeline</div>
        </div>
        <div style={{ display: 'flex', gap: 8 }}>
          <button
            type="button"
            className={`btn ${viewMode === 'customers' ? 'btn-primary' : ''}`}
            onClick={() => setViewMode('customers')}
          >
            Customers ({customers.length})
          </button>
          <button
            type="button"
            className={`btn ${viewMode === 'leads' ? 'btn-primary' : ''}`}
            onClick={() => setViewMode('leads')}
          >
            AI Lead Pipeline ({leads.length})
          </button>
          <button className="btn-primary" onClick={() => setShowAdd(true)}>+ Add Customer</button>
        </div>
      </div>

      {viewMode === 'leads' && (
        <div className="card" style={{ padding: 0, overflow: 'hidden', marginBottom: 16 }}>
          <table className="data-table" style={{ width: '100%', borderCollapse: 'collapse' }}>
            <thead>
              <tr>
                <th>Customer / Contact</th>
                <th>Intent</th>
                <th>AI Score</th>
                <th>AI Analysis Summary</th>
                <th>Follow-Up</th>
                <th>Status</th>
              </tr>
            </thead>
            <tbody>
              {leads.map((l) => (
                <tr key={l.id}>
                  <td>
                    <strong>{l.customer_name || 'Guest'}</strong>
                    <div style={{ fontSize: 11, color: '#64748b' }}>{l.contact_info || l.source_channel}</div>
                  </td>
                  <td><span className="badge">{l.intent_type}</span></td>
                  <td>
                    <span className={`badge ${l.ai_score === 'hot' ? 'badge-warn' : 'badge-success'}`}>
                      {l.ai_score.toUpperCase()}
                    </span>
                  </td>
                  <td style={{ fontSize: 12, maxWidth: 300 }}>{l.ai_analysis_summary || '—'}</td>
                  <td style={{ fontSize: 11 }}>
                    {l.follow_up_at ? `${l.follow_up_channel}: ${new Date(l.follow_up_at).toLocaleString()}` : '—'}
                  </td>
                  <td><span className="badge">{l.status}</span></td>
                </tr>
              ))}
              {leads.length === 0 && (
                <tr>
                  <td colSpan={6} style={{ textAlign: 'center', color: '#64748b', padding: 24 }}>
                    No AI leads captured yet. Start a chat with Puruva AI to capture &amp; score leads automatically.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      )}

      {notice && (
        <div style={{ padding: 10, marginBottom: 14, borderRadius: 10, background: '#eef2ff', color: '#3730a3', fontSize: 13 }}>
          {notice}
        </div>
      )}

      <div className="card" style={{ padding: 0, overflow: 'hidden' }}>
        <table className="data-table">
          <thead>
            <tr>
              <th>Customer</th>
              <th>Contact</th>
              <th>Channel</th>
              <th>Wallet Balance</th>
              <th>Memory (Short / Long)</th>
              <th>Actions</th>
            </tr>
          </thead>
          <tbody>
            {customers.length === 0 ? (
              <tr><td colSpan={6} style={{ textAlign: 'center', color: '#64748b', padding: 24 }}>No customers yet. Click &quot;+ Add Customer&quot; to create one.</td></tr>
            ) : customers.map((c) => (
              <tr key={c.id}>
                <td>
                  <strong>{c.display_name || c.external_user_id}</strong>{' '}
                  <span className="badge badge-ok">{c.audience_role || 'customer'}</span>
                  <div style={{ fontSize: 11, color: '#64748b' }}>ID: {c.external_user_id}</div>
                </td>
                <td>
                  <div>{c.phone || '-'}</div>
                  <div style={{ fontSize: 11, color: '#64748b' }}>{c.email || ''}</div>
                </td>
                <td><span className="badge">{c.channel}</span></td>
                <td>
                  <strong>{c.wallet_currency} {(c.wallet_balance_minor / 100).toFixed(2)}</strong>
                </td>
                <td style={{ fontSize: 12 }}>
                  <div>Short: {c.short_memory_json.length} turns</div>
                  <div style={{ color: '#64748b' }}>{c.long_memory_summary ? `${c.long_memory_summary.slice(0, 50)}...` : 'No long memory'}</div>
                </td>
                <td>
                  <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                    <button onClick={() => openEdit(c)}>Edit Profile</button>
                    <button className="btn-primary" onClick={() => void openWallet(c)}>Wallet +/-</button>
                    <button onClick={() => setPassTarget(c)}>Password</button>
                    <button onClick={() => void clearShortMemory(c.id)}>Clear Short</button>
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {/* Add Customer Modal */}
      <Modal title="Add New Customer" open={showAdd} onClose={() => setShowAdd(false)}>
        <form onSubmit={handleAddCustomer} style={{ display: 'grid', gap: 10 }}>
          <input value={cName} onChange={(e) => setCName(e.target.value)} placeholder="Full Name" required />
          <label style={{ fontSize: 12, fontWeight: 600 }}>User Type / Role</label>
          <select value={cRole} onChange={(e) => setCRole(e.target.value)}>
            {(audienceRoles.length > 0
              ? audienceRoles
              : [{ id: 'def', role_key: 'customer', display_name: 'Customer (Default)', is_default: true }]
            ).map((r) => (
              <option key={r.id} value={r.role_key}>
                {r.display_name} ({r.role_key}){r.is_default ? ' ★ Default' : ''}
              </option>
            ))}
          </select>
          <input value={cPhone} onChange={(e) => setCPhone(e.target.value)} placeholder="Mobile Number (e.g. +919876543210)" />
          <input type="email" value={cEmail} onChange={(e) => setCEmail(e.target.value)} placeholder="Email Address" />
          <input type="password" value={cPass} onChange={(e) => setCPass(e.target.value)} placeholder="Initial Password (optional)" />
          <textarea rows={2} value={cMemory} onChange={(e) => setCMemory(e.target.value)} placeholder="Long-term notes (preferences, city, VIP status)" />
          <button type="submit" className="btn-primary">Create Customer</button>
        </form>
      </Modal>

      {/* Edit Profile & Memory Modal */}
      <Modal title={`Edit Customer: ${editTarget?.display_name || ''}`} open={Boolean(editTarget)} onClose={() => setEditTarget(null)}>
        <form onSubmit={handleSaveEdit} style={{ display: 'grid', gap: 10 }}>
          <input value={eName} onChange={(e) => setEName(e.target.value)} placeholder="Display Name" required />
          <label style={{ fontSize: 12, fontWeight: 600 }}>User Type / Role</label>
          <select value={eRole} onChange={(e) => setERole(e.target.value)}>
            {(audienceRoles.length > 0
              ? audienceRoles
              : [{ id: 'def', role_key: 'customer', display_name: 'Customer (Default)', is_default: true }]
            ).map((r) => (
              <option key={r.id} value={r.role_key}>
                {r.display_name} ({r.role_key}){r.is_default ? ' ★ Default' : ''}
              </option>
            ))}
          </select>
          <input value={ePhone} onChange={(e) => setEPhone(e.target.value)} placeholder="Phone" />
          <input value={eEmail} onChange={(e) => setEEmail(e.target.value)} placeholder="Email" />
          <label style={{ fontSize: 12, fontWeight: 600 }}>Long-Term Memory (Persistent Across Sessions)</label>
          <textarea rows={4} value={eLongMem} onChange={(e) => setELongMem(e.target.value)} />
          <button type="submit" className="btn-primary">Save Changes</button>
        </form>
      </Modal>

      {/* Wallet Add / Deduct Modal */}
      <Modal title={`Customer Wallet: ${walletTarget?.display_name || ''}`} open={Boolean(walletTarget)} onClose={() => setWalletTarget(null)}>
        {walletTarget && (
          <div style={{ display: 'grid', gap: 12 }}>
            <div style={{ padding: 12, borderRadius: 10, background: '#f8fafc', border: '1px solid #e2e8f0' }}>
              <div style={{ fontSize: 12, color: '#64748b' }}>Current Balance</div>
              <div style={{ fontSize: 24, fontWeight: 800 }}>
                {walletTarget.wallet_currency} {(walletTarget.wallet_balance_minor / 100).toFixed(2)}
              </div>
            </div>
            <form onSubmit={handleAdjustWallet} style={{ display: 'grid', gap: 8 }}>
              <div style={{ display: 'flex', gap: 8 }}>
                <select value={wAction} onChange={(e) => setWAction(e.target.value as 'credit' | 'debit')} style={{ flex: 1 }}>
                  <option value="credit">+ Add Funds (Credit)</option>
                  <option value="debit">- Deduct Funds (Debit)</option>
                </select>
                <input type="number" value={wAmountInr} onChange={(e) => setWAmountInr(e.target.value)} placeholder="Amount (INR)" required style={{ width: 130 }} />
              </div>
              <input value={wReason} onChange={(e) => setWReason(e.target.value)} placeholder="Reason / Reference" required />
              <button type="submit" className={wAction === 'credit' ? 'btn-success' : 'btn-danger'}>
                {wAction === 'credit' ? 'Add to Wallet' : 'Deduct from Wallet'}
              </button>
            </form>
            <div style={{ maxHeight: 180, overflowY: 'auto' }}>
              <div style={{ fontSize: 12, fontWeight: 700, marginBottom: 6 }}>Recent Ledger</div>
              {wLedger.length === 0 ? (
                <div style={{ fontSize: 12, color: '#64748b' }}>No wallet transactions yet.</div>
              ) : wLedger.map((l) => (
                <div key={l.id} style={{ display: 'flex', justifyContent: 'space-between', fontSize: 12, padding: '6px 0', borderBottom: '1px solid #f1f5f9' }}>
                  <span>{l.description}</span>
                  <strong style={{ color: l.entry_type === 'credit' ? '#16a34a' : '#dc2626' }}>
                    {l.entry_type === 'credit' ? '+' : '-'}{(l.amount_minor / 100).toFixed(2)}
                  </strong>
                </div>
              ))}
            </div>
          </div>
        )}
      </Modal>

      {/* Set / Reset Password Modal */}
      <Modal title={`Set / Reset Password: ${passTarget?.display_name || ''}`} open={Boolean(passTarget)} onClose={() => setPassTarget(null)}>
        <form onSubmit={handleSetPassword} style={{ display: 'grid', gap: 10 }}>
          <input
            type="password"
            value={newCustPass}
            onChange={(e) => setNewCustPass(e.target.value)}
            placeholder="New Password (min 6 chars)"
            minLength={6}
            required
          />
          <button type="submit" className="btn-primary">Update Customer Password</button>
        </form>
      </Modal>
    </div>
  );
}
