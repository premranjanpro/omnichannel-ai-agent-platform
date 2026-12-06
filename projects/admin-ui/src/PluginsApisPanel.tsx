import { FormEvent, useMemo, useState } from 'react';
import Modal from './Modal';

export interface ApiToolItem {
  id: string;
  name: string;
  description?: string;
  http_method: string;
  path: string;
  risk_level?: string;
  requires_confirmation?: boolean;
  example_input_json?: Record<string, unknown>;
  status: string;
  audience_role?: string;
  capability_group?: string;
  last_tested_at?: string | null;
  last_test_status?: string;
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
  const [pluginSearch, setPluginSearch] = useState('');
  const [pluginCategory, setPluginCategory] = useState('all');
  const [showImportModal, setShowImportModal] = useState(false);
  const [showQuickApiModal, setShowQuickApiModal] = useState(false);
  const [showPluginModal, setShowPluginModal] = useState(false);

  // Simple Quick Bind Single API form (no OpenAPI JSON needed!)
  const [qToolName, setQToolName] = useState('');
  const [qMethod, setQMethod] = useState('POST');
  const [qBaseUrl, setQBaseUrl] = useState('http://business-api:8001');
  const [qPath, setQPath] = useState('/api/custom/action');
  const [qDesc, setQDesc] = useState('');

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

  const categories = useMemo(() => {
    const set = new Set<string>(['all']);
    for (const p of marketplace) set.add(p.category);
    return Array.from(set);
  }, [marketplace]);

  const filteredPlugins = useMemo(() => {
    const term = pluginSearch.trim().toLowerCase();
    return marketplace.filter((p) => {
      if (pluginCategory !== 'all' && p.category !== pluginCategory) return false;
      if (term && !`${p.name} ${p.category} ${p.description}`.toLowerCase().includes(term)) return false;
      return true;
    });
  }, [marketplace, pluginCategory, pluginSearch]);

  const selectedPlugin = marketplace.find((p) => p.plugin_id === installPluginId);

  async function handleQuickBindSubmit(e: FormEvent) {
    e.preventDefault();
    const cleanName = qToolName.trim().toLowerCase().replace(/[^a-z0-9_]+/g, '_');
    const cleanPath = qPath.startsWith('/') ? qPath : `/${qPath}`;
    const generatedSpec = JSON.stringify({
      openapi: '3.0.0',
      info: { title: qToolName.trim(), version: '1.0.0' },
      paths: {
        [cleanPath]: {
          [qMethod.toLowerCase()]: {
            operationId: cleanName,
            summary: qDesc.trim() || qToolName.trim(),
            responses: { '200': { description: 'OK' } },
          },
        },
      },
    });
    setOaName(qToolName.trim());
    setOaBaseUrl(qBaseUrl.trim());
    setOaSpecText(generatedSpec);
    setShowQuickApiModal(false);
    setTimeout(() => {
      const fakeEvent = { preventDefault: () => {} } as FormEvent;
      void onImportOpenApi(fakeEvent);
    }, 50);
  }

  return (
    <div style={{ display: 'grid', gridTemplateColumns: '310px 1fr', gap: 18, alignItems: 'start' }}>
      {/* LEFT SIDEBAR: Marketplace Plugins */}
      <aside className="card" style={{ padding: 14, display: 'grid', gap: 12, position: 'sticky', top: 16 }}>
        <div>
          <h3 style={{ margin: 0, fontSize: 16 }}>Marketplace Plugins ({marketplace.length})</h3>
          <div style={{ fontSize: 11, color: '#64748b', marginTop: 2 }}>
            1-click integrations stored in Encrypted Vault
          </div>
        </div>

        <button
          type="button"
          className="btn btn-primary"
          style={{ width: '100%', fontSize: 12 }}
          onClick={() => void onConnectGoogle()}
        >
          1-Click Connect Google (Cal &amp; Gmail)
        </button>

        <input
          value={pluginSearch}
          onChange={(e) => setPluginSearch(e.target.value)}
          placeholder="Search plugins (CRM, SMS, Stripe...)"
          style={{ fontSize: 12 }}
        />

        <div style={{ display: 'flex', gap: 4, flexWrap: 'wrap' }}>
          {categories.map((cat) => (
            <button
              key={cat}
              type="button"
              className={`btn ${pluginCategory === cat ? 'btn-primary' : ''}`}
              style={{ padding: '3px 8px', fontSize: 11, textTransform: 'capitalize' }}
              onClick={() => setPluginCategory(cat)}
            >
              {cat}
            </button>
          ))}
        </div>

        <div style={{ display: 'grid', gap: 8, maxHeight: 540, overflowY: 'auto', paddingRight: 2 }}>
          {filteredPlugins.map((p) => (
            <div
              key={p.plugin_id}
              style={{
                border: '1px solid #e2e8f0',
                borderRadius: 10,
                padding: 10,
                background: '#f8fafc',
                display: 'grid',
                gap: 5,
              }}
            >
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 6 }}>
                <strong style={{ fontSize: 13 }}>{p.name}</strong>
                <span className="badge" style={{ fontSize: 10 }}>{p.category}</span>
              </div>
              <div style={{ fontSize: 11, color: '#475569', lineHeight: 1.4 }}>{p.description}</div>
              <button
                type="button"
                className="btn"
                style={{ width: '100%', padding: '5px 8px', fontSize: 11, marginTop: 2 }}
                onClick={() => {
                  setInstallPluginId(p.plugin_id);
                  const templateObj: Record<string, string> = {};
                  for (const f of p.credential_fields) templateObj[f] = '';
                  setPluginCredsJson(JSON.stringify(templateObj, null, 2));
                  setShowPluginModal(true);
                }}
              >
                Connect {p.name.split(' ')[0]}
              </button>
            </div>
          ))}
        </div>
      </aside>

      {/* RIGHT MAIN PANEL: Role-Scoped Business APIs & Events */}
      <div style={{ display: 'grid', gap: 14 }}>
        <div className="page-header" style={{ marginBottom: 0 }}>
          <div>
            <h2 className="page-title">Role-Scoped Business APIs ({tools.length})</h2>
            <p className="page-subtitle">
              Bind client APIs per user role (Customer, Driver, Vendor, Doctor) &amp; set Email/SMS/WhatsApp + AI reactions.
            </p>
          </div>
          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
            <button type="button" className="btn" onClick={() => setShowImportModal(true)}>
              Import OpenAPI JSON
            </button>
            <button type="button" className="btn btn-primary" onClick={() => setShowQuickApiModal(true)}>
              + Quick Bind API
            </button>
          </div>
        </div>

        {/* Role Filter Pills */}
        <div className="card" style={{ display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'center', padding: '10px 14px' }}>
          <span style={{ fontSize: 12, fontWeight: 600, color: '#64748b' }}>User Role:</span>
          {availableRoles.map((r) => (
            <button
              key={r}
              type="button"
              className={`btn ${roleFilter === r ? 'btn-primary' : ''}`}
              style={{ padding: '4px 12px', fontSize: 12, textTransform: 'capitalize' }}
              onClick={() => setRoleFilter(r)}
            >
              {r === 'all' ? `All Roles (${tools.length})` : r}
            </button>
          ))}
        </div>

        {/* Bound APIs Table */}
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
                  <td colSpan={5} style={{ textAlign: 'center', color: '#64748b', padding: 28 }}>
                    <div style={{ marginBottom: 10 }}>
                      No API tools bound for this workspace/role yet.
                    </div>
                    <button type="button" className="btn btn-primary" onClick={() => setShowQuickApiModal(true)}>
                      + Quick Bind Your First API
                    </button>
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </div>

      {/* Quick Bind Single API Modal (Easy No-JSON Form) */}
      <Modal title="Quick Bind Client API (No JSON Needed)" open={showQuickApiModal} onClose={() => setShowQuickApiModal(false)}>
        <form onSubmit={handleQuickBindSubmit} style={{ display: 'grid', gap: 10 }}>
          <input value={qToolName} onChange={(e) => setQToolName(e.target.value)} placeholder="API Name (e.g. Check Order Status)" required />
          <div style={{ display: 'flex', gap: 8 }}>
            <select value={qMethod} onChange={(e) => setQMethod(e.target.value)} style={{ width: 110 }}>
              <option value="GET">GET</option>
              <option value="POST">POST</option>
              <option value="PUT">PUT</option>
              <option value="PATCH">PATCH</option>
            </select>
            <input value={qBaseUrl} onChange={(e) => setQBaseUrl(e.target.value)} placeholder="Base URL (https://api.yourapp.com)" style={{ flex: 1 }} required />
          </div>
          <input value={qPath} onChange={(e) => setQPath(e.target.value)} placeholder="Endpoint Path (e.g. /api/orders/status)" required />
          <input value={qDesc} onChange={(e) => setQDesc(e.target.value)} placeholder="What should the AI use this API for?" required />
          <button type="submit" className="btn btn-primary">Bind API Tool</button>
        </form>
      </Modal>

      {/* OpenAPI Importer Modal */}
      <Modal title="Import Full OpenAPI / Swagger JSON" open={showImportModal} onClose={() => setShowImportModal(false)}>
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

      {/* Install Marketplace Plugin Modal */}
      <Modal
        title={selectedPlugin ? `Connect ${selectedPlugin.name}` : 'Install Marketplace Plugin'}
        open={showPluginModal}
        onClose={() => setShowPluginModal(false)}
      >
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
          <label style={{ fontSize: 12, fontWeight: 600 }}>
            Credentials JSON (Encrypted with Fernet in Vault)
          </label>
          <textarea
            rows={4}
            value={pluginCredsJson}
            onChange={(e) => setPluginCredsJson(e.target.value)}
            placeholder='{"access_token": "..."}'
          />
          <button type="submit" className="btn btn-primary">Save &amp; Enable Plugin</button>
        </form>
      </Modal>
    </div>
  );
}
