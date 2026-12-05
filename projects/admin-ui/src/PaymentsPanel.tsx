import { FormEvent, useEffect, useState } from 'react';
import { apiRequest } from './api';

interface GatewayItem {
  id: string;
  scope: string;
  provider: string;
  display_name: string;
  mode: string;
  is_default: boolean;
  is_active: boolean;
}

interface LinkItem {
  id: string;
  short_code: string;
  checkout_url: string;
  purpose: string;
  entity_type: string;
  entity_id: string;
  amount_minor: number;
  currency: string;
  status: string;
}

interface WalletItem {
  id: string;
  owner_type: string;
  owner_id: string;
  currency: string;
  balance_minor: number;
}

export default function PaymentsPanel({
  token,
  isPlatformScope,
}: {
  token: string;
  isPlatformScope: boolean;
}) {
  const scopeParam = isPlatformScope ? 'platform' : 'tenant';
  const [gateways, setGateways] = useState<GatewayItem[]>([]);
  const [links, setLinks] = useState<LinkItem[]>([]);
  const [wallets, setWallets] = useState<WalletItem[]>([]);
  const [notice, setNotice] = useState('');

  const [provider, setProvider] = useState('razorpay');
  const [displayName, setDisplayName] = useState('Razorpay Test');
  const [mode, setMode] = useState<'test' | 'live'>('test');
  const [apiKey, setApiKey] = useState('');
  const [apiSecret, setApiSecret] = useState('');
  const [webhookSecret, setWebhookSecret] = useState('');
  const [isDefault, setIsDefault] = useState(true);

  const [purpose, setPurpose] = useState('wallet_recharge');
  const [entityType, setEntityType] = useState('customer');
  const [entityId, setEntityId] = useState('');
  const [amountInr, setAmountInr] = useState('500');
  const [descText, setDescText] = useState('Wallet top-up');

  async function refresh() {
    const [gws, lks, wls] = await Promise.all([
      apiRequest<GatewayItem[]>(`/api/v1/payments/gateways?scope=${scopeParam}`, {}, token).catch(() => []),
      apiRequest<LinkItem[]>(`/api/v1/payments/links?scope=${scopeParam}`, {}, token).catch(() => []),
      apiRequest<WalletItem[]>(`/api/v1/payments/wallets?scope=${scopeParam}`, {}, token).catch(() => []),
    ]);
    setGateways(gws);
    setLinks(lks);
    setWallets(wls);
  }

  useEffect(() => {
    void refresh();
  }, [token, scopeParam]);

  async function handleAddGateway(e: FormEvent) {
    e.preventDefault();
    await apiRequest(
      '/api/v1/payments/gateways',
      {
        method: 'POST',
        body: JSON.stringify({
          scope: scopeParam,
          provider,
          display_name: displayName,
          mode,
          is_default: isDefault,
          credentials: { api_key: apiKey, api_secret: apiSecret, webhook_secret: webhookSecret },
        }),
      },
      token
    );
    setApiKey('');
    setApiSecret('');
    setWebhookSecret('');
    setNotice(`Added ${provider} (${mode}) gateway!`);
    await refresh();
  }

  async function setDefault(id: string) {
    await apiRequest(`/api/v1/payments/gateways/${id}/set-default`, { method: 'PATCH' }, token);
    setNotice('Updated default payment gateway.');
    await refresh();
  }

  async function toggleMode(g: GatewayItem) {
    const next = g.mode === 'test' ? 'live' : 'test';
    await apiRequest(
      `/api/v1/payments/gateways/${g.id}/mode`,
      { method: 'PATCH', body: JSON.stringify({ mode: next }) },
      token
    );
    setNotice(`Switched ${g.display_name} to ${next.toUpperCase()} mode.`);
    await refresh();
  }

  async function handleCreateLink(e: FormEvent) {
    e.preventDefault();
    const res = await apiRequest<{ short_code: string }>(
      '/api/v1/payments/links',
      {
        method: 'POST',
        body: JSON.stringify({
          scope: scopeParam,
          purpose,
          entity_type: entityType,
          entity_id: entityId || 'guest_1',
          amount_minor: Math.max(100, Math.round(Number(amountInr) * 100)),
          currency: 'INR',
          description: descText,
        }),
      },
      token
    );
    setNotice(`Created dynamic payment link: /pay/${res.short_code}`);
    await refresh();
  }

  return (
    <div style={{ display: 'grid', gap: 16 }}>
      {notice && (
        <div style={{ padding: 10, borderRadius: 8, background: '#eef2ff', color: '#3730a3', fontSize: 13 }}>
          {notice}
        </div>
      )}

      <div className="grid-2">
        <form onSubmit={handleAddGateway} className="card" style={{ display: 'grid', gap: 8 }}>
          <h3 style={{ marginTop: 0 }}>
            Configure {isPlatformScope ? 'Platform (Superadmin)' : 'Tenant'} Payment Gateways ({gateways.length})
          </h3>
          <div style={{ display: 'flex', gap: 8 }}>
            <select value={provider} onChange={(e) => setProvider(e.target.value)} style={{ flex: 1 }}>
              <option value="razorpay">Razorpay</option>
              <option value="stripe">Stripe</option>
              <option value="cashfree">Cashfree</option>
              <option value="phonepe">PhonePe</option>
              <option value="payu">PayU</option>
              <option value="paypal">PayPal</option>
            </select>
            <select value={mode} onChange={(e) => setMode(e.target.value as 'test' | 'live')}>
              <option value="test">Test / Sandbox</option>
              <option value="live">Live Production</option>
            </select>
          </div>
          <input value={displayName} onChange={(e) => setDisplayName(e.target.value)} placeholder="Display Name" required />
          <input value={apiKey} onChange={(e) => setApiKey(e.target.value)} placeholder="API Key / Key ID" required />
          <input type="password" value={apiSecret} onChange={(e) => setApiSecret(e.target.value)} placeholder="API Secret" required />
          <input type="password" value={webhookSecret} onChange={(e) => setWebhookSecret(e.target.value)} placeholder="Webhook Secret" />
          <label style={{ fontSize: 13, display: 'flex', gap: 6, alignItems: 'center' }}>
            <input type="checkbox" checked={isDefault} onChange={(e) => setIsDefault(e.target.checked)} />
            Set as Default Gateway (only 1 default per account)
          </label>
          <button type="submit" className="btn btn-primary">Save Gateway (Encrypted Vault)</button>
        </form>

        <form onSubmit={handleCreateLink} className="card" style={{ display: 'grid', gap: 8 }}>
          <h3 style={{ marginTop: 0 }}>Dynamic Payment Link Generator</h3>
          <div style={{ display: 'flex', gap: 8 }}>
            <select value={purpose} onChange={(e) => setPurpose(e.target.value)} style={{ flex: 1 }}>
              <option value="wallet_recharge">Wallet Recharge</option>
              <option value="booking">Booking Payment</option>
              <option value="driver">Driver Payment / Settlement</option>
              <option value="subscription">Tenant Subscription</option>
              <option value="custom">Custom Link</option>
            </select>
            <select value={entityType} onChange={(e) => setEntityType(e.target.value)}>
              <option value="customer">Customer</option>
              <option value="driver">Driver</option>
              <option value="tenant">Tenant</option>
              <option value="booking">Booking</option>
            </select>
          </div>
          <input value={entityId} onChange={(e) => setEntityId(e.target.value)} placeholder="Customer / Driver / Tenant / Booking ID" required />
          <input type="number" value={amountInr} onChange={(e) => setAmountInr(e.target.value)} placeholder="Amount (INR)" required />
          <input value={descText} onChange={(e) => setDescText(e.target.value)} placeholder="Description" />
          <button type="submit" className="btn btn-primary">Generate Dynamic Payment Link</button>
        </form>
      </div>

      <div className="card">
        <h3 style={{ marginTop: 0 }}>Configured Gateways (User Can Switch at Checkout)</h3>
        <table className="data-table">
          <thead>
            <tr><th>Name</th><th>Provider</th><th>Mode</th><th>Default</th><th>Actions</th></tr>
          </thead>
          <tbody>
            {gateways.map((g) => (
              <tr key={g.id}>
                <td>{g.display_name}</td>
                <td><code>{g.provider}</code></td>
                <td><span className={`badge ${g.mode === 'live' ? 'badge-ok' : 'badge-warn'}`}>{g.mode.toUpperCase()}</span></td>
                <td>{g.is_default ? <span className="badge badge-ok">DEFAULT</span> : '-'}</td>
                <td style={{ display: 'flex', gap: 6 }}>
                  {!g.is_default && <button className="btn" onClick={() => void setDefault(g.id)}>Set Default</button>}
                  <button className="btn" onClick={() => void toggleMode(g)}>Switch to {g.mode === 'test' ? 'Live' : 'Test'}</button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <div className="grid-2">
        <div className="card">
          <h3 style={{ marginTop: 0 }}>Payment Links ({links.length})</h3>
          <table className="data-table">
            <thead><tr><th>Code</th><th>Purpose</th><th>Amount</th><th>Status</th></tr></thead>
            <tbody>
              {links.map((l) => (
                <tr key={l.id}>
                  <td><a href={`http://localhost:5174${l.checkout_url}`} target="_blank" rel="noreferrer">{l.short_code}</a></td>
                  <td>{l.purpose} ({l.entity_type})</td>
                  <td>{l.currency} {(l.amount_minor / 100).toFixed(2)}</td>
                  <td><span className="badge">{l.status}</span></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        <div className="card">
          <h3 style={{ marginTop: 0 }}>Dynamic Wallets ({wallets.length})</h3>
          <table className="data-table">
            <thead><tr><th>Owner</th><th>ID</th><th>Balance</th></tr></thead>
            <tbody>
              {wallets.map((w) => (
                <tr key={w.id}>
                  <td>{w.owner_type}</td>
                  <td><code>{w.owner_id}</code></td>
                  <td><strong>{w.currency} {(w.balance_minor / 100).toFixed(2)}</strong></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
