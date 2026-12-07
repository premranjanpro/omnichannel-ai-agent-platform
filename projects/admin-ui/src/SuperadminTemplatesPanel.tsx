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

interface AdminRoleTpl {
  id: string;
  role_key: string;
  display_name: string;
  role_scope: string;
  industry: string;
  description: string;
  is_default_public: boolean;
  is_active: boolean;
  template_public: boolean;
  limits?: Record<string, unknown>;
}

export default function SuperadminTemplatesPanel({
  token,
  onNotice,
}: {
  token: string;
  onNotice: (msg: string) => void;
}) {
  const [subTab, setSubTab] = useState<'agents' | 'flows' | 'rag' | 'roles'>('agents');
  const [industryFilter, setIndustryFilter] = useState('ALL');
  const [roleScopeFilter, setRoleScopeFilter] = useState<'ALL' | 'staff' | 'audience'>('ALL');
  const [agentTpls, setAgentTpls] = useState<AdminAgentTpl[]>([]);
  const [flowTpls, setFlowTpls] = useState<AdminFlowTpl[]>([]);
  const [kbTpls, setKbTpls] = useState<AdminKbTpl[]>([]);
  const [roleTpls, setRoleTpls] = useState<AdminRoleTpl[]>([]);
  const [newRoleKey, setNewRoleKey] = useState('');
  const [newRoleName, setNewRoleName] = useState('');
  const [newRoleInd, setNewRoleInd] = useState('general');
  const [newRoleScope, setNewRoleScope] = useState<'audience' | 'staff'>('audience');
  const [newRolePublic, setNewRolePublic] = useState(true);

  const loadAll = useCallback(async () => {
    const [ags, fls, kbs, rls] = await Promise.all([
      apiRequest<AdminAgentTpl[]>('/api/v1/agents/admin/global-templates', {}, token).catch(() => []),
      apiRequest<AdminFlowTpl[]>('/api/v1/flows/admin/global-templates', {}, token).catch(() => []),
      apiRequest<AdminKbTpl[]>('/api/v1/knowledge-bases/admin/global-templates', {}, token).catch(() => []),
      apiRequest<AdminRoleTpl[]>('/api/v1/roles/admin/global-templates', {}, token).catch(() => []),
    ]);
    setAgentTpls(ags);
    setFlowTpls(fls);
    setKbTpls(kbs);
    setRoleTpls(rls);
  }, [token]);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  const industries = Array.from(
    new Set([
      ...agentTpls.map((a) => a.industry),
      ...flowTpls.map((f) => f.industry),
      ...kbTpls.map((k) => k.industry),
      ...roleTpls.map((r) => r.industry),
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
        <button type="button" className={`btn ${subTab === 'roles' ? 'btn-primary' : ''}`} onClick={() => setSubTab('roles')}>
          Role Templates ({roleTpls.length})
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

      {subTab === 'roles' && (
        <div style={{ display: 'grid', gap: 12 }}>
          <div style={{ fontSize: 12, color: '#475569', background: '#f8fafc', padding: 10, borderRadius: 8, border: '1px solid #e2e8f0' }}>
            <strong>Visibility Rule:</strong> <code>Public</code> means <em>Admin-level Public</em> (visible in Tenant Admin role libraries and eligible for automatic industry seeding). <code>Private</code> hides the role template from all tenant admins.
          </div>
          <form
            onSubmit={async (e) => {
              e.preventDefault();
              if (!newRoleKey.trim() || !newRoleName.trim()) return;
              await apiRequest(
                '/api/v1/roles/admin/global-templates',
                {
                  method: 'POST',
                  body: JSON.stringify({
                    role_key: newRoleKey.trim().toLowerCase().replace(/[^a-z0-9_]/g, '_'),
                    display_name: newRoleName.trim(),
                    industry: newRoleInd,
                    role_scope: newRoleScope,
                    template_public: newRolePublic,
                  }),
                },
                token,
              );
              setNewRoleKey('');
              setNewRoleName('');
              onNotice('Global role template created!');
              await loadAll();
            }}
            style={{ display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'center' }}
          >
            <input value={newRoleKey} onChange={(e) => setNewRoleKey(e.target.value)} placeholder="role_key (e.g. fleet_auditor)" required style={{ fontSize: 12, padding: '6px 8px' }} />
            <input value={newRoleName} onChange={(e) => setNewRoleName(e.target.value)} placeholder="Display Name" required style={{ fontSize: 12, padding: '6px 8px' }} />
            <select value={newRoleScope} onChange={(e) => setNewRoleScope(e.target.value as 'audience' | 'staff')} style={{ fontSize: 12, padding: '6px 8px' }}>
              <option value="audience">Chat / End-User Role</option>
              <option value="staff">Staff / Portal Role</option>
            </select>
            <select value={newRoleInd} onChange={(e) => setNewRoleInd(e.target.value)} style={{ fontSize: 12, padding: '6px 8px' }}>
              {['general', 'cab', 'hospital', 'school', 'hotel', 'ecommerce', 'salon', 'realestate', 'finance', 'travel', 'auto'].map((i) => (
                <option key={i} value={i}>{i}</option>
              ))}
            </select>
            <label style={{ display: 'flex', alignItems: 'center', gap: 4, fontSize: 12 }}>
              <input type="checkbox" checked={newRolePublic} onChange={(e) => setNewRolePublic(e.target.checked)} />
              Admin-Public
            </label>
            <button type="submit" className="btn btn-primary" style={{ fontSize: 12, padding: '6px 12px' }}>+ Add Global Role</button>
            <select value={roleScopeFilter} onChange={(e) => setRoleScopeFilter(e.target.value as 'ALL' | 'staff' | 'audience')} style={{ marginLeft: 'auto', fontSize: 12, padding: '5px 8px' }}>
              <option value="ALL">All Scopes</option>
              <option value="staff">Staff Roles</option>
              <option value="audience">Chat / Audience Roles</option>
            </select>
          </form>
          <table className="data-table">
            <thead>
              <tr><th>Scope</th><th>Industry</th><th>Role Key &amp; Name</th><th>Limits</th><th>Status</th><th>Tenant Visibility</th><th style={{ textAlign: 'right' }}>Controls</th></tr>
            </thead>
            <tbody>
              {filterByInd(roleTpls)
                .filter((r) => roleScopeFilter === 'ALL' || r.role_scope === roleScopeFilter)
                .map((r) => (
                  <tr key={r.id}>
                    <td><span className="badge">{r.role_scope}</span></td>
                    <td><span className="badge">{r.industry}</span></td>
                    <td>
                      <code>{r.role_key}</code> — <strong>{r.display_name}</strong>
                      {r.is_default_public && <span className="badge badge-ok" style={{ marginLeft: 6 }}>Default Chat</span>}
                      {r.description && <div style={{ fontSize: 11, color: '#64748b' }}>{r.description}</div>}
                    </td>
                    <td style={{ fontSize: 11, color: '#475569' }}>
                      RAG: {r.limits?.can_modify_rag ? 'Yes' : 'No'} | Del: {r.limits?.can_delete_records ? 'Yes' : 'No'}
                    </td>
                    <td><span className={`badge ${r.is_active ? 'badge-ok' : 'badge-warn'}`}>{r.is_active ? 'active' : 'paused'}</span></td>
                    <td><span className={`badge ${r.template_public ? 'badge-ok' : ''}`}>{r.template_public ? 'Admin-Public' : 'Private'}</span></td>
                    <td style={{ textAlign: 'right', display: 'flex', gap: 6, justifyContent: 'flex-end' }}>
                      <button
                        type="button"
                        className="btn"
                        style={{ fontSize: 11.5, padding: '4px 8px' }}
                        onClick={async () => {
                          await apiRequest(`/api/v1/roles/admin/global-templates/${r.id}`, {
                            method: 'PATCH',
                            body: JSON.stringify({ template_public: !r.template_public }),
                          }, token);
                          onNotice(`${r.display_name} is now ${!r.template_public ? 'Public to Tenant Admins' : 'Private'}`);
                          await loadAll();
                        }}
                      >
                        {r.template_public ? 'Make Private' : 'Make Public'}
                      </button>
                      <button
                        type="button"
                        className="btn"
                        style={{ fontSize: 11.5, padding: '4px 8px' }}
                        onClick={async () => {
                          await apiRequest(`/api/v1/roles/admin/global-templates/${r.id}`, {
                            method: 'PATCH',
                            body: JSON.stringify({ is_active: !r.is_active }),
                          }, token);
                          onNotice(`${r.display_name} ${!r.is_active ? 'activated' : 'deactivated'}`);
                          await loadAll();
                        }}
                      >
                        {r.is_active ? 'Deactivate' : 'Activate'}
                      </button>
                    </td>
                  </tr>
                ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
