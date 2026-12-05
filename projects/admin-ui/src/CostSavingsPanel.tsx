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

export default function CostSavingsPanel({ token }: { token: string }) {
  const [summary, setSummary] = useState<CostSummaryPayload | null>(null);

  useEffect(() => {
    if (!token) return;
    apiRequest<CostSummaryPayload>('/api/v1/cost-ledger/summary?days=7', {}, token)
      .then(setSummary)
      .catch(() => {});
  }, [token]);

  if (!summary) return null;

  const total = summary.fast_queries + summary.deep_queries;

  return (
    <div className="card" style={{ display: 'grid', gap: 10 }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 8 }}>
        <div>
          <h3 style={{ margin: 0, fontSize: 15 }}>Real-Time Model Cost Ledger &amp; Dual-Tier Savings (7 Days)</h3>
          <div style={{ fontSize: 12.5, color: '#047857', fontWeight: 600, marginTop: 2 }}>{summary.headline}</div>
        </div>
        <span className="badge badge-ok">INR / USD Live Ledger</span>
      </div>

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
    </div>
  );
}
