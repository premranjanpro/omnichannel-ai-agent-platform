import { FormEvent, useMemo, useState } from 'react';
import { apiRequest } from './api';
import Modal from './Modal';
import { ApiToolItem } from './PluginsApisPanel';

interface SwaggerPreviewEndpoint {
  name: string;
  description: string;
  http_method: string;
  path: string;
  parameters_schema: Record<string, unknown>;
  risk_level: string;
}

export default function BusinessApisPage({
  token,
  tools,
  rolesList,
  oaName,
  setOaName,
  oaBaseUrl,
  setOaBaseUrl,
  oaSpecText,
  setOaSpecText,
  onImportOpenApi,
  onApproveTool,
  onOpenEventsModal,
  onRefresh,
  onNotice,
}: {
  token: string;
  tools: ApiToolItem[];
  rolesList: { id: string; role_key: string; display_name: string }[];
  oaName: string;
  setOaName: (v: string) => void;
  oaBaseUrl: string;
  setOaBaseUrl: (v: string) => void;
  oaSpecText: string;
  setOaSpecText: (v: string) => void;
  onImportOpenApi: (e: FormEvent) => Promise<void>;
  onApproveTool: (toolId: string) => Promise<void>;
  onOpenEventsModal: (tool: ApiToolItem) => void;
  onRefresh: () => Promise<void>;
  onNotice: (msg: string) => void;
}) {
  const [roleFilter, setRoleFilter] = useState('ALL');
  const [showSwaggerModal, setShowSwaggerModal] = useState(false);
  const [showQuickBindModal, setShowQuickBindModal] = useState(false);
  const [showRawJsonModal, setShowRawJsonModal] = useState(false);

  // Swagger URL Importer state
  const [swaggerUrl, setSwaggerUrl] = useState('http://localhost:8000/openapi.json');
  const [allowPrivate, setAllowPrivate] = useState(true);
  const [fetchingSwagger, setFetchingSwagger] = useState(false);
  const [previewTitle, setPreviewTitle] = useState('');
  const [previewBaseUrl, setPreviewBaseUrl] = useState('');
  const [previewEndpoints, setPreviewEndpoints] = useState<SwaggerPreviewEndpoint[]>([]);
  const [selectedIndexes, setSelectedIndexes] = useState<Set<number>>(new Set());
  const [importRole, setImportRole] = useState('customer');
  const [importingSelected, setImportingSelected] = useState(false);

  // Quick Bind single API state
  const [qbName, setQbName] = useState('');
  const [qbRole, setQbRole] = useState('customer');
  const [qbMethod, setQbMethod] = useState('POST');
  const [qbBaseUrl, setQbBaseUrl] = useState('https://api.example.com');
  const [qbPath, setQbPath] = useState('/v1/action');
  const [qbDesc, setQbDesc] = useState('');

  const availableRoles = useMemo(() => {
    const s = new Set<string>(['all', 'customer', 'driver', 'vendor', 'corporate']);
    rolesList.forEach((r) => s.add(r.role_key));
    tools.forEach((t) => {
      if (t.audience_role) s.add(t.audience_role);
    });
    return Array.from(s);
  }, [rolesList, tools]);

  const roleCounts = useMemo(() => {
    const map: Record<string, number> = { ALL: tools.length };
    tools.forEach((t) => {
      const r = t.audience_role || 'all';
      map[r] = (map[r] || 0) + 1;
    });
    return map;
  }, [tools]);

  const filteredTools = useMemo(() => {
    if (roleFilter === 'ALL') return tools;
    return tools.filter((t) => (t.audience_role || 'all') === roleFilter);
  }, [tools, roleFilter]);

  async function handleFetchSwagger() {
    if (!swaggerUrl.trim()) return;
    setFetchingSwagger(true);
    try {
      const res = await apiRequest<{
        title: string;
        base_url: string;
        endpoints: SwaggerPreviewEndpoint[];
      }>(
        '/api/v1/tools/preview-openapi-url',
        {
          method: 'POST',
          body: JSON.stringify({
            spec_url: swaggerUrl.trim(),
            allow_private_network: allowPrivate,
          }),
        },
        token
      );
      setPreviewTitle(res.title);
      setPreviewBaseUrl(res.base_url);
      setPreviewEndpoints(res.endpoints || []);
      setSelectedIndexes(new Set((res.endpoints || []).map((_, idx) => idx).slice(0, 5)));
      onNotice(`Discovered ${res.endpoints?.length || 0} API endpoints from Swagger URL.`);
    } catch (err) {
      onNotice(err instanceof Error ? err.message : 'Failed to fetch Swagger URL');
    } finally {
      setFetchingSwagger(false);
    }
  }

  async function handleImportSelected() {
    const chosen = previewEndpoints.filter((_, idx) => selectedIndexes.has(idx));
    if (chosen.length === 0) return;
    setImportingSelected(true);
    try {
      const res = await apiRequest<{ tools_imported: number }>(
        '/api/v1/tools/import-selected',
        {
          method: 'POST',
          body: JSON.stringify({
            connection_name: previewTitle || 'Swagger API',
            base_url: previewBaseUrl || 'http://localhost:8000',
            audience_role: importRole,
            allow_private_network: allowPrivate,
            auto_approve: true,
            endpoints: chosen,
          }),
        },
        token
      );
      onNotice(`Imported & approved ${res.tools_imported} API tools for role "${importRole}"!`);
      setShowSwaggerModal(false);
      await onRefresh();
    } catch (err) {
      onNotice(err instanceof Error ? err.message : 'Import failed');
    } finally {
      setImportingSelected(false);
    }
  }

  async function handleQuickBindSubmit(e: FormEvent) {
    e.preventDefault();
    if (!qbName.trim() || !qbBaseUrl.trim() || !qbPath.trim()) return;
    const cleanName = qbName.trim().toLowerCase().replace(/[^a-z0-9_]+/g, '_');
    const cleanPath = qbPath.startsWith('/') ? qbPath : `/${qbPath}`;
    const syntheticSpec = {
      openapi: '3.0.0',
      info: { title: `${qbName} (${qbRole})`, version: '1.0.0' },
      paths: {
        [cleanPath]: {
          [qbMethod.toLowerCase()]: {
            operationId: cleanName,
            summary: qbDesc.trim() || `${qbName} for ${qbRole}`,
            responses: { '200': { description: 'OK' } },
          },
        },
      },
    };
    setOaName(`${qbName.trim()} [${qbRole}]`);
    setOaBaseUrl(qbBaseUrl.trim());
    setOaSpecText(JSON.stringify(syntheticSpec, null, 2));
    setTimeout(() => {
      const form = document.getElementById('hidden-openapi-submit-btn') as HTMLButtonElement | null;
      form?.click();
    }, 50);
    setShowQuickBindModal(false);
    setQbName('');
    setQbDesc('');
  }

  return (
    <div style={{ display: 'grid', gap: 16 }}>
      <div className="page-header">
        <div>
          <h2 className="page-title">Role-Scoped Business APIs ({tools.length})</h2>
          <p className="page-subtitle">
            Paste any Swagger / OpenAPI URL to list &amp; import APIs in 1 click, bind custom endpoints per User Role, and configure Email/SMS/WhatsApp reactions.
          </p>
        </div>
        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
          <button type="button" className="btn btn-primary" onClick={() => setShowSwaggerModal(true)}>
            + Import from Swagger URL
          </button>
          <button type="button" className="btn" onClick={() => setShowQuickBindModal(true)}>
            + Quick Bind Single API
          </button>
          <button type="button" className="btn" onClick={() => setShowRawJsonModal(true)}>
            Paste OpenAPI JSON
          </button>
        </div>
      </div>

      {/* Role Filter Pills */}
      <div className="card" style={{ padding: '10px 14px', display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'center' }}>
        <span style={{ fontSize: 12, fontWeight: 600, color: '#64748b' }}>Filter by User Type:</span>
        {Object.entries(roleCounts).map(([roleKey, count]) => (
          <button
            key={roleKey}
            type="button"
            className={`btn ${roleFilter === roleKey ? 'btn-primary' : ''}`}
            style={{ padding: '5px 12px', fontSize: 12, textTransform: 'capitalize' }}
            onClick={() => setRoleFilter(roleKey)}
          >
            {roleKey === 'ALL' ? `All Roles (${count})` : `${roleKey} (${count})`}
          </button>
        ))}
      </div>

      {/* APIs Table */}
      <div className="card" style={{ padding: 0, overflow: 'hidden' }}>
        <table className="data-table">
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
            {filteredTools.length === 0 ? (
              <tr>
                <td colSpan={5} style={{ textAlign: 'center', color: '#64748b', padding: 28 }}>
                  No Business APIs bound yet. Click <strong>+ Import from Swagger URL</strong> to fetch and select endpoints automatically.
                </td>
              </tr>
            ) : (
              filteredTools.map((t) => (
                <tr key={t.id}>
                  <td><strong>{t.name}</strong></td>
                  <td><span className="badge" style={{ textTransform: 'capitalize' }}>{t.audience_role || 'all'}</span></td>
                  <td><code>{t.http_method} {t.path}</code></td>
                  <td>
                    <span className={`badge ${t.status === 'approved' ? 'badge-ok' : 'badge-warn'}`}>
                      {t.status}
                    </span>
                  </td>
                  <td style={{ textAlign: 'right' }}>
                    <div style={{ display: 'inline-flex', gap: 6 }}>
                      {t.status !== 'approved' && (
                        <button type="button" className="btn btn-primary" onClick={() => void onApproveTool(t.id)}>
                          Approve
                        </button>
                      )}
                      <button type="button" className="btn" onClick={() => onOpenEventsModal(t)}>
                        Events &amp; AI Reaction
                      </button>
                    </div>
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>

      {/* Swagger / OpenAPI URL Importer Modal */}
      <Modal
        title="Import Business APIs from Swagger / OpenAPI URL"
        open={showSwaggerModal}
        onClose={() => setShowSwaggerModal(false)}
      >
        <div style={{ display: 'grid', gap: 12, maxHeight: '75vh', overflowY: 'auto' }}>
          <div style={{ display: 'flex', gap: 8 }}>
            <input
              value={swaggerUrl}
              onChange={(e) => setSwaggerUrl(e.target.value)}
              placeholder="https://api.yourdomain.com/openapi.json or swagger.json"
              style={{ flex: 1 }}
            />
            <button type="button" className="btn btn-primary" onClick={() => void handleFetchSwagger()} disabled={fetchingSwagger}>
              {fetchingSwagger ? 'Fetching...' : 'Fetch & List APIs'}
            </button>
          </div>
          <label style={{ display: 'flex', gap: 8, alignItems: 'center', fontSize: 12 }}>
            <input type="checkbox" checked={allowPrivate} onChange={(e) => setAllowPrivate(e.target.checked)} />
            Allow localhost / internal network Swagger URL
          </label>

          {previewEndpoints.length > 0 && (
            <>
              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr 1fr', gap: 8, background: '#f8fafc', padding: 10, borderRadius: 8 }}>
                <div>
                  <label style={{ fontSize: 11, fontWeight: 600 }}>Connection Name</label>
                  <input value={previewTitle} onChange={(e) => setPreviewTitle(e.target.value)} style={{ width: '100%' }} />
                </div>
                <div>
                  <label style={{ fontSize: 11, fontWeight: 600 }}>Base URL</label>
                  <input value={previewBaseUrl} onChange={(e) => setPreviewBaseUrl(e.target.value)} style={{ width: '100%' }} />
                </div>
                <div>
                  <label style={{ fontSize: 11, fontWeight: 600 }}>Assign to User Type</label>
                  <select value={importRole} onChange={(e) => setImportRole(e.target.value)} style={{ width: '100%' }}>
                    {availableRoles.map((r) => (
                      <option key={r} value={r}>{r}</option>
                    ))}
                  </select>
                </div>
              </div>

              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', fontSize: 12 }}>
                <strong>Discovered Endpoints ({previewEndpoints.length}) — {selectedIndexes.size} selected</strong>
                <div style={{ display: 'flex', gap: 6 }}>
                  <button
                    type="button"
                    onClick={() => setSelectedIndexes(new Set(previewEndpoints.map((_, i) => i)))}
                    style={{ fontSize: 11, padding: '3px 8px' }}
                  >
                    Select All
                  </button>
                  <button
                    type="button"
                    onClick={() => setSelectedIndexes(new Set())}
                    style={{ fontSize: 11, padding: '3px 8px' }}
                  >
                    Clear
                  </button>
                </div>
              </div>

              <div style={{ border: '1px solid #e2e8f0', borderRadius: 8, maxHeight: 260, overflowY: 'auto' }}>
                {previewEndpoints.map((ep, idx) => (
                  <label
                    key={`${ep.http_method}-${ep.path}-${idx}`}
                    style={{
                      display: 'flex',
                      gap: 10,
                      alignItems: 'center',
                      padding: '8px 10px',
                      borderBottom: '1px solid #f1f5f9',
                      cursor: 'pointer',
                      fontSize: 12,
                    }}
                  >
                    <input
                      type="checkbox"
                      checked={selectedIndexes.has(idx)}
                      onChange={(e) => {
                        const next = new Set(selectedIndexes);
                        if (e.target.checked) next.add(idx);
                        else next.delete(idx);
                        setSelectedIndexes(next);
                      }}
                    />
                    <span className="badge" style={{ minWidth: 52, textAlign: 'center' }}>{ep.http_method}</span>
                    <code style={{ flex: 1 }}>{ep.path}</code>
                    <span style={{ color: '#64748b', fontSize: 11 }}>{ep.name}</span>
                  </label>
                ))}
              </div>

              <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8 }}>
                <button type="button" onClick={() => setShowSwaggerModal(false)}>Cancel</button>
                <button
                  type="button"
                  className="btn btn-primary"
                  disabled={selectedIndexes.size === 0 || importingSelected}
                  onClick={() => void handleImportSelected()}
                >
                  {importingSelected ? 'Importing...' : `Import ${selectedIndexes.size} Selected API(s)`}
                </button>
              </div>
            </>
          )}
        </div>
      </Modal>

      {/* Quick Bind Single API Modal */}
      <Modal title="Quick Bind Business API" open={showQuickBindModal} onClose={() => setShowQuickBindModal(false)}>
        <form onSubmit={handleQuickBindSubmit} style={{ display: 'grid', gap: 10 }}>
          <input value={qbName} onChange={(e) => setQbName(e.target.value)} placeholder="Tool Name (e.g. get_driver_payout)" required />
          <select value={qbRole} onChange={(e) => setQbRole(e.target.value)}>
            {availableRoles.map((r) => (
              <option key={r} value={r}>User Type: {r}</option>
            ))}
          </select>
          <div style={{ display: 'flex', gap: 8 }}>
            <select value={qbMethod} onChange={(e) => setQbMethod(e.target.value)} style={{ width: 110 }}>
              <option value="GET">GET</option>
              <option value="POST">POST</option>
              <option value="PUT">PUT</option>
            </select>
            <input value={qbBaseUrl} onChange={(e) => setQbBaseUrl(e.target.value)} placeholder="Base URL" style={{ flex: 1 }} required />
          </div>
          <input value={qbPath} onChange={(e) => setQbPath(e.target.value)} placeholder="Endpoint Path (e.g. /api/driver/payout)" required />
          <input value={qbDesc} onChange={(e) => setQbDesc(e.target.value)} placeholder="What this API does for AI" />
          <button type="submit" className="btn btn-primary">Bind &amp; Register API</button>
        </form>
      </Modal>

      {/* Raw OpenAPI JSON Modal */}
      <Modal title="Import OpenAPI JSON Spec" open={showRawJsonModal} onClose={() => setShowRawJsonModal(false)}>
        <form
          onSubmit={async (e) => {
            await onImportOpenApi(e);
            setShowRawJsonModal(false);
          }}
          style={{ display: 'grid', gap: 10 }}
        >
          <input value={oaName} onChange={(e) => setOaName(e.target.value)} placeholder="Connection Name" required />
          <input value={oaBaseUrl} onChange={(e) => setOaBaseUrl(e.target.value)} placeholder="Base URL" required />
          <textarea rows={8} value={oaSpecText} onChange={(e) => setOaSpecText(e.target.value)} required />
          <button type="submit" className="btn btn-primary">Import OpenAPI Spec</button>
        </form>
      </Modal>

      <form onSubmit={onImportOpenApi} style={{ display: 'none' }}>
        <button id="hidden-openapi-submit-btn" type="submit">Submit</button>
      </form>
    </div>
  );
}
