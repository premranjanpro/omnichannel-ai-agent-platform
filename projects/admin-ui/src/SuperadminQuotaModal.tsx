import { FormEvent, useEffect, useState } from 'react';
import { apiRequest } from './api';
import Modal from './Modal';

export interface QuotaFeatures {
  allow_public_chat: boolean;
  allow_whatsapp: boolean;
  allow_voice: boolean;
  allow_custom_plugins: boolean;
  require_human_approval_for_email: boolean;
}

const DEFAULT_FEATURES: QuotaFeatures = {
  allow_public_chat: true,
  allow_whatsapp: true,
  allow_voice: true,
  allow_custom_plugins: true,
  require_human_approval_for_email: false,
};

interface QuotaUsagePayload {
  tenant: { id: string; name: string; slug: string; status: string };
  quota: {
    plan: string;
    is_unlimited: boolean;
    monthly_token_limit: number;
    daily_token_limit: number;
    voice_minutes_limit: number;
    api_rpm_limit: number;
    max_agents: number;
    max_knowledge_bases: number;
    features: QuotaFeatures;
    admin_notes: string;
    is_using_default: boolean;
  };
  usage: {
    tokens_used_month: number;
    tokens_remaining_month: number | null;
    tokens_used_today: number;
    tokens_remaining_today: number | null;
    voice_minutes_used: number;
    voice_minutes_remaining: number | null;
    agents_count: number;
    knowledge_bases_count: number;
    messages_today: number;
    requests_today: number;
    requests_month: number;
  };
  daily_breakdown: { date: string; tokens: number; messages: number; requests: number }[];
}

export function DefaultQuotaModal({
  open,
  onClose,
  token,
  onSaved,
}: {
  open: boolean;
  onClose: () => void;
  token: string;
  onSaved: (msg: string) => void;
}) {
  const [plan, setPlan] = useState('pro');
  const [isUnlimited, setIsUnlimited] = useState(false);
  const [monthlyTokens, setMonthlyTokens] = useState(500000);
  const [dailyTokens, setDailyTokens] = useState(25000);
  const [voiceMins, setVoiceMins] = useState(300);
  const [rpm, setRpm] = useState(120);
  const [maxAgents, setMaxAgents] = useState(10);
  const [maxKbs, setMaxKbs] = useState(20);
  const [features, setFeatures] = useState<QuotaFeatures>(DEFAULT_FEATURES);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    if (!open || !token) return;
    apiRequest<{
      plan: string;
      is_unlimited: boolean;
      monthly_token_limit: number;
      daily_token_limit: number;
      voice_minutes_limit: number;
      api_rpm_limit: number;
      max_agents: number;
      max_knowledge_bases: number;
      features: QuotaFeatures;
    }>('/api/v1/admin/default-quota', {}, token)
      .then((d) => {
        setPlan(d.plan);
        setIsUnlimited(d.is_unlimited);
        setMonthlyTokens(d.monthly_token_limit);
        setDailyTokens(d.daily_token_limit);
        setVoiceMins(d.voice_minutes_limit);
        setRpm(d.api_rpm_limit);
        setMaxAgents(d.max_agents);
        setMaxKbs(d.max_knowledge_bases);
        setFeatures({ ...DEFAULT_FEATURES, ...(d.features || {}) });
      })
      .catch(() => {});
  }, [open, token]);

  async function handleSave(e: FormEvent) {
    e.preventDefault();
    setSaving(true);
    try {
      await apiRequest(
        '/api/v1/admin/default-quota',
        {
          method: 'PUT',
          body: JSON.stringify({
            plan,
            is_unlimited: isUnlimited,
            monthly_token_limit: monthlyTokens,
            daily_token_limit: dailyTokens,
            voice_minutes_limit: voiceMins,
            api_rpm_limit: rpm,
            max_agents: maxAgents,
            max_knowledge_bases: maxKbs,
            features,
          }),
        },
        token
      );
      onSaved('Saved Platform Default Quota & Controls for all new tenants.');
      onClose();
    } finally {
      setSaving(false);
    }
  }

  return (
    <Modal title="Platform Default Quota & Controls Template" open={open} onClose={onClose}>
      <form onSubmit={handleSave} style={{ display: 'grid', gap: 12 }}>
        <div style={{ fontSize: 12, color: '#64748b' }}>
          New tenants automatically inherit this quota &amp; feature policy. You can also reset any tenant to this default.
        </div>
        <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10 }}>
          <div>
            <label style={{ fontSize: 12, fontWeight: 600 }}>Default Plan</label>
            <select value={plan} onChange={(e) => setPlan(e.target.value)} style={{ width: '100%' }}>
              <option value="free">free</option>
              <option value="pro">pro</option>
              <option value="enterprise">enterprise</option>
              <option value="custom">custom</option>
            </select>
          </div>
          <label style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 13, fontWeight: 600, paddingTop: 18 }}>
            <input type="checkbox" checked={isUnlimited} onChange={(e) => setIsUnlimited(e.target.checked)} />
            Unlimited Tokens &amp; Voice
          </label>
          <div>
            <label style={{ fontSize: 12, fontWeight: 600 }}>Monthly Token Limit</label>
            <input type="number" value={monthlyTokens} onChange={(e) => setMonthlyTokens(Number(e.target.value))} disabled={isUnlimited} style={{ width: '100%' }} />
          </div>
          <div>
            <label style={{ fontSize: 12, fontWeight: 600 }}>Daily Token Limit</label>
            <input type="number" value={dailyTokens} onChange={(e) => setDailyTokens(Number(e.target.value))} disabled={isUnlimited} style={{ width: '100%' }} />
          </div>
          <div>
            <label style={{ fontSize: 12, fontWeight: 600 }}>Voice Minutes / Month</label>
            <input type="number" value={voiceMins} onChange={(e) => setVoiceMins(Number(e.target.value))} disabled={isUnlimited} style={{ width: '100%' }} />
          </div>
          <div>
            <label style={{ fontSize: 12, fontWeight: 600 }}>API Rate Limit (RPM)</label>
            <input type="number" value={rpm} onChange={(e) => setRpm(Number(e.target.value))} style={{ width: '100%' }} />
          </div>
          <div>
            <label style={{ fontSize: 12, fontWeight: 600 }}>Max AI Agents</label>
            <input type="number" value={maxAgents} onChange={(e) => setMaxAgents(Number(e.target.value))} style={{ width: '100%' }} />
          </div>
          <div>
            <label style={{ fontSize: 12, fontWeight: 600 }}>Max RAG Knowledge Groups</label>
            <input type="number" value={maxKbs} onChange={(e) => setMaxKbs(Number(e.target.value))} style={{ width: '100%' }} />
          </div>
        </div>
        <div style={{ display: 'grid', gap: 6, background: '#f8fafc', padding: 10, borderRadius: 8 }}>
          <strong style={{ fontSize: 12 }}>Default Feature Controls</strong>
          {(
            [
              ['allow_public_chat', 'Allow Public Customer Chat Widget'],
              ['allow_whatsapp', 'Allow WhatsApp Channel'],
              ['allow_voice', 'Allow Voice & LiveKit Calling'],
              ['allow_custom_plugins', 'Allow Custom OpenAPI / Plugins'],
              ['require_human_approval_for_email', 'Require Human Approval for Outbound Emails'],
            ] as [keyof QuotaFeatures, string][]
          ).map(([k, lbl]) => (
            <label key={k} style={{ display: 'flex', gap: 8, alignItems: 'center', fontSize: 12 }}>
              <input
                type="checkbox"
                checked={features[k]}
                onChange={(e) => setFeatures((prev) => ({ ...prev, [k]: e.target.checked }))}
              />
              {lbl}
            </label>
          ))}
        </div>
        <button type="submit" className="btn-primary" disabled={saving}>
          {saving ? 'Saving...' : 'Save Platform Default Quota'}
        </button>
      </form>
    </Modal>
  );
}

export function TenantQuotaModal({
  tenantId,
  tenantName,
  onClose,
  token,
  onSaved,
}: {
  tenantId: string | null;
  tenantName: string;
  onClose: () => void;
  token: string;
  onSaved: (msg: string) => void;
}) {
  const [data, setData] = useState<QuotaUsagePayload | null>(null);
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);

  const [plan, setPlan] = useState('pro');
  const [isUnlimited, setIsUnlimited] = useState(false);
  const [monthlyTokens, setMonthlyTokens] = useState(500000);
  const [dailyTokens, setDailyTokens] = useState(25000);
  const [voiceMins, setVoiceMins] = useState(300);
  const [rpm, setRpm] = useState(120);
  const [maxAgents, setMaxAgents] = useState(10);
  const [maxKbs, setMaxKbs] = useState(20);
  const [features, setFeatures] = useState<QuotaFeatures>(DEFAULT_FEATURES);
  const [adminNotes, setAdminNotes] = useState('');

  async function loadDetails(tid: string) {
    setLoading(true);
    try {
      const res = await apiRequest<QuotaUsagePayload>(`/api/v1/admin/tenants/${tid}/quota-usage`, {}, token);
      setData(res);
      setPlan(res.quota.plan);
      setIsUnlimited(res.quota.is_unlimited);
      setMonthlyTokens(res.quota.monthly_token_limit);
      setDailyTokens(res.quota.daily_token_limit);
      setVoiceMins(res.quota.voice_minutes_limit);
      setRpm(res.quota.api_rpm_limit);
      setMaxAgents(res.quota.max_agents);
      setMaxKbs(res.quota.max_knowledge_bases);
      setFeatures({ ...DEFAULT_FEATURES, ...(res.quota.features || {}) });
      setAdminNotes(res.quota.admin_notes || '');
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    if (tenantId && token) {
      void loadDetails(tenantId);
    } else {
      setData(null);
    }
  }, [tenantId, token]);

  async function saveQuota(applyDefault = false) {
    if (!tenantId) return;
    setSaving(true);
    try {
      await apiRequest(
        `/api/v1/admin/tenants/${tenantId}/quota`,
        {
          method: 'POST',
          body: JSON.stringify({
            plan,
            is_unlimited: isUnlimited,
            monthly_token_limit: monthlyTokens,
            daily_token_limit: dailyTokens,
            voice_minutes_limit: voiceMins,
            api_rpm_limit: rpm,
            max_agents: maxAgents,
            max_knowledge_bases: maxKbs,
            features,
            admin_notes: adminNotes,
            apply_default: applyDefault,
          }),
        },
        token
      );
      onSaved(
        applyDefault
          ? `Reset ${tenantName} to Platform Default Quota.`
          : `Updated Quota, Limits & Controls for ${tenantName}.`
      );
      onClose();
    } finally {
      setSaving(false);
    }
  }

  return (
    <Modal title={`Quota, Usage & Controls — ${tenantName}`} open={Boolean(tenantId)} onClose={onClose}>
      {loading || !data ? (
        <div style={{ padding: 20, fontSize: 13, color: '#64748b' }}>Loading live quota &amp; usage...</div>
      ) : (
        <div style={{ display: 'grid', gap: 14, maxHeight: '75vh', overflowY: 'auto', paddingRight: 4 }}>
          {/* Live Usage vs Limit Cards */}
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(2, 1fr)', gap: 10 }}>
            <div style={{ background: '#f8fafc', border: '1px solid #e2e8f0', borderRadius: 10, padding: 10 }}>
              <div style={{ fontSize: 11, color: '#64748b', fontWeight: 700 }}>TODAY (DAY-WISE USAGE)</div>
              <div style={{ fontSize: 18, fontWeight: 800, marginTop: 4 }}>
                {data.usage.tokens_used_today.toLocaleString()} tokens used
              </div>
              <div style={{ fontSize: 12, color: '#475569', marginTop: 2 }}>
                {data.quota.is_unlimited ? (
                  <span style={{ color: '#047857', fontWeight: 700 }}>Unlimited (tracked: {data.usage.tokens_used_today.toLocaleString()})</span>
                ) : (
                  <>Remaining today: <strong>{(data.usage.tokens_remaining_today ?? 0).toLocaleString()}</strong> / {data.quota.daily_token_limit.toLocaleString()}</>
                )}
              </div>
              <div style={{ fontSize: 11, color: '#64748b', marginTop: 4 }}>
                {data.usage.messages_today} msgs • {data.usage.requests_today} API reqs today
              </div>
            </div>

            <div style={{ background: '#f8fafc', border: '1px solid #e2e8f0', borderRadius: 10, padding: 10 }}>
              <div style={{ fontSize: 11, color: '#64748b', fontWeight: 700 }}>THIS MONTH (MONTHLY USAGE)</div>
              <div style={{ fontSize: 18, fontWeight: 800, marginTop: 4 }}>
                {data.usage.tokens_used_month.toLocaleString()} tokens used
              </div>
              <div style={{ fontSize: 12, color: '#475569', marginTop: 2 }}>
                {data.quota.is_unlimited ? (
                  <span style={{ color: '#047857', fontWeight: 700 }}>Unlimited (tracked: {data.usage.tokens_used_month.toLocaleString()})</span>
                ) : (
                  <>Remaining month: <strong>{(data.usage.tokens_remaining_month ?? 0).toLocaleString()}</strong> / {data.quota.monthly_token_limit.toLocaleString()}</>
                )}
              </div>
              <div style={{ fontSize: 11, color: '#64748b', marginTop: 4 }}>
                Voice: {data.usage.voice_minutes_used}m used • Agents: {data.usage.agents_count}/{data.quota.max_agents} • RAG: {data.usage.knowledge_bases_count}/{data.quota.max_knowledge_bases}
              </div>
            </div>
          </div>

          {/* 7-Day Day-Wise Breakdown */}
          <div style={{ border: '1px solid #e2e8f0', borderRadius: 10, overflow: 'hidden' }}>
            <div style={{ background: '#f1f5f9', padding: '6px 10px', fontSize: 12, fontWeight: 700 }}>
              Last 7 Days Usage Breakdown
            </div>
            <table className="data-table" style={{ fontSize: 12 }}>
              <thead>
                <tr><th>Date</th><th>Tokens Used</th><th>Messages</th><th>API Requests</th></tr>
              </thead>
              <tbody>
                {data.daily_breakdown.map((d) => (
                  <tr key={d.date}>
                    <td><code>{d.date}</code></td>
                    <td><strong>{d.tokens.toLocaleString()}</strong></td>
                    <td>{d.messages}</td>
                    <td>{d.requests}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          {/* Editable Quota & Controls */}
          <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10 }}>
            <div>
              <label style={{ fontSize: 12, fontWeight: 600 }}>Plan</label>
              <select value={plan} onChange={(e) => setPlan(e.target.value)} style={{ width: '100%' }}>
                <option value="free">free</option>
                <option value="pro">pro</option>
                <option value="enterprise">enterprise</option>
                <option value="custom">custom</option>
              </select>
            </div>
            <label style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 13, fontWeight: 600, paddingTop: 18 }}>
              <input type="checkbox" checked={isUnlimited} onChange={(e) => setIsUnlimited(e.target.checked)} />
              Unlimited Usage (No Cap)
            </label>
            <div>
              <label style={{ fontSize: 12, fontWeight: 600 }}>Monthly Token Limit</label>
              <input type="number" value={monthlyTokens} onChange={(e) => setMonthlyTokens(Number(e.target.value))} disabled={isUnlimited} style={{ width: '100%' }} />
            </div>
            <div>
              <label style={{ fontSize: 12, fontWeight: 600 }}>Daily Token Limit</label>
              <input type="number" value={dailyTokens} onChange={(e) => setDailyTokens(Number(e.target.value))} disabled={isUnlimited} style={{ width: '100%' }} />
            </div>
            <div>
              <label style={{ fontSize: 12, fontWeight: 600 }}>Voice Minutes Limit</label>
              <input type="number" value={voiceMins} onChange={(e) => setVoiceMins(Number(e.target.value))} disabled={isUnlimited} style={{ width: '100%' }} />
            </div>
            <div>
              <label style={{ fontSize: 12, fontWeight: 600 }}>API Rate Limit (RPM)</label>
              <input type="number" value={rpm} onChange={(e) => setRpm(Number(e.target.value))} style={{ width: '100%' }} />
            </div>
            <div>
              <label style={{ fontSize: 12, fontWeight: 600 }}>Max Agents</label>
              <input type="number" value={maxAgents} onChange={(e) => setMaxAgents(Number(e.target.value))} style={{ width: '100%' }} />
            </div>
            <div>
              <label style={{ fontSize: 12, fontWeight: 600 }}>Max RAG Knowledge Groups</label>
              <input type="number" value={maxKbs} onChange={(e) => setMaxKbs(Number(e.target.value))} style={{ width: '100%' }} />
            </div>
          </div>

          {/* Tenant Feature & Channel Controls */}
          <div style={{ display: 'grid', gap: 6, background: '#f8fafc', padding: 10, borderRadius: 8 }}>
            <strong style={{ fontSize: 12 }}>Tenant Feature &amp; Channel Controls</strong>
            {(
              [
                ['allow_public_chat', 'Allow Public Customer Chat Widget'],
                ['allow_whatsapp', 'Allow WhatsApp Channel'],
                ['allow_voice', 'Allow Voice & LiveKit Calling'],
                ['allow_custom_plugins', 'Allow Custom OpenAPI / Plugins'],
                ['require_human_approval_for_email', 'Require Human Approval for Outbound Emails'],
              ] as [keyof QuotaFeatures, string][]
            ).map(([k, lbl]) => (
              <label key={k} style={{ display: 'flex', gap: 8, alignItems: 'center', fontSize: 12 }}>
                <input
                  type="checkbox"
                  checked={features[k]}
                  onChange={(e) => setFeatures((prev) => ({ ...prev, [k]: e.target.checked }))}
                />
                {lbl}
              </label>
            ))}
          </div>

          <div>
            <label style={{ fontSize: 12, fontWeight: 600 }}>Superadmin Notes</label>
            <input
              value={adminNotes}
              onChange={(e) => setAdminNotes(e.target.value)}
              placeholder="Internal billing / SLA / governance notes..."
              style={{ width: '100%' }}
            />
          </div>

          <div style={{ display: 'flex', gap: 8, justifyContent: 'flex-end' }}>
            <button type="button" onClick={() => void saveQuota(true)} disabled={saving}>
              Reset to Platform Default
            </button>
            <button type="button" className="btn-primary" onClick={() => void saveQuota(false)} disabled={saving}>
              {saving ? 'Saving...' : 'Save Quota & Controls'}
            </button>
          </div>
        </div>
      )}
    </Modal>
  );
}
