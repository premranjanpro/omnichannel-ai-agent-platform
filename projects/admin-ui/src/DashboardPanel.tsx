import { useCallback, useEffect, useState } from 'react';
import { apiRequest } from './api';
import CostSavingsPanel from './CostSavingsPanel';
import FeedbackAnalyticsCard from './FeedbackAnalyticsCard';
import IncidentCenterCard from './IncidentCenterCard';
import RichChatBlocks from './RichChatBlocks';

interface AnalyticsData {
  tenant_name: string;
  tenant_slug: string;
  conversations: {
    total: number;
    ai_active: number;
    human_handoff: number;
    handoff_rate_pct: number;
    by_channel: Record<string, number>;
  };
  messages: {
    total: number;
    user: number;
    ai_assistant: number;
    human_agent: number;
  };
  resources: {
    agents: number;
    flows: number;
    knowledge_bases: number;
    customers: number;
  };
  quota: {
    plan: string;
    tokens_used: number;
    monthly_token_limit: number;
    voice_minutes_used: number;
    voice_minutes_limit: number;
  };
  wallets: {
    total_balance_minor: number;
    recent_credits_minor: number;
    recent_debits_minor: number;
    recent_transactions: {
      id: string;
      owner_id: string;
      entry_type: string;
      amount_minor: number;
      purpose: string;
      description: string;
      created_at: string;
    }[];
  };
}

export default function DashboardPanel({
  token,
  hasTenantContext,
  onNavigate,
}: {
  token: string;
  hasTenantContext: boolean;
  onNavigate: (tab: string) => void;
}) {
  const [data, setData] = useState<AnalyticsData | null>(null);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);

  const loadAnalytics = useCallback(async () => {
    if (!hasTenantContext) return;
    setLoading(true);
    setError('');
    try {
      const res = await apiRequest<AnalyticsData>('/api/v1/tenants/me/analytics', {}, token);
      setData(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load analytics');
    } finally {
      setLoading(false);
    }
  }, [hasTenantContext, token]);

  useEffect(() => {
    void loadAnalytics();
  }, [loadAnalytics]);

  if (!hasTenantContext) {
    return (
      <div className="card">
        <p style={{ margin: 0, color: '#64748b' }}>
          Select or switch to a tenant to view live Analytics &amp; Usage metrics.
        </p>
      </div>
    );
  }

  const tokenPct = data
    ? Math.min(100, Math.round((data.quota.tokens_used / Math.max(1, data.quota.monthly_token_limit)) * 100))
    : 0;
  const voicePct = data
    ? Math.min(100, Math.round((data.quota.voice_minutes_used / Math.max(1, data.quota.voice_minutes_limit)) * 100))
    : 0;

  return (
    <div>
      <div className="page-header">
        <div>
          <h2 className="page-title">Tenant Analytics &amp; Usage Dashboard</h2>
          <p className="page-subtitle">
            Live conversation resolution, AI vs. human handoff rate, quota consumption, and customer wallet ledger.
          </p>
        </div>
        <div style={{ display: 'flex', gap: 8 }}>
          <button className="btn" onClick={() => onNavigate('inbox')}>Live Inbox</button>
          <button className="btn" onClick={() => onNavigate('audit')}>Audit Trail</button>
          <button className="btn btn-primary" onClick={() => void loadAnalytics()} disabled={loading}>
            {loading ? 'Refreshing...' : 'Refresh Metrics'}
          </button>
        </div>
      </div>

      {error && (
        <div style={{ padding: 10, marginBottom: 14, borderRadius: 8, background: '#fef2f2', color: '#991b1b', fontSize: 13 }}>
          {error}
        </div>
      )}

      <div style={{ marginBottom: 14 }}>
        <IncidentCenterCard token={token} onNavigate={(p) => onNavigate(p as 'agents')} />
      </div>

      <FeedbackAnalyticsCard token={token} onOpenInbox={() => onNavigate('inbox')} />

      {data && (
        <>
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(210px, 1fr))', gap: 14, marginBottom: 18 }}>
            <div className="card">
              <div style={{ fontSize: 12, color: '#64748b', fontWeight: 600 }}>Active Conversations</div>
              <div style={{ fontSize: 28, fontWeight: 800, marginTop: 4 }}>{data.conversations.total}</div>
              <div style={{ fontSize: 12, color: '#16a34a', marginTop: 4 }}>
                {data.conversations.ai_active} AI Active • {data.conversations.human_handoff} Handoff
              </div>
            </div>

            <div className="card">
              <div style={{ fontSize: 12, color: '#64748b', fontWeight: 600 }}>Human Handoff Rate</div>
              <div style={{ fontSize: 28, fontWeight: 800, marginTop: 4 }}>{data.conversations.handoff_rate_pct}%</div>
              <div style={{ fontSize: 12, color: '#64748b', marginTop: 4 }}>
                {data.messages.ai_assistant} AI replies / {data.messages.user} user msgs
              </div>
            </div>

            <div className="card">
              <div style={{ fontSize: 12, color: '#64748b', fontWeight: 600 }}>Token Quota ({data.quota.plan.toUpperCase()})</div>
              <div style={{ fontSize: 22, fontWeight: 800, marginTop: 4 }}>
                {data.quota.tokens_used.toLocaleString()} / {data.quota.monthly_token_limit.toLocaleString()}
              </div>
              <div style={{ height: 6, background: '#e2e8f0', borderRadius: 999, marginTop: 8, overflow: 'hidden' }}>
                <div style={{ width: `${tokenPct}%`, height: '100%', background: tokenPct > 85 ? '#ef4444' : '#4f46e5' }} />
              </div>
            </div>

            <div className="card">
              <div style={{ fontSize: 12, color: '#64748b', fontWeight: 600 }}>Voice Minutes</div>
              <div style={{ fontSize: 22, fontWeight: 800, marginTop: 4 }}>
                {data.quota.voice_minutes_used} / {data.quota.voice_minutes_limit} min
              </div>
              <div style={{ height: 6, background: '#e2e8f0', borderRadius: 999, marginTop: 8, overflow: 'hidden' }}>
                <div style={{ width: `${voicePct}%`, height: '100%', background: '#0ea5e9' }} />
              </div>
            </div>

            <div className="card">
              <div style={{ fontSize: 12, color: '#64748b', fontWeight: 600 }}>Total Customer Wallets</div>
              <div style={{ fontSize: 26, fontWeight: 800, marginTop: 4 }}>
                ₹{(data.wallets.total_balance_minor / 100).toFixed(2)}
              </div>
              <div style={{ fontSize: 12, color: '#64748b', marginTop: 4 }}>
                {data.resources.customers} customers • {data.resources.agents} agents • {data.resources.flows} flows
              </div>
            </div>
          </div>

          <div style={{ display: 'grid', gridTemplateColumns: '1fr 2fr', gap: 16 }}>
            <div className="card">
              <h3 style={{ marginTop: 0 }}>Conversations by Channel</h3>
              {Object.keys(data.conversations.by_channel).length === 0 ? (
                <p style={{ color: '#64748b', fontSize: 13 }}>No conversations recorded yet.</p>
              ) : (
                <>
                  <RichChatBlocks
                    blocks={[
                      {
                        type: 'chart',
                        chart_type: 'bar',
                        series: Object.entries(data.conversations.by_channel).map(([ch, cnt], idx) => ({
                          label: ch,
                          value: cnt,
                          color: ['#4f46e5', '#0ea5e9', '#10b981', '#f59e0b'][idx % 4],
                        })),
                      },
                    ]}
                  />
                  <div style={{ display: 'grid', gap: 6, marginTop: 10 }}>
                    {Object.entries(data.conversations.by_channel).map(([ch, cnt]) => (
                      <div key={ch} style={{ display: 'flex', justifyContent: 'space-between', padding: '6px 10px', background: '#f8fafc', borderRadius: 8 }}>
                        <span style={{ fontWeight: 600, textTransform: 'capitalize' }}>{ch}</span>
                        <span className="badge">{cnt}</span>
                      </div>
                    ))}
                  </div>
                </>
              )}
              <div style={{ marginTop: 14, fontSize: 12, color: '#64748b' }}>
                RAG Knowledge Groups: <strong>{data.resources.knowledge_bases}</strong>
              </div>
            </div>

            <div className="card">
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 10 }}>
                <h3 style={{ margin: 0 }}>Recent Wallet Transactions</h3>
                <button className="btn" onClick={() => onNavigate('customers')}>Manage Wallets</button>
              </div>
              <table className="data-table" style={{ width: '100%', borderCollapse: 'collapse' }}>
                <thead>
                  <tr>
                    <th>Customer / Owner</th>
                    <th>Type</th>
                    <th>Amount</th>
                    <th>Purpose</th>
                    <th>Description</th>
                  </tr>
                </thead>
                <tbody>
                  {data.wallets.recent_transactions.map((tx) => (
                    <tr key={tx.id}>
                      <td><code>{tx.owner_id}</code></td>
                      <td>
                        <span className={`badge ${tx.entry_type === 'credit' ? 'badge-success' : 'badge-warn'}`}>
                          {tx.entry_type}
                        </span>
                      </td>
                      <td><strong>₹{(tx.amount_minor / 100).toFixed(2)}</strong></td>
                      <td>{tx.purpose}</td>
                      <td style={{ fontSize: 12, color: '#475569' }}>{tx.description}</td>
                    </tr>
                  ))}
                  {data.wallets.recent_transactions.length === 0 && (
                    <tr>
                      <td colSpan={5} style={{ textAlign: 'center', color: '#64748b', padding: 16 }}>
                        No wallet transactions yet.
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          </div>

          <CostSavingsPanel token={token} />
        </>
      )}
    </div>
  );
}
