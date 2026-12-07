import { useEffect, useState } from 'react';
import { apiRequest } from './api';

interface CostSummaryPayload {
  days: number;
  total_actual_inr: number;
  total_saved_inr: number;
  total_actual_usd: number;
  total_saved_usd: number;
  fast_queries: number;
  deep_queries: number;
  fast_pct: number;
  headline: string;
}

interface InvoiceLineItem {
  code: string;
  description: string;
  quantity: number;
  amount_inr: number;
}

interface MeteredInvoiceItem {
  id: string;
  invoice_number: string;
  plan_name: string;
  included_tokens: number;
  total_tokens: number;
  overage_tokens: number;
  base_amount_inr: number;
  overage_amount_inr: number;
  tax_amount_inr: number;
  total_amount_inr: number;
  line_items: InvoiceLineItem[];
  status: string;
  payment_ref: string;
  issued_at: string;
}

interface TraceSpanItem {
  trace_id: string;
  span_id: string;
  parent_span_id: string | null;
  name: string;
  status: string;
  duration_ms: number;
  started_at: string;
  attributes?: Record<string, unknown>;
}

export default function CostSavingsPanel({ token }: { token: string }) {
  const [summary, setSummary] = useState<CostSummaryPayload | null>(null);
  const [invoices, setInvoices] = useState<MeteredInvoiceItem[]>([]);
  const [traces, setTraces] = useState<TraceSpanItem[]>([]);
  const [showTraces, setShowTraces] = useState(false);
  const [issuing, setIssuing] = useState(false);
  const [notice, setNotice] = useState('');

  async function loadAll() {
    if (!token) return;
    const [sum, invs] = await Promise.all([
      apiRequest<CostSummaryPayload>('/api/v1/cost-ledger/summary?days=7', {}, token).catch(() => null),
      apiRequest<MeteredInvoiceItem[]>('/api/v1/cost-ledger/invoices', {}, token).catch(() => []),
    ]);
    if (sum) setSummary(sum);
    setInvoices(invs);
  }

  async function loadTraces() {
    if (!token) return;
    const rows = await apiRequest<TraceSpanItem[]>('/api/v1/ops/traces?limit=25', {}, token).catch(() => []);
    setTraces(rows);
  }

  useEffect(() => {
    void loadAll();
  }, [token]);

  async function issueInvoice() {
    setIssuing(true);
    setNotice('');
    try {
      const inv = await apiRequest<MeteredInvoiceItem>(
        '/api/v1/cost-ledger/invoices',
        { method: 'POST', body: JSON.stringify({ days: 30, tax_rate_pct: 18 }) },
        token,
      );
      setNotice(`Issued ${inv.invoice_number} (₹${inv.total_amount_inr.toFixed(2)})`);
      await loadAll();
    } catch (err) {
      setNotice(err instanceof Error ? err.message : 'Failed to issue invoice');
    } finally {
      setIssuing(false);
    }
  }

  async function markPaid(invoiceId: string) {
    try {
      const updated = await apiRequest<MeteredInvoiceItem>(
        `/api/v1/cost-ledger/invoices/${invoiceId}/mark-paid`,
        { method: 'POST', body: JSON.stringify({}) },
        token,
      );
      setNotice(`Marked ${updated.invoice_number} as PAID`);
      await loadAll();
    } catch (err) {
      setNotice(err instanceof Error ? err.message : 'Failed to mark paid');
    }
  }

  if (!summary) return null;

  const total = summary.fast_queries + summary.deep_queries;

  return (
    <div style={{ display: 'grid', gap: 12 }}>
      <div className="card" style={{ display: 'grid', gap: 10 }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 8 }}>
          <div>
            <h3 style={{ margin: 0, fontSize: 15 }}>Real-Time Model Cost Ledger &amp; Dual-Tier Savings (7 Days)</h3>
            <div style={{ fontSize: 12.5, color: '#047857', fontWeight: 600, marginTop: 2 }}>{summary.headline}</div>
          </div>
          <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
            <span className="badge badge-ok">INR / USD Live Ledger</span>
            <button
              type="button"
              className="btn btn-primary"
              style={{ fontSize: 12, padding: '5px 10px' }}
              disabled={issuing}
              onClick={() => void issueInvoice()}
            >
              {issuing ? 'Issuing...' : 'Issue Metered Invoice'}
            </button>
            <button
              type="button"
              className="btn"
              style={{ fontSize: 12, padding: '5px 10px' }}
              onClick={() => {
                const next = !showTraces;
                setShowTraces(next);
                if (next) void loadTraces();
              }}
            >
              {showTraces ? 'Hide OTel Traces' : 'Inspect OTel Traces'}
            </button>
          </div>
        </div>

        {notice && (
          <div style={{ padding: '6px 10px', borderRadius: 6, background: '#ecfdf5', color: '#065f46', fontSize: 12 }}>
            {notice}
          </div>
        )}

        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(4, 1fr)', gap: 10 }}>
          <div style={{ background: '#f0fdf4', border: '1px solid #bbf7d0', borderRadius: 8, padding: 10 }}>
            <div style={{ fontSize: 11, color: '#166534', fontWeight: 700 }}>SAVED (FAST TIER)</div>
            <div style={{ fontSize: 18, fontWeight: 800, color: '#15803d' }}>₹{summary.total_saved_inr.toFixed(2)}</div>
            <div style={{ fontSize: 11, color: '#64748b' }}>${summary.total_saved_usd.toFixed(4)} USD</div>
          </div>
          <div style={{ background: '#f8fafc', border: '1px solid #e2e8f0', borderRadius: 8, padding: 10 }}>
            <div style={{ fontSize: 11, color: '#475569', fontWeight: 700 }}>ACTUAL SPEND</div>
            <div style={{ fontSize: 18, fontWeight: 800 }}>₹{summary.total_actual_inr.toFixed(2)}</div>
            <div style={{ fontSize: 11, color: '#64748b' }}>${summary.total_actual_usd.toFixed(4)} USD</div>
          </div>
          <div style={{ background: '#eef2ff', border: '1px solid #c7d2fe', borderRadius: 8, padding: 10 }}>
            <div style={{ fontSize: 11, color: '#3730a3', fontWeight: 700 }}>FAST QUERIES</div>
            <div style={{ fontSize: 18, fontWeight: 800, color: '#4338ca' }}>{summary.fast_queries}</div>
            <div style={{ fontSize: 11, color: '#64748b' }}>{summary.fast_pct}% of {total} total</div>
          </div>
          <div style={{ background: '#fffbeb', border: '1px solid #fde68a', borderRadius: 8, padding: 10 }}>
            <div style={{ fontSize: 11, color: '#92400e', fontWeight: 700 }}>DEEP QUERIES</div>
            <div style={{ fontSize: 18, fontWeight: 800, color: '#b45309' }}>{summary.deep_queries}</div>
            <div style={{ fontSize: 11, color: '#64748b' }}>Reasoning &amp; tool chains</div>
          </div>
        </div>

        {invoices.length > 0 && (
          <div style={{ marginTop: 4 }}>
            <div style={{ fontSize: 12, fontWeight: 700, marginBottom: 6 }}>Metered Subscription Invoices ({invoices.length})</div>
            <table className="data-table">
              <thead>
                <tr><th>Invoice #</th><th>Plan</th><th>Tokens (Overage)</th><th>Total (incl. GST)</th><th>Status</th><th>Action</th></tr>
              </thead>
              <tbody>
                {invoices.slice(0, 6).map((inv) => (
                  <tr key={inv.id}>
                    <td><code>{inv.invoice_number}</code></td>
                    <td>{inv.plan_name}</td>
                    <td>{inv.total_tokens.toLocaleString()} ({inv.overage_tokens.toLocaleString()})</td>
                    <td><strong>₹{inv.total_amount_inr.toFixed(2)}</strong></td>
                    <td><span className={`badge ${inv.status === 'paid' ? 'badge-ok' : 'badge-warn'}`}>{inv.status}</span></td>
                    <td>
                      {inv.status !== 'paid' ? (
                        <button type="button" className="btn" style={{ fontSize: 11, padding: '3px 8px' }} onClick={() => void markPaid(inv.id)}>
                          Mark Paid
                        </button>
                      ) : (
                        <span style={{ fontSize: 11, color: '#047857' }}>Ref: {inv.payment_ref}</span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {showTraces && (
        <div className="card" style={{ display: 'grid', gap: 8 }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
            <strong style={{ fontSize: 13 }}>Distributed OpenTelemetry Spans (W3C TraceContext)</strong>
            <button type="button" className="btn" style={{ fontSize: 11, padding: '3px 9px' }} onClick={() => void loadTraces()}>
              Refresh Traces
            </button>
          </div>
          {traces.length === 0 ? (
            <div style={{ fontSize: 12, color: '#64748b' }}>No recent spans captured for this tenant yet.</div>
          ) : (
            <table className="data-table">
              <thead>
                <tr><th>Span</th><th>Trace ID</th><th>Parent</th><th>Duration</th><th>Status</th></tr>
              </thead>
              <tbody>
                {traces.map((sp) => (
                  <tr key={sp.span_id}>
                    <td><code>{sp.name}</code></td>
                    <td><code>{sp.trace_id.slice(0, 12)}…</code></td>
                    <td><code>{sp.parent_span_id || 'root'}</code></td>
                    <td>{sp.duration_ms} ms</td>
                    <td><span className={`badge ${sp.status === 'ok' ? 'badge-ok' : 'badge-warn'}`}>{sp.status}</span></td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      )}
    </div>
  );
}
