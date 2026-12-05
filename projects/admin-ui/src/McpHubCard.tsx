import { FormEvent, useEffect, useState } from 'react';
import { apiRequest } from './api';
import Modal from './Modal';

interface McpServerItem {
  id: string;
  name: string;
  transport_type: string;
  server_url: string;
  health_status: string;
  circuit_state: string;
  avg_latency_ms: number;
  schema_version: string;
  tools_count: number;
  resources_count: number;
  prompts_count: number;
}

interface FederatedCatalog {
  servers_count: number;
  tools: { server_id: string; server_name: string; fq_name: string; name: string; description: string; permission: string; requires_confirmation: boolean; enabled: boolean }[];
  resources: { server_id: string; server_name: string; uri: string; name: string; description: string; mime_type: string }[];
  prompts: { server_id: string; server_name: string; name: string; description: string }[];
}

export default function McpHubCard({
  token,
  onNotice,
}: {
  token: string;
  onNotice: (msg: string) => void;
}) {
  const [servers, setServers] = useState<McpServerItem[]>([]);
  const [catalog, setCatalog] = useState<FederatedCatalog | null>(null);
  const [tab, setTab] = useState<'servers' | 'tools' | 'resources' | 'prompts'>('servers');
  const [showAdd, setShowAdd] = useState(false);
  const [name, setName] = useState('');
  const [transport, setTransport] = useState('streamable_http');
  const [serverUrl, setServerUrl] = useState('');
  const [bearerToken, setBearerToken] = useState('');
  const [allowPrivate, setAllowPrivate] = useState(true);

  async function loadAll() {
    try {
      const [s, c] = await Promise.all([
        apiRequest<McpServerItem[]>('/api/v1/mcp/servers', {}, token),
        apiRequest<FederatedCatalog>('/api/v1/mcp/catalog', {}, token),
      ]);
      setServers(s);
      setCatalog(c);
    } catch {
      // ignore initial load error
    }
  }

  useEffect(() => {
    void loadAll();
  }, [token]);

  async function handleConnect(e: FormEvent) {
    e.preventDefault();
    try {
      await apiRequest(
        '/api/v1/mcp/servers',
        {
          method: 'POST',
          body: JSON.stringify({
            name: name.trim(),
            transport_type: transport,
            server_url: serverUrl.trim(),
            allow_private_network: allowPrivate,
            bearer_token: bearerToken.trim() || undefined,
          }),
        },
        token
      );
      onNotice(`Connected MCP server "${name}".`);
      setShowAdd(false);
      setName('');
      setServerUrl('');
      setBearerToken('');
      await loadAll();
    } catch (err) {
      onNotice(err instanceof Error ? err.message : 'Failed to connect MCP server');
    }
  }

  async function handleRefresh(serverId: string) {
    try {
      const res = await apiRequest<{ status: string; tools_count?: number }>(`/api/v1/mcp/servers/${serverId}/refresh`, { method: 'POST' }, token);
      onNotice(`MCP health check: ${res.status} (${res.tools_count ?? 0} tools).`);
      await loadAll();
    } catch (err) {
      onNotice(err instanceof Error ? err.message : 'Health check failed');
    }
  }

  async function handleTogglePolicy(t: FederatedCatalog['tools'][number]) {
    try {
      await apiRequest(
        `/api/v1/mcp/servers/${t.server_id}/policy`,
        {
          method: 'PATCH',
          body: JSON.stringify({
            tool_name: t.name,
            permission: t.requires_confirmation ? 'read' : 'sensitive',
            requires_confirmation: !t.requires_confirmation,
            enabled: t.enabled,
          }),
        },
        token
      );
      await loadAll();
    } catch (err) {
      onNotice(err instanceof Error ? err.message : 'Failed to update MCP policy');
    }
  }

  return (
    <div className="card" style={{ display: 'grid', gap: 12 }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 8 }}>
        <div>
          <h3 style={{ margin: 0 }}>Enterprise MCP Hub &amp; Tool Federation</h3>
          <div style={{ fontSize: 12, color: '#64748b' }}>
            {servers.length} server(s) · {catalog?.tools.length || 0} tools · {catalog?.resources.length || 0} resources · {catalog?.prompts.length || 0} prompts
          </div>
        </div>
        <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
          {(['servers', 'tools', 'resources', 'prompts'] as const).map((k) => (
            <button key={k} type="button" className={`btn ${tab === k ? 'btn-primary' : ''}`} onClick={() => setTab(k)} style={{ textTransform: 'capitalize' }}>
              {k}
            </button>
          ))}
          <button type="button" className="btn btn-primary" onClick={() => setShowAdd(true)}>
            + Connect MCP Server
          </button>
        </div>
      </div>

      {tab === 'servers' && (
        <table className="data-table">
          <thead>
            <tr><th>Server</th><th>Transport</th><th>Health / Circuit</th><th>Discovered</th><th>Latency</th><th style={{ textAlign: 'right' }}>Actions</th></tr>
          </thead>
          <tbody>
            {servers.length === 0 ? (
              <tr><td colSpan={6} style={{ textAlign: 'center', color: '#64748b' }}>No MCP servers connected yet.</td></tr>
            ) : (
              servers.map((s) => (
                <tr key={s.id}>
                  <td><strong>{s.name}</strong><div style={{ fontSize: 11, color: '#64748b' }}>v{s.schema_version} · {s.server_url}</div></td>
                  <td><code>{s.transport_type}</code></td>
                  <td>
                    <span className={`badge ${s.health_status === 'healthy' ? 'badge-ok' : 'badge-warn'}`}>
                      {s.health_status} ({s.circuit_state})
                    </span>
                  </td>
                  <td>{s.tools_count}T / {s.resources_count}R / {s.prompts_count}P</td>
                  <td>{s.avg_latency_ms}ms</td>
                  <td style={{ textAlign: 'right' }}>
                    <button type="button" className="btn" onClick={() => void handleRefresh(s.id)}>Refresh &amp; Health</button>
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      )}

      {tab === 'tools' && (
        <table className="data-table">
          <thead><tr><th>Federated Tool</th><th>Server</th><th>Policy</th><th>Confirmation</th></tr></thead>
          <tbody>
            {(catalog?.tools || []).map((t) => (
              <tr key={`${t.server_id}-${t.name}`}>
                <td><strong>{t.fq_name}</strong><div style={{ fontSize: 11, color: '#64748b' }}>{t.description}</div></td>
                <td>{t.server_name}</td>
                <td><span className="badge">{t.permission}</span></td>
                <td>
                  <button type="button" className="btn" onClick={() => void handleTogglePolicy(t)}>
                    {t.requires_confirmation ? 'Required (Toggle)' : 'Auto (Toggle)'}
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}

      {tab === 'resources' && (
        <table className="data-table">
          <thead><tr><th>Resource Name</th><th>URI</th><th>Server</th><th>MIME</th></tr></thead>
          <tbody>
            {(catalog?.resources || []).map((r) => (
              <tr key={`${r.server_id}-${r.uri}`}>
                <td><strong>{r.name}</strong></td>
                <td><code>{r.uri}</code></td>
                <td>{r.server_name}</td>
                <td>{r.mime_type}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}

      {tab === 'prompts' && (
        <table className="data-table">
          <thead><tr><th>Prompt Template</th><th>Server</th><th>Description</th></tr></thead>
          <tbody>
            {(catalog?.prompts || []).map((p) => (
              <tr key={`${p.server_id}-${p.name}`}>
                <td><strong>{p.name}</strong></td>
                <td>{p.server_name}</td>
                <td>{p.description}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}

      <Modal title="Connect Enterprise MCP Server" open={showAdd} onClose={() => setShowAdd(false)}>
        <form onSubmit={handleConnect} style={{ display: 'grid', gap: 10 }}>
          <input value={name} onChange={(e) => setName(e.target.value)} placeholder="Server Name (e.g. Booking MCP)" required />
          <select value={transport} onChange={(e) => setTransport(e.target.value)}>
            <option value="streamable_http">Streamable HTTP</option>
            <option value="sse">Legacy SSE</option>
            <option value="stdio">STDIO Subprocess</option>
          </select>
          <input value={serverUrl} onChange={(e) => setServerUrl(e.target.value)} placeholder="https://mcp.example.com/mcp or stdio command" required />
          <input type="password" value={bearerToken} onChange={(e) => setBearerToken(e.target.value)} placeholder="Optional Bearer Token (encrypted)" />
          <label style={{ display: 'flex', gap: 8, alignItems: 'center', fontSize: 12 }}>
            <input type="checkbox" checked={allowPrivate} onChange={(e) => setAllowPrivate(e.target.checked)} />
            Allow internal / localhost MCP server
          </label>
          <button type="submit" className="btn btn-primary">Connect &amp; Discover Capabilities</button>
        </form>
      </Modal>
    </div>
  );
}
