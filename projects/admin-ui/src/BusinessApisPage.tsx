import { FormEvent, useMemo, useState } from 'react';
import { apiRequest } from './api';
import { applyConnectionOpenApi, CapabilityGraphResponse, fetchConnectionCapabilities } from './apiContracts';
import Modal from './Modal';
import { ApiToolItem } from './PluginsApisPanel';

interface SwaggerPreviewEndpoint {
  name: string;
  description: string;
  http_method: string;
  path: string;
  parameters_schema: Record<string, unknown>;
  risk_level: string;
  requires_confirmation?: boolean;
  example_input?: Record<string, unknown>;
  example_output?: Record<string, unknown>;
}

interface ApiConnectionItem {
  id: string;
  name: string;
  base_url: string;
  auth_type: string;
  auth_header_name: string | null;
  auth_in: string;
  has_credentials: boolean;
  spec_version: string;
  tools_count?: number;
  approved_count?: number;
  tested_passed_count?: number;
  last_tested_at?: string | null;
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
  const [groupFilter, setGroupFilter] = useState('ALL');
  const [showHealthModal, setShowHealthModal] = useState(false);
  const [showSwaggerModal, setShowSwaggerModal] = useState(false);
  const [showQuickBindModal, setShowQuickBindModal] = useState(false);
  const [showRawJsonModal, setShowRawJsonModal] = useState(false);
  const [showCredsModal, setShowCredsModal] = useState(false);
  const [connections, setConnections] = useState<ApiConnectionItem[]>([]);
  const [credConnId, setCredConnId] = useState('');
  const [credAuthType, setCredAuthType] = useState('bearer');
  const [credHeaderName, setCredHeaderName] = useState('X-API-Key');
  const [credAuthIn, setCredAuthIn] = useState('header');
  const [credToken, setCredToken] = useState('');

  // Test & Edit Tool modals
  const [testingTool, setTestingTool] = useState<ApiToolItem | null>(null);
  const [testArgsJson, setTestArgsJson] = useState('{}');
  const [testResult, setTestResult] = useState<string | null>(null);
  const [editingTool, setEditingTool] = useState<ApiToolItem | null>(null);
  const [editDesc, setEditDesc] = useState('');
  const [editRisk, setEditRisk] = useState('read');
  const [editConfirm, setEditConfirm] = useState(false);
  const [editStatus, setEditStatus] = useState('approved');
  const [editGroup, setEditGroup] = useState('general');

  // Swagger Version Diff & Execution Logs modals
  const [showDiffModal, setShowDiffModal] = useState(false);
  const [diffConnId, setDiffConnId] = useState('');
  const [diffSpecUrl, setDiffSpecUrl] = useState('');
  const [diffSpecRaw, setDiffSpecRaw] = useState<string | undefined>(undefined);
  const [diffResult, setDiffResult] = useState<Record<string, unknown> | null>(null);
  const [capGraph, setCapGraph] = useState<CapabilityGraphResponse | null>(null);
  const [showExecLogsModal, setShowExecLogsModal] = useState(false);
  const [execLogs, setExecLogs] = useState<{ id: string; tool_name: string; status: string; latency_ms: number; response_summary: string; created_at: string }[]>([]);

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

  const groupCounts = useMemo(() => {
    const map: Record<string, number> = { ALL: tools.length };
    tools.forEach((t) => {
      const g = t.capability_group || 'general';
      map[g] = (map[g] || 0) + 1;
    });
    return map;
  }, [tools]);

  const filteredTools = useMemo(() => {
    return tools.filter((t) => {
      const roleMatch = roleFilter === 'ALL' || (t.audience_role || 'all') === roleFilter;
      const groupMatch = groupFilter === 'ALL' || (t.capability_group || 'general') === groupFilter;
      return roleMatch && groupMatch;
    });
  }, [tools, roleFilter, groupFilter]);

  async function handleSwaggerFileUpload(file: File | undefined) {
    if (!file) return;
    setFetchingSwagger(true);
    try {
      const text = await file.text();
      const res = await apiRequest<{
        title: string;
        base_url: string;
        endpoints: SwaggerPreviewEndpoint[];
      }>(
        '/api/v1/tools/preview-openapi',
        {
          method: 'POST',
          body: JSON.stringify({ spec_raw: text, allow_private_network: allowPrivate }),
        },
        token
      );
      setPreviewTitle(res.title || file.name);
      setPreviewBaseUrl(res.base_url || 'https://api.example.com');
      setPreviewEndpoints(res.endpoints || []);
      setSelectedIndexes(new Set((res.endpoints || []).map((_, idx) => idx)));
      onNotice(`Parsed ${res.endpoints?.length || 0} endpoints from ${file.name}.`);
    } catch (err) {
      onNotice(err instanceof Error ? err.message : 'Failed to parse OpenAPI JSON/YAML file');
    } finally {
      setFetchingSwagger(false);
    }
  }

  async function openDiffModal() {
    try {
      const list = await apiRequest<ApiConnectionItem[]>('/api/v1/tools/connections', {}, token);
      setConnections(list);
      if (list.length > 0 && !diffConnId) setDiffConnId(list[0].id);
      setDiffResult(null);
      setShowDiffModal(true);
    } catch (err) {
      onNotice(err instanceof Error ? err.message : 'Failed to load API connections');
    }
  }

  async function handleRunDiff(specRaw?: string) {
    if (!diffConnId) return;
    setDiffSpecRaw(specRaw);
    try {
      const res = await apiRequest<Record<string, unknown>>(
        `/api/v1/tools/connections/${diffConnId}/diff-openapi`,
        {
          method: 'POST',
          body: JSON.stringify(specRaw ? { spec_raw: specRaw } : { spec_url: diffSpecUrl.trim() }),
        },
        token
      );
      setDiffResult(res);
    } catch (err) {
      onNotice(err instanceof Error ? err.message : 'Version diff failed');
    }
  }

  async function handleApplyOpenApi() {
    if (!diffConnId) return;
    try {
      const res = await applyConnectionOpenApi(
        diffConnId,
        diffSpecRaw ? { spec_raw: diffSpecRaw } : { spec_url: diffSpecUrl.trim() },
        token
      );
      setDiffResult(res);
      onNotice('Applied OpenAPI contract update safely (breaking/removed tools disabled).');
      await onRefresh();
    } catch (err) {
      onNotice(err instanceof Error ? err.message : 'Contract apply failed');
    }
  }

  async function handleLoadCapabilities(connId: string) {
    try {
      const res = await fetchConnectionCapabilities(connId, token);
      setCapGraph(res);
    } catch (err) {
      onNotice(err instanceof Error ? err.message : 'Failed to load capability graph');
    }
  }

  async function openHealthModal() {
    try {
      const list = await apiRequest<ApiConnectionItem[]>('/api/v1/tools/connections', {}, token);
      setConnections(list);
      setShowHealthModal(true);
    } catch (err) {
      onNotice(err instanceof Error ? err.message : 'Failed to load integration health');
    }
  }

  async function openExecLogsModal() {
    try {
      const rows = await apiRequest<typeof execLogs>('/api/v1/tools/executions', {}, token);
      setExecLogs(rows);
      setShowExecLogsModal(true);
    } catch (err) {
      onNotice(err instanceof Error ? err.message : 'Failed to load execution logs');
    }
  }

  async function openCredsModal() {
    try {
      const list = await apiRequest<ApiConnectionItem[]>('/api/v1/tools/connections', {}, token);
      setConnections(list);
      if (list.length > 0 && !credConnId) {
        setCredConnId(list[0].id);
        setCredAuthType(list[0].auth_type === 'none' ? 'bearer' : list[0].auth_type);
      }
      setShowCredsModal(true);
    } catch (err) {
      onNotice(err instanceof Error ? err.message : 'Failed to load API connections');
    }
  }

  async function handleSaveCredentials(e: FormEvent) {
    e.preventDefault();
    if (!credConnId) return;
    try {
      await apiRequest(
        `/api/v1/tools/connections/${credConnId}/credentials`,
        {
          method: 'PUT',
          body: JSON.stringify({
            auth_type: credAuthType,
            auth_header_name: credAuthType === 'api_key' ? credHeaderName : undefined,
            auth_in: credAuthIn,
            token: credAuthType === 'bearer' || credAuthType === 'oauth2' ? credToken : undefined,
            api_key: credAuthType === 'api_key' ? credToken : undefined,
          }),
        },
        token
      );
      onNotice('Encrypted API credentials saved to tenant vault.');
      setCredToken('');
      setShowCredsModal(false);
    } catch (err) {
      onNotice(err instanceof Error ? err.message : 'Failed to save credentials');
    }
  }

  async function handleRunTestTool() {
    if (!testingTool) return;
    setTestResult('Running...');
    try {
      const parsedArgs = JSON.parse(testArgsJson || '{}');
      const res = await apiRequest<Record<string, unknown>>(
        `/api/v1/tools/${testingTool.id}/test`,
        { method: 'POST', body: JSON.stringify({ arguments: parsedArgs }) },
        token
      );
      setTestResult(JSON.stringify(res, null, 2));
      await onRefresh();
    } catch (err) {
      setTestResult(err instanceof Error ? err.message : 'Test failed');
    }
  }

  async function handleSaveEditTool(e: FormEvent) {
    e.preventDefault();
    if (!editingTool) return;
    try {
      await apiRequest(
        `/api/v1/tools/${editingTool.id}`,
        {
          method: 'PATCH',
          body: JSON.stringify({
            description: editDesc,
            risk_level: editRisk,
            requires_confirmation: editConfirm,
            status: editStatus,
            capability_group: editGroup,
          }),
        },
        token
      );
      onNotice(`Updated tool "${editingTool.name}".`);
      setEditingTool(null);
      await onRefresh();
    } catch (err) {
      onNotice(err instanceof Error ? err.message : 'Failed to update tool');
    }
  }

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
            + Import Swagger / OpenAPI
          </button>
          <button type="button" className="btn" onClick={() => void openCredsModal()}>
            Configure Credentials
          </button>
          <button type="button" className="btn" onClick={() => void openDiffModal()}>
            Check API Updates
          </button>
          <button type="button" className="btn" onClick={() => void openHealthModal()}>
            Integration Health
          </button>
          <button type="button" className="btn" onClick={() => void openExecLogsModal()}>
            Execution Logs
          </button>
          <button type="button" className="btn" onClick={() => setShowQuickBindModal(true)}>
            + Quick Bind Single API
          </button>
          <button type="button" className="btn" onClick={() => setShowRawJsonModal(true)}>
            Paste OpenAPI JSON
          </button>
        </div>
      </div>

      {/* Role & Capability Group Filter Pills */}
      <div className="card" style={{ padding: '10px 14px', display: 'grid', gap: 8 }}>
        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'center' }}>
          <span style={{ fontSize: 12, fontWeight: 600, color: '#64748b' }}>User Role:</span>
          {Object.entries(roleCounts).map(([roleKey, count]) => (
            <button
              key={roleKey}
              type="button"
              className={`btn ${roleFilter === roleKey ? 'btn-primary' : ''}`}
              style={{ padding: '4px 10px', fontSize: 12, textTransform: 'capitalize' }}
              onClick={() => setRoleFilter(roleKey)}
            >
              {roleKey === 'ALL' ? `All Roles (${count})` : `${roleKey} (${count})`}
            </button>
          ))}
        </div>
        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'center' }}>
          <span style={{ fontSize: 12, fontWeight: 600, color: '#64748b' }}>Capability Group:</span>
          {Object.entries(groupCounts).map(([gKey, count]) => (
            <button
              key={gKey}
              type="button"
              className={`btn ${groupFilter === gKey ? 'btn-primary' : ''}`}
              style={{ padding: '4px 10px', fontSize: 12, textTransform: 'capitalize' }}
              onClick={() => setGroupFilter(gKey)}
            >
              {gKey === 'ALL' ? `All Actions (${count})` : `${gKey} (${count})`}
            </button>
          ))}
        </div>
      </div>

      {/* APIs Table */}
      <div className="card" style={{ padding: 0, overflow: 'hidden' }}>
        <table className="data-table">
          <thead>
            <tr>
              <th>Tool Name</th>
              <th>User Role</th>
              <th>Method &amp; Endpoint</th>
              <th>Permission</th>
              <th>Status</th>
              <th style={{ textAlign: 'right' }}>Actions</th>
            </tr>
          </thead>
          <tbody>
            {filteredTools.length === 0 ? (
              <tr>
                <td colSpan={6} style={{ textAlign: 'center', color: '#64748b', padding: 28 }}>
                  No Business APIs bound yet. Click <strong>+ Import Swagger / OpenAPI</strong> to fetch or upload a spec.
                </td>
              </tr>
            ) : (
              filteredTools.map((t) => (
                <tr key={t.id}>
                  <td>
                    <strong>{t.name}</strong>{' '}
                    <span className="badge" style={{ fontSize: 10, textTransform: 'capitalize' }}>{t.capability_group || 'general'}</span>
                    {t.last_test_status && t.last_test_status !== 'untested' && (
                      <span className={`badge ${t.last_test_status === 'passed' ? 'badge-ok' : 'badge-warn'}`} style={{ fontSize: 10, marginLeft: 4 }}>
                        {t.last_test_status}
                      </span>
                    )}
                    {t.description && <div style={{ fontSize: 11, color: '#64748b', maxWidth: 260, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{t.description}</div>}
                  </td>
                  <td><span className="badge" style={{ textTransform: 'capitalize' }}>{t.audience_role || 'all'}</span></td>
                  <td><code>{t.http_method} {t.path}</code></td>
                  <td>
                    <span className={`badge ${t.risk_level === 'sensitive' || t.risk_level === 'restricted' ? 'badge-warn' : ''}`} style={{ textTransform: 'capitalize' }}>
                      {t.risk_level}
                    </span>
                  </td>
                  <td>
                    <span className={`badge ${t.status === 'approved' ? 'badge-ok' : 'badge-warn'}`}>
                      {t.status}
                    </span>
                  </td>
                  <td style={{ textAlign: 'right' }}>
                    <div style={{ display: 'inline-flex', gap: 6, flexWrap: 'wrap', justifyContent: 'flex-end' }}>
                      {t.status !== 'approved' && (
                        <button type="button" className="btn btn-primary" onClick={() => void onApproveTool(t.id)}>
                          Approve
                        </button>
                      )}
                      <button
                        type="button"
                        className="btn"
                        onClick={() => {
                          setTestingTool(t);
                          setTestArgsJson(JSON.stringify((t as unknown as { example_input_json?: Record<string, unknown> }).example_input_json || {}, null, 2));
                          setTestResult(null);
                        }}
                      >
                        Test API
                      </button>
                      <button
                        type="button"
                        className="btn"
                        onClick={() => {
                          setEditingTool(t);
                          setEditDesc(t.description || '');
                          setEditRisk(t.risk_level || 'read');
                          setEditConfirm(Boolean((t as unknown as { requires_confirmation?: boolean }).requires_confirmation));
                          setEditStatus(t.status || 'approved');
                          setEditGroup(t.capability_group || 'general');
                        }}
                      >
                        Edit
                      </button>
                      <button type="button" className="btn" onClick={() => onOpenEventsModal(t)}>
                        Events &amp; AI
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
              placeholder="https://api.yourdomain.com/openapi.json or swagger.yaml"
              style={{ flex: 1 }}
            />
            <button type="button" className="btn btn-primary" onClick={() => void handleFetchSwagger()} disabled={fetchingSwagger}>
              {fetchingSwagger ? 'Fetching...' : 'Fetch & List APIs'}
            </button>
          </div>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
            <label style={{ display: 'flex', gap: 8, alignItems: 'center', fontSize: 12 }}>
              <input type="checkbox" checked={allowPrivate} onChange={(e) => setAllowPrivate(e.target.checked)} />
              Allow localhost / internal network Swagger URL
            </label>
            <label style={{ fontSize: 12, cursor: 'pointer', color: '#4f46e5', fontWeight: 600 }}>
              Or upload JSON/YAML file:{' '}
              <input
                type="file"
                accept=".json,.yaml,.yml"
                onChange={(e) => void handleSwaggerFileUpload(e.target.files?.[0])}
                style={{ fontSize: 11 }}
              />
            </label>
          </div>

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

      {/* Configure Encrypted Credentials Modal */}
      <Modal title="Configure Encrypted API Credentials" open={showCredsModal} onClose={() => setShowCredsModal(false)}>
        <form onSubmit={handleSaveCredentials} style={{ display: 'grid', gap: 10 }}>
          <label style={{ fontSize: 12, fontWeight: 600 }}>API Connection</label>
          <select value={credConnId} onChange={(e) => setCredConnId(e.target.value)} required>
            {connections.map((c) => (
              <option key={c.id} value={c.id}>
                {c.name} ({c.base_url}) {c.has_credentials ? '✓ Configured' : ''}
              </option>
            ))}
          </select>
          <label style={{ fontSize: 12, fontWeight: 600 }}>Authentication Type</label>
          <select value={credAuthType} onChange={(e) => setCredAuthType(e.target.value)}>
            <option value="bearer">Bearer Token</option>
            <option value="api_key">API Key</option>
            <option value="oauth2">OAuth2 Access Token</option>
            <option value="none">None (Public)</option>
          </select>
          {credAuthType === 'api_key' && (
            <div style={{ display: 'grid', gridTemplateColumns: '1fr 120px', gap: 8 }}>
              <input value={credHeaderName} onChange={(e) => setCredHeaderName(e.target.value)} placeholder="Header / Param Name (e.g. X-API-Key)" />
              <select value={credAuthIn} onChange={(e) => setCredAuthIn(e.target.value)}>
                <option value="header">Header</option>
                <option value="query">Query</option>
              </select>
            </div>
          )}
          {credAuthType !== 'none' && (
            <input
              type="password"
              value={credToken}
              onChange={(e) => setCredToken(e.target.value)}
              placeholder="Paste API Key / Bearer Token (stored encrypted)"
              required
            />
          )}
          <button type="submit" className="btn btn-primary">Save Encrypted Credentials</button>
        </form>
      </Modal>

      {/* Test API Sandbox Modal */}
      <Modal title={`Test API: ${testingTool?.name || ''}`} open={Boolean(testingTool)} onClose={() => setTestingTool(null)}>
        <div style={{ display: 'grid', gap: 10 }}>
          <div style={{ fontSize: 12, color: '#64748b' }}>
            <code>{testingTool?.http_method} {testingTool?.path}</code>
          </div>
          <label style={{ fontSize: 12, fontWeight: 600 }}>Request Arguments (JSON)</label>
          <textarea rows={5} value={testArgsJson} onChange={(e) => setTestArgsJson(e.target.value)} style={{ fontFamily: 'monospace', fontSize: 12 }} />
          <button type="button" className="btn btn-primary" onClick={() => void handleRunTestTool()}>
            Run Sandbox Test
          </button>
          {testResult && (
            <pre style={{ background: '#0f172a', color: '#e2e8f0', padding: 10, borderRadius: 8, fontSize: 11, maxHeight: 220, overflow: 'auto' }}>
              {testResult}
            </pre>
          )}
        </div>
      </Modal>

      {/* Edit Tool Permissions & Description Modal */}
      <Modal title={`Edit Tool: ${editingTool?.name || ''}`} open={Boolean(editingTool)} onClose={() => setEditingTool(null)}>
        <form onSubmit={handleSaveEditTool} style={{ display: 'grid', gap: 10 }}>
          <label style={{ fontSize: 12, fontWeight: 600 }}>AI-Friendly Description</label>
          <textarea rows={3} value={editDesc} onChange={(e) => setEditDesc(e.target.value)} />
          <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr 1fr', gap: 8 }}>
            <div>
              <label style={{ fontSize: 12, fontWeight: 600 }}>Permission / Risk Level</label>
              <select value={editRisk} onChange={(e) => setEditRisk(e.target.value)} style={{ width: '100%' }}>
                <option value="read">Read</option>
                <option value="write">Write</option>
                <option value="sensitive">Sensitive (Confirmation)</option>
                <option value="restricted">Restricted (Blocked for AI)</option>
              </select>
            </div>
            <div>
              <label style={{ fontSize: 12, fontWeight: 600 }}>Capability Group</label>
              <select value={editGroup} onChange={(e) => setEditGroup(e.target.value)} style={{ width: '100%' }}>
                <option value="search">Search / Estimate</option>
                <option value="booking">Booking / Create</option>
                <option value="lookup">Lookup / Status</option>
                <option value="cancellation">Cancellation / Refund</option>
                <option value="payment">Payment</option>
                <option value="general">General</option>
              </select>
            </div>
            <div>
              <label style={{ fontSize: 12, fontWeight: 600 }}>Status</label>
              <select value={editStatus} onChange={(e) => setEditStatus(e.target.value)} style={{ width: '100%' }}>
                <option value="approved">Approved</option>
                <option value="pending_review">Pending Review</option>
                <option value="disabled">Disabled</option>
              </select>
            </div>
          </div>
          <label style={{ display: 'flex', gap: 8, alignItems: 'center', fontSize: 12 }}>
            <input type="checkbox" checked={editConfirm} onChange={(e) => setEditConfirm(e.target.checked)} />
            Require explicit customer confirmation before AI executes this tool
          </label>
          <button type="submit" className="btn btn-primary">Save Tool Settings</button>
        </form>
      </Modal>

      {/* Swagger Version Diff Modal */}
      <Modal title="Integration Health & Connected APIs" open={showHealthModal} onClose={() => setShowHealthModal(false)}>
        <div style={{ display: 'grid', gap: 10, maxHeight: '70vh', overflowY: 'auto' }}>
          {connections.length === 0 ? (
            <div style={{ fontSize: 13, color: '#64748b' }}>No API connections configured yet.</div>
          ) : (
            connections.map((c) => (
              <div key={c.id} style={{ border: '1px solid #e2e8f0', borderRadius: 8, padding: 10, display: 'grid', gap: 4 }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                  <strong>{c.name}</strong>
                  <span className={`badge ${c.has_credentials ? 'badge-ok' : 'badge-warn'}`}>
                    {c.auth_type === 'none' ? 'Public' : c.has_credentials ? 'Auth Configured' : 'Missing Creds'}
                  </span>
                </div>
                <div style={{ fontSize: 12, color: '#64748b' }}>{c.base_url} • Spec v{c.spec_version}</div>
                <div style={{ fontSize: 12 }}>
                  Tools: <strong>{c.tools_count ?? 0}</strong> • Approved: <strong>{c.approved_count ?? 0}</strong> • Tested Passed: <strong>{c.tested_passed_count ?? 0}</strong>
                </div>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', fontSize: 11, color: '#64748b' }}>
                  <span>Last Tested: {c.last_tested_at ? new Date(c.last_tested_at).toLocaleString() : 'Never'}</span>
                  <button type="button" className="btn" style={{ padding: '2px 8px', fontSize: 11 }} onClick={() => void handleLoadCapabilities(c.id)}>
                    Capability Graph
                  </button>
                </div>
              </div>
            ))
          )}
          {capGraph && (
            <div style={{ border: '1px solid #c7d2fe', background: '#eef2ff', borderRadius: 8, padding: 10, fontSize: 12 }}>
              <strong>Capability Graph ({Object.entries(capGraph.capability_counts).map(([k, v]) => `${k}:${v}`).join(', ')})</strong>
              <div style={{ marginTop: 6, display: 'grid', gap: 4 }}>
                {capGraph.dependencies.map((d, i) => (
                  <div key={i}>• {d.source_tool} → {d.target_tool}</div>
                ))}
              </div>
            </div>
          )}
        </div>
      </Modal>

      <Modal title="Check Swagger / OpenAPI Version Updates" open={showDiffModal} onClose={() => setShowDiffModal(false)}>
        <div style={{ display: 'grid', gap: 10, maxHeight: '75vh', overflowY: 'auto' }}>
          <select value={diffConnId} onChange={(e) => setDiffConnId(e.target.value)}>
            {connections.map((c) => (
              <option key={c.id} value={c.id}>{c.name} (v{c.spec_version})</option>
            ))}
          </select>
          <div style={{ display: 'flex', gap: 8 }}>
            <input value={diffSpecUrl} onChange={(e) => setDiffSpecUrl(e.target.value)} placeholder="Updated Swagger/OpenAPI URL" style={{ flex: 1 }} />
            <button type="button" className="btn" onClick={() => void handleRunDiff()}>Compare URL</button>
            <button type="button" className="btn btn-primary" onClick={() => void handleApplyOpenApi()}>Apply Safe Sync</button>
          </div>
          <label style={{ fontSize: 12, color: '#4f46e5', fontWeight: 600 }}>
            Or upload updated JSON/YAML spec:{' '}
            <input type="file" accept=".json,.yaml,.yml" onChange={async (e) => { const f = e.target.files?.[0]; if (f) await handleRunDiff(await f.text()); }} />
          </label>
          {diffResult && (
            <pre style={{ background: '#0f172a', color: '#e2e8f0', padding: 10, borderRadius: 8, fontSize: 11, maxHeight: 260, overflow: 'auto' }}>
              {JSON.stringify(diffResult, null, 2)}
            </pre>
          )}
        </div>
      </Modal>

      {/* Tool Execution Logs Modal */}
      <Modal title={`Tool Execution Audit Logs (${execLogs.length})`} open={showExecLogsModal} onClose={() => setShowExecLogsModal(false)}>
        <div style={{ maxHeight: '70vh', overflow: 'auto' }}>
          <table className="data-table">
            <thead>
              <tr><th>Tool</th><th>Status</th><th>Latency</th><th>Summary</th></tr>
            </thead>
            <tbody>
              {execLogs.map((l) => (
                <tr key={l.id}>
                  <td><strong>{l.tool_name}</strong></td>
                  <td><span className={`badge ${l.status === 'success' ? 'badge-ok' : 'badge-warn'}`}>{l.status}</span></td>
                  <td>{l.latency_ms}ms</td>
                  <td style={{ fontSize: 11, maxWidth: 260, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{l.response_summary}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Modal>
    </div>
  );
}
