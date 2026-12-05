import { FormEvent, useState } from 'react';
import { apiRequest } from './api';
import Modal from './Modal';
import { ApiToolItem } from './PluginsApisPanel';

export interface ApiConnectionItem {
  id: string;
  name: string;
  base_url: string;
  auth_type: string;
  auth_header_name: string | null;
  auth_in: string;
  has_credentials: boolean;
  spec_version: string;
}

export function CredentialsModal({
  open,
  onClose,
  token,
  connections,
  onNotice,
}: {
  open: boolean;
  onClose: () => void;
  token: string;
  connections: ApiConnectionItem[];
  onNotice: (msg: string) => void;
}) {
  const [credConnId, setCredConnId] = useState(connections[0]?.id || '');
  const [credAuthType, setCredAuthType] = useState('bearer');
  const [credHeaderName, setCredHeaderName] = useState('X-API-Key');
  const [credAuthIn, setCredAuthIn] = useState('header');
  const [credToken, setCredToken] = useState('');
  const [tokenUrl, setTokenUrl] = useState('');
  const [clientId, setClientId] = useState('');
  const [clientSecret, setClientSecret] = useState('');

  async function handleSave(e: FormEvent) {
    e.preventDefault();
    const targetId = credConnId || connections[0]?.id;
    if (!targetId) return;
    try {
      await apiRequest(
        `/api/v1/tools/connections/${targetId}/credentials`,
        {
          method: 'PUT',
          body: JSON.stringify({
            auth_type: credAuthType,
            auth_header_name: credAuthType === 'api_key' ? credHeaderName : undefined,
            auth_in: credAuthIn,
            token: credAuthType === 'bearer' || credAuthType === 'oauth2' ? credToken : undefined,
            api_key: credAuthType === 'api_key' ? credToken : undefined,
            token_url: credAuthType === 'oauth2' && tokenUrl ? tokenUrl : undefined,
            client_id: credAuthType === 'oauth2' && clientId ? clientId : undefined,
            client_secret: credAuthType === 'oauth2' && clientSecret ? clientSecret : undefined,
          }),
        },
        token
      );
      onNotice('Encrypted API credentials saved to tenant vault.');
      setCredToken('');
      onClose();
    } catch (err) {
      onNotice(err instanceof Error ? err.message : 'Failed to save credentials');
    }
  }

  return (
    <Modal title="Configure Encrypted API Credentials" open={open} onClose={onClose}>
      <form onSubmit={handleSave} style={{ display: 'grid', gap: 10 }}>
        <label style={{ fontSize: 12, fontWeight: 600 }}>API Connection</label>
        <select value={credConnId || connections[0]?.id || ''} onChange={(e) => setCredConnId(e.target.value)} required>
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
          <option value="oauth2">OAuth2 (with Auto-Refresh)</option>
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
        {credAuthType === 'oauth2' && (
          <div style={{ display: 'grid', gap: 8 }}>
            <input value={tokenUrl} onChange={(e) => setTokenUrl(e.target.value)} placeholder="OAuth2 Token URL (https://...)" />
            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 8 }}>
              <input value={clientId} onChange={(e) => setClientId(e.target.value)} placeholder="Client ID" />
              <input type="password" value={clientSecret} onChange={(e) => setClientSecret(e.target.value)} placeholder="Client Secret" />
            </div>
          </div>
        )}
        {credAuthType !== 'none' && (
          <input
            type="password"
            value={credToken}
            onChange={(e) => setCredToken(e.target.value)}
            placeholder="Paste API Key / Bearer / Access Token (stored encrypted)"
            required={credAuthType !== 'oauth2'}
          />
        )}
        <button type="submit" className="btn btn-primary">Save Encrypted Credentials</button>
      </form>
    </Modal>
  );
}

export function TestToolModal({
  tool,
  onClose,
  token,
}: {
  tool: ApiToolItem | null;
  onClose: () => void;
  token: string;
}) {
  const [argsJson, setArgsJson] = useState(
    JSON.stringify(tool?.example_input_json || {}, null, 2)
  );
  const [result, setResult] = useState<string | null>(null);

  async function handleRun() {
    if (!tool) return;
    setResult('Running...');
    try {
      const parsed = JSON.parse(argsJson || '{}');
      const res = await apiRequest<Record<string, unknown>>(
        `/api/v1/tools/${tool.id}/test`,
        { method: 'POST', body: JSON.stringify({ arguments: parsed }) },
        token
      );
      setResult(JSON.stringify(res, null, 2));
    } catch (err) {
      setResult(err instanceof Error ? err.message : 'Test failed');
    }
  }

  return (
    <Modal title={`Test API: ${tool?.name || ''}`} open={Boolean(tool)} onClose={onClose}>
      <div style={{ display: 'grid', gap: 10 }}>
        <div style={{ fontSize: 12, color: '#64748b' }}>
          <code>{tool?.http_method} {tool?.path}</code>
        </div>
        <label style={{ fontSize: 12, fontWeight: 600 }}>Request Arguments (JSON)</label>
        <textarea rows={5} value={argsJson} onChange={(e) => setArgsJson(e.target.value)} style={{ fontFamily: 'monospace', fontSize: 12 }} />
        <button type="button" className="btn btn-primary" onClick={() => void handleRun()}>
          Run Sandbox Test
        </button>
        {result && (
          <pre style={{ background: '#0f172a', color: '#e2e8f0', padding: 10, borderRadius: 8, fontSize: 11, maxHeight: 220, overflow: 'auto' }}>
            {result}
          </pre>
        )}
      </div>
    </Modal>
  );
}
