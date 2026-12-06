import { useCallback, useEffect, useState } from 'react';
import { apiRequest } from './api';

interface AdminAgentTpl {
  id: string;
  name: string;
  industry: string;
  system_prompt: string;
  template_public: boolean;
  status: string;
}

interface AdminFlowTpl {
  id: string;
  name: string;
  description: string;
  industry: string;
  template_public: boolean;
  is_active: boolean;
}

interface AdminKbTpl {
  id: string;
  name: string;
  description: string;
  industry: string;
  audience_role: string;
  template_public: boolean;
}

export default function SuperadminTemplatesPanel({
  token,
  onNotice,
}: {
  token: string;
  onNotice: (msg: string) => void;
}) {
  const [subTab, setSubTab] = useState<'agents' | 'flows' | 'rag'>('agents');
  const [industryFilter, setIndustryFilter] = useState('ALL');
  const [agentTpls, setAgentTpls] = useState<AdminAgentTpl[]>([]);
  const [flowTpls, setFlowTpls] = useState<AdminFlowTpl[]>([]);
  const [kbTpls, setKbTpls] = useState<AdminKbTpl[]>([]);

  const loadAll = useCallback(async () => {
    const [ags, fls, kbs] = await Promise.all([
      apiRequest<AdminAgentTpl[]>('/api/v1/agents/admin/global-templates', {}, token).catch(() => []),
      apiRequest<AdminFlowTpl[]>('/api/v1/flows/admin/global-templates', {}, token).catch(() => []),
      apiRequest<AdminKbTpl[]>('/api/v1/knowledge-bases/admin/global-templates', {}, token).catch(() => []),
    ]);
    setAgentTpls(ags);
    setFlowTpls(fls);
    setKbTpls(kbs);
  }, [token]);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  const industries = Array.from(
    new Set([
      ...agentTpls.map((a) => a.industry),
      ...flowTpls.map((f) => f.industry),
      ...kbTpls.map((k) => k.industry),
    ])
  ).sort();

  const filterByInd = <T extends { industry: string }>(items: T[]) =>
    industryFilter === 'ALL' ? items : items.filter((i) => i.industry === industryFilter);

  return (
    <div className="card" style={{ display: 'grid', gap: 12, marginTop: 16 }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 8 }}>
        <div>
          <h3 style={{ margin: 0, fontSize: 16 }}>Superadmin Global Templates Manager (10 Industries)</h3>
          <div style={{ fontSize: 12, color: '#64748b' }}>
            Control which Agent, Flow, and RAG Knowledge templates are Public or Active for tenants.
          </div>
        </div>
        <select value={industryFilter} onChange={(e) => setIndustryFilter(e.target.value)} style={{ fontSize: 12, padding: '5px 10px' }}>
          <option value="ALL">All Industries</option>
          {industries.map((ind) => (
            <option key={ind} value={ind}>{ind}</option>
          ))}
        </select>
      </div>

      <div style={{ display: 'flex', gap: 8 }}>
        <button type="button" className={`btn ${subTab === 'agents' ? 'btn-primary' : ''}`} onClick={() => setSubTab('agents')}>
          Agent Templates ({agentTpls.length})
        </button>
        <button type="button" className={`btn ${subTab === 'flows' ? 'btn-primary' : ''}`} onClick={() => setSubTab('flows')}>
          Flow Templates ({flowTpls.length})
        </button>
        <button type="button" className={`btn ${subTab === 'rag' ? 'btn-primary' : ''}`} onClick={() => setSubTab('rag')}>
          RAG KB Templates ({kbTpls.length})
        </button>
      </div>

      {subTab === 'agents' && (
        <table className="data-table">
          <thead>
            <tr><th>Industry</th><th>Template Name</th><th>Status</th><th>Visibility</th><th style={{ textAlign: 'right' }}>Controls</th></tr>
          </thead>
          <tbody>
            {filterByInd(agentTpls).map((a) => (
              <tr key={a.id}>
                <td><span className="badge">{a.industry}</span></td>
                <td><strong>{a.name}</strong></td>
                <td><span className={`badge ${a.status === 'active' ? 'badge-ok' : 'badge-warn'}`}>{a.status}</span></td>
                <td><span className={`badge ${a.template_public ? 'badge-ok' : ''}`}>{a.template_public ? 'Public' : 'Private'}</span></td>
                <td style={{ textAlign: 'right', display: 'flex', gap: 6, justifyContent: 'flex-end' }}>
                  <button
                    type="button"
                    className="btn"
                    style={{ fontSize: 11.5, padding: '4px 8px' }}
                    onClick={async () => {
                      await apiRequest(`/api/v1/agents/admin/global-templates/${a.id}`, {
                        method: 'PATCH',
                        body: JSON.stringify({ template_public: !a.template_public }),
                      }, token);
                      onNotice(`Updated visibility for ${a.name}`);
                      await loadAll();
                    }}
                  >
                    {a.template_public ? 'Make Private' : 'Make Public'}
                  </button>
                  <button
                    type="button"
                    className="btn"
                    style={{ fontSize: 11.5, padding: '4px 8px' }}
                    onClick={async () => {
                      const nextStatus = a.status === 'active' ? 'paused' : 'active';
                      await apiRequest(`/api/v1/agents/admin/global-templates/${a.id}`, {
                        method: 'PATCH',
                        body: JSON.stringify({ status: nextStatus }),
                      }, token);
                      onNotice(`Set ${a.name} to ${nextStatus}`);
                      await loadAll();
                    }}
                  >
                    {a.status === 'active' ? 'Deactivate' : 'Activate'}
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}

      {subTab === 'flows' && (
        <table className="data-table">
          <thead>
            <tr><th>Industry</th><th>Flow Name</th><th>Status</th><th>Visibility</th><th style={{ textAlign: 'right' }}>Controls</th></tr>
          </thead>
          <tbody>
            {filterByInd(flowTpls).map((f) => (
              <tr key={f.id}>
                <td><span className="badge">{f.industry}</span></td>
                <td><strong>{f.name}</strong></td>
                <td><span className={`badge ${f.is_active ? 'badge-ok' : 'badge-warn'}`}>{f.is_active ? 'active' : 'paused'}</span></td>
                <td><span className={`badge ${f.template_public ? 'badge-ok' : ''}`}>{f.template_public ? 'Public' : 'Private'}</span></td>
                <td style={{ textAlign: 'right', display: 'flex', gap: 6, justifyContent: 'flex-end' }}>
                  <button
                    type="button"
                    className="btn"
                    style={{ fontSize: 11.5, padding: '4px 8px' }}
                    onClick={async () => {
                      await apiRequest(`/api/v1/flows/admin/global-templates/${f.id}?template_public=${!f.template_public}`, { method: 'PATCH' }, token);
                      await loadAll();
                    }}
                  >
                    {f.template_public ? 'Make Private' : 'Make Public'}
                  </button>
                  <button
                    type="button"
                    className="btn"
                    style={{ fontSize: 11.5, padding: '4px 8px' }}
                    onClick={async () => {
                      await apiRequest(`/api/v1/flows/admin/global-templates/${f.id}?is_active=${!f.is_active}`, { method: 'PATCH' }, token);
                      await loadAll();
                    }}
                  >
                    {f.is_active ? 'Deactivate' : 'Activate'}
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}

      {subTab === 'rag' && (
        <table className="data-table">
          <thead>
            <tr><th>Industry</th><th>Knowledge Base</th><th>Role</th><th>Visibility</th><th style={{ textAlign: 'right' }}>Controls</th></tr>
          </thead>
          <tbody>
            {filterByInd(kbTpls).map((k) => (
              <tr key={k.id}>
                <td><span className="badge">{k.industry}</span></td>
                <td><strong>{k.name}</strong></td>
                <td><span className="badge">{k.audience_role}</span></td>
                <td><span className={`badge ${k.template_public ? 'badge-ok' : ''}`}>{k.template_public ? 'Public' : 'Private'}</span></td>
                <td style={{ textAlign: 'right' }}>
                  <button
                    type="button"
                    className="btn"
                    style={{ fontSize: 11.5, padding: '4px 8px' }}
                    onClick={async () => {
                      await apiRequest(`/api/v1/knowledge-bases/admin/global-templates/${k.id}?template_public=${!k.template_public}`, { method: 'PATCH' }, token);
                      await loadAll();
                    }}
                  >
                    {k.template_public ? 'Make Private' : 'Make Public'}
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}
