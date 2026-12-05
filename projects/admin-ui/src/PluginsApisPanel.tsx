import { FormEvent, useMemo, useState } from 'react';
import Modal from './Modal';

export interface ApiToolItem {
  id: string;
  name: string;
  http_method: string;
  path: string;
  status: string;
  audience_role?: string;
}

export interface MarketplacePluginItem {
  plugin_id: string;
  name: string;
  category: string;
  description: string;
  credential_fields: string[];
}

export default function PluginsApisPanel({
  tools,
  marketplace,
  oaName,
  setOaName,
  oaBaseUrl,
  setOaBaseUrl,
  oaSpecText,
  setOaSpecText,
  onImportOpenApi,
  onApproveTool,
  onOpenEventsModal,
  onConnectGoogle,
  installPluginId,
  setInstallPluginId,
  pluginCredsJson,
  setPluginCredsJson,
  onInstallPlugin,
}: {
  tools: ApiToolItem[];
  marketplace: MarketplacePluginItem[];
  oaName: string;
  setOaName: (v: string) => void;
  oaBaseUrl: string;
  setOaBaseUrl: (v: string) => void;
  oaSpecText: string;
  setOaSpecText: (v: string) => void;
  onImportOpenApi: (e: FormEvent) => Promise<void>;
  onApproveTool: (id: string) => Promise<void>;
  onOpenEventsModal: (tool: { id: string; name: string }) => void;
  onConnectGoogle: () => Promise<void>;
  installPluginId: string;
  setInstallPluginId: (v: string) => void;
  pluginCredsJson: string;
  setPluginCredsJson: (v: string) => void;
  onInstallPlugin: (e: FormEvent) => Promise<void>;
}) {
  const [roleFilter, setRoleFilter] = useState('all');
  const [showImportModal, setShowImportModal] = useState(false);
  const [showPluginModal, setShowPluginModal] = useState(false);

  const availableRoles = useMemo(() => {
    const set = new Set<string>(['all']);
    for (const t of tools) {
      if (t.audience_role) set.add(t.audience_role);
    }
    return Array.from(set);
  }, [tools]);

  const filteredTools = useMemo(() => {
    if (roleFilter === 'all') return tools;
    return tools.filter((t) => (t.audience_role || 'all') === roleFilter);
  }, [tools, roleFilter]);

  return (
    <div style={{ display: 'grid', gap: 18 }}>
      <div className="page-header">
        <div>
          <h2 className="page-title">Role-Scoped APIs, Events &amp; Plugins ({tools.length})</h2>
          <p className="page-subtitle">
            Bind industry APIs per user role (Customer, Driver, Vendor, Doctor, etc.) and configure Email/SMS/WhatsApp + AI reactions.
          </p>
        </div>
        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
          <button type="button" className="btn" onClick={() => void onConnectGoogle()}>
            1-Click Google (Cal &amp; Gmail)
          </button>
          <button type="button" className="btn" onClick={() => setShowPluginModal(true)}>
            + Install Plugin
          </button>
          <button type="button" className="btn btn-primary" onClick={() => setShowImportModal(true)}>
            + Import OpenAPI / Bind API
          </button>
        </div>
      </div>

      {/* Role Filter Bar */}
      <div className="card" style={{ display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'center' }}>
        <span style={{ fontSize: 12, fontWeight: 600, color: '#64748b' }}>Filter by User Role:</span>
        {availableRoles.map((r) => (
          <button
            key={r}
            type="button"
            className={`btn ${roleFilter === r ? 'btn-primary' : ''}`}
            style={{ padding: '5px 12px', fontSize: 12, textTransform: 'capitalize' }}
            onClick={() => setRoleFilter(r)}
          >
            {r === 'all' ? `All Roles (${tools.length})` : r}
          </button>
        ))}
      </div>

      {/* Bound Role-Scoped APIs Table */}
      <div className="card" style={{ padding: 0, overflow: 'hidden' }}>
        <table className="data-table" style={{ width: '100%', borderCollapse: 'collapse' }}>
          <thead>
            <tr>
              <th>Tool Name</th>
              <th>User Role</th>
              <th>Method &amp; Endpoint</th>
              <th>Status</th>
              <th style={{ textAlign: 'right' }}>Actions</th>
            </tr>
          </thead>
          <tbody>
            {filteredTools.map((t) => (
              <tr key={t.id}>
                <td><strong>{t.name}</strong></td>
                <td>
                  <span className="badge" style={{ textTransform: 'capitalize' }}>
                    {t.audience_role || 'all'}
                  </span>
                </td>
                <td><code>{t.http_method} {t.path}</code></td>
                <td>
                  <span className={`badge ${t.status === 'approved' ? 'badge-success' : 'badge-warn'}`}>
                    {t.status}
                  </span>
                </td>
                <td style={{ textAlign: 'right', display: 'flex', gap: 6, justifyContent: 'flex-end' }}>
                  {t.status !== 'approved' && (
                    <button type="button" className="btn btn-primary" onClick={() => void onApproveTool(t.id)}>
                      Approve &amp; Attach
                    </button>
                  )}
                  <button
                    type="button"
                    className="btn"
                    onClick={() => onOpenEventsModal({ id: t.id, name: t.name })}
                  >
                    Events &amp; AI Reaction
                  </button>
                </td>
              </tr>
            ))}
            {filteredTools.length === 0 && (
              <tr>
                <td colSpan={5} style={{ textAlign: 'center', color: '#64748b', padding: 24 }}>
                  No API tools bound for this role yet. Click &quot;+ Import OpenAPI / Bind API&quot; to add one.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>

      {/* Marketplace Plugins Grid */}
      <div>
        <h3 style={{ margin: '0 0 10px' }}>Marketplace Plugins ({marketplace.length})</h3>
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(260px, 1fr))', gap: 12 }}>
          {marketplace.map((p) => (
            <div key={p.plugin_id} className="card" style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                <strong>{p.name}</strong>
                <span className="badge">{p.category}</span>
              </div>
              <p style={{ margin: 0, fontSize: 12, color: '#64748b', flex: 1 }}>{p.description}</p>
              <button
                type="button"
                className="btn"
                style={{ width: 'fit-content', fontSize: 12 }}
                onClick={() => {
                  setInstallPluginId(p.plugin_id);
                  setShowPluginModal(true);
                }}
              >
                Configure &amp; Install
              </button>
            </div>
          ))}
        </div>
      </div>

      <Modal title="Import OpenAPI Spec / Bind Client API" open={showImportModal} onClose={() => setShowImportModal(false)}>
        <form
          onSubmit={async (e) => {
            await onImportOpenApi(e);
            setShowImportModal(false);
          }}
          style={{ display: 'grid', gap: 10 }}
        >
          <input value={oaName} onChange={(e) => setOaName(e.target.value)} placeholder="Connection Name (e.g. CRM / ERP API)" required />
          <input value={oaBaseUrl} onChange={(e) => setOaBaseUrl(e.target.value)} placeholder="Base URL (e.g. http://business-api:8001)" required />
          <textarea rows={6} value={oaSpecText} onChange={(e) => setOaSpecText(e.target.value)} placeholder="Paste OpenAPI JSON spec here..." required />
          <button type="submit" className="btn btn-primary">Import &amp; Discover Tools</button>
        </form>
      </Modal>

      <Modal title="Install Marketplace Plugin (Encrypted Vault)" open={showPluginModal} onClose={() => setShowPluginModal(false)}>
        <form
          onSubmit={async (e) => {
            await onInstallPlugin(e);
            setShowPluginModal(false);
          }}
          style={{ display: 'grid', gap: 10 }}
        >
          <select value={installPluginId} onChange={(e) => setInstallPluginId(e.target.value)}>
            {marketplace.map((p) => (
              <option key={p.plugin_id} value={p.plugin_id}>
                {p.name} ({p.category}) — fields: {p.credential_fields.join(', ')}
              </option>
            ))}
          </select>
          <textarea
            rows={3}
            value={pluginCredsJson}
            onChange={(e) => setPluginCredsJson(e.target.value)}
            placeholder='{"access_token": "...", "calendar_id": "primary"}'
          />
          <button type="submit" className="btn btn-primary">Install Plugin</button>
        </form>
      </Modal>
    </div>
  );
}
