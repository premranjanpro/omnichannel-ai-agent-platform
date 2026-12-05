import { useEffect, useState } from 'react';

const API_BASE =
  (import.meta as unknown as { env?: { VITE_API_BASE_URL?: string } }).env?.VITE_API_BASE_URL ||
  'http://localhost:8000';

interface GatewayOption {
  id: string;
  provider: string;
  display_name: string;
  mode: string;
  is_default: boolean;
}

interface CheckoutData {
  short_code: string;
  scope: string;
  purpose: string;
  description: string;
  payer_name: string;
  amount_minor: number;
  currency: string;
  status: string;
  default_gateway_id: string | null;
  available_gateways: GatewayOption[];
}

export default function CheckoutView({ shortCode }: { shortCode: string }) {
  const [data, setData] = useState<CheckoutData | null>(null);
  const [selectedGw, setSelectedGw] = useState<string>('');
  const [result, setResult] = useState<string>('');
  const [error, setError] = useState<string>('');

  useEffect(() => {
    fetch(`${API_BASE}/api/v1/payments/checkout/${encodeURIComponent(shortCode)}`)
      .then(async (r) => {
        if (!r.ok) throw new Error('Payment link not found');
        return r.json();
      })
      .then((d: CheckoutData) => {
        setData(d);
        setSelectedGw(d.default_gateway_id || d.available_gateways[0]?.id || '');
      })
      .catch((e: Error) => setError(e.message));
  }, [shortCode]);

  async function handlePay() {
    if (!data) return;
    const res = await fetch(`${API_BASE}/api/v1/payments/checkout/${encodeURIComponent(shortCode)}/pay`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ gateway_config_id: selectedGw || null }),
    });
    const json = await res.json();
    if (!res.ok) {
      setError(json.detail || 'Payment initiation failed');
    } else {
      setResult(`Order ${json.provider_order_id} created via ${json.provider.toUpperCase()} (${json.mode.toUpperCase()} mode).`);
    }
  }

  return (
    <div style={{ maxWidth: 460, margin: '60px auto', padding: 24, border: '1px solid #e2e8f0', borderRadius: 16, fontFamily: 'system-ui, sans-serif' }}>
      <h2 style={{ marginTop: 0 }}>Dynamic Checkout</h2>
      {error && <div style={{ color: '#dc2626', marginBottom: 12 }}>{error}</div>}
      {data && (
        <>
          <div style={{ fontSize: 13, color: '#64748b', marginBottom: 6 }}>
            Purpose: <strong>{data.purpose}</strong> • Status: <strong>{data.status}</strong>
          </div>
          <div style={{ fontSize: 28, fontWeight: 700, marginBottom: 8 }}>
            {data.currency} {(data.amount_minor / 100).toFixed(2)}
          </div>
          <p style={{ fontSize: 14, color: '#334155', marginTop: 0 }}>{data.description}</p>

          <div style={{ fontSize: 13, fontWeight: 600, marginBottom: 8 }}>
            Select Payment Gateway (Default pre-selected, you can switch):
          </div>
          <div style={{ display: 'grid', gap: 8, marginBottom: 16 }}>
            {data.available_gateways.map((g) => (
              <label
                key={g.id}
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'space-between',
                  padding: '10px 12px',
                  borderRadius: 10,
                  border: selectedGw === g.id ? '2px solid #4f46e5' : '1px solid #cbd5e1',
                  cursor: 'pointer',
                }}
              >
                <span style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                  <input type="radio" checked={selectedGw === g.id} onChange={() => setSelectedGw(g.id)} />
                  <strong>{g.display_name}</strong> ({g.provider})
                </span>
                <span style={{ fontSize: 11, color: '#64748b' }}>
                  {g.is_default ? 'Default • ' : ''}{g.mode.toUpperCase()}
                </span>
              </label>
            ))}
          </div>

          <button
            type="button"
            onClick={() => void handlePay()}
            disabled={!selectedGw || data.status === 'paid'}
            style={{ width: '100%', padding: 12, borderRadius: 10, border: 'none', background: '#4f46e5', color: '#fff', fontWeight: 700, cursor: 'pointer' }}
          >
            {data.status === 'paid' ? 'Already Paid' : 'Proceed to Pay'}
          </button>
          {result && (
            <div style={{ marginTop: 12, padding: 10, borderRadius: 8, background: '#dcfce7', color: '#166534', fontSize: 13 }}>
              {result}
            </div>
          )}
        </>
      )}
    </div>
  );
}
