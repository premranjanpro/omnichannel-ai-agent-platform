import { FormEvent, useState } from 'react';
import { apiRequest } from '../api';
import { MODEL_PROVIDER_PRESETS } from '../constants/modelPresets';
import Modal from '../Modal';
import { MeInfo, ModelItem } from '../types/admin';

interface ModelsPageProps {
  token: string;
  me: MeInfo;
  models: ModelItem[];
  onRefresh: () => Promise<void>;
  onNotice: (msg: string) => void;
}

export default function ModelsPage({ token, me, models, onRefresh, onNotice }: ModelsPageProps) {
  const [showAddModelModal, setShowAddModelModal] = useState(false);
  const [mDisplayName, setMDisplayName] = useState('Groq Llama 3.3 70B');
  const [mProvider, setMProvider] = useState('groq');
  const [mModelId, setMModelId] = useState('llama-3.3-70b-versatile');
  const [mBaseUrl, setMBaseUrl] = useState('https://api.groq.com/openai/v1');
  const [mApiKey, setMApiKey] = useState('');
  const [mIsGlobal, setMIsGlobal] = useState(false);
  const [mIsPublic, setMIsPublic] = useState(true);

  async function handleAddModel(e: FormEvent) {
    e.preventDefault();
    if (!mDisplayName || !mModelId) return;
    const endpoint = mIsGlobal && me.is_superadmin ? '/api/v1/admin/models' : '/api/v1/models';
    await apiRequest(
      endpoint,
      {
        method: 'POST',
        body: JSON.stringify({
          display_name: mDisplayName,
          provider: mProvider,
          model_id: mModelId,
          base_url: mBaseUrl,
          api_key: mApiKey,
          ...(mIsGlobal && me.is_superadmin ? { is_public: mIsPublic } : {}),
        }),
      },
      token,
    );
    setMDisplayName('');
    setMApiKey('');
    setShowAddModelModal(false);
    onNotice('AI Model added!');
    await onRefresh();
  }

  return (
    <div>
      <div className="page-header">
        <div>
          <h2 style={{ margin: 0, fontSize: 20 }}>AI Model Studio ({models.length})</h2>
          <div style={{ fontSize: 12, color: '#64748b' }}>Global &amp; Tenant BYOK Models (OpenAI, Groq, Gemini, Anthropic, Local Ollama/vLLM)</div>
        </div>
        <button className="btn-primary" onClick={() => setShowAddModelModal(true)}>+ Add AI Model</button>
      </div>
      <div className="card" style={{ padding: 0, overflow: 'hidden' }}>
        <table className="data-table">
          <thead>
            <tr><th>Scope</th><th>Display Name</th><th>Provider</th><th>Model ID</th><th>Endpoint</th><th style={{ textAlign: 'right' }}>Action</th></tr>
          </thead>
          <tbody>
            {models.map((m) => (
              <tr key={m.id}>
                <td><span className="badge">{m.scope}</span></td>
                <td><strong>{m.display_name}</strong></td>
                <td>{m.provider}</td>
                <td><code>{m.model_id}</code></td>
                <td><code>{m.base_url || 'Default'}</code></td>
                <td style={{ textAlign: 'right' }}>
                  <div style={{ display: 'inline-flex', gap: 6, flexWrap: 'wrap', justifyContent: 'flex-end' }}>
                    {me.is_superadmin && m.scope === 'global' && (
                      <button
                        type="button"
                        className="btn"
                        style={{ padding: '4px 8px', fontSize: 11.5 }}
                        onClick={async () => {
                          await apiRequest(`/api/v1/admin/models/${m.id}`, { method: 'PATCH', body: JSON.stringify({ is_public: !m.is_public }) }, token);
                          await onRefresh();
                        }}
                      >
                        {m.is_public ? 'Public ✓' : 'Private'}
                      </button>
                    )}
                    {((me.is_superadmin && m.scope === 'global') || m.scope === 'tenant_byok') && (
                      <button
                        type="button"
                        className="btn"
                        style={{ padding: '4px 8px', fontSize: 11.5 }}
                        onClick={async () => {
                          const url = me.is_superadmin && m.scope === 'global' ? `/api/v1/admin/models/${m.id}` : `/api/v1/models/${m.id}`;
                          await apiRequest(url, { method: 'PATCH', body: JSON.stringify({ is_active: !(m.is_active ?? true) }) }, token);
                          await onRefresh();
                        }}
                      >
                        {(m.is_active ?? true) ? 'Active' : 'Inactive'}
                      </button>
                    )}
                    <button
                      type="button"
                      className="btn btn-primary"
                      style={{ padding: '4px 10px', fontSize: 12 }}
                      onClick={async () => {
                        try {
                          const res = await apiRequest<{ updated_agents: number; model_id: string }>(
                            `/api/v1/models/${m.id}/set-default`,
                            { method: 'POST' },
                            token,
                          );
                          onNotice(`Activated ${res.model_id} across ${res.updated_agents} agent(s)!`);
                          await onRefresh();
                        } catch (err) {
                          onNotice(err instanceof Error ? err.message : 'Failed to activate model');
                        }
                      }}
                    >
                      Set Active Default
                    </button>
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <Modal title="Add AI Model (Auto-Config)" open={showAddModelModal} onClose={() => setShowAddModelModal(false)}>
        <form onSubmit={handleAddModel} style={{ display: 'grid', gap: 10 }}>
          <label style={{ fontSize: 12, fontWeight: 600 }}>1. Select AI Provider</label>
          <select
            value={mProvider}
            onChange={(e) => {
              const p = e.target.value;
              const preset = MODEL_PROVIDER_PRESETS[p];
              setMProvider(p);
              if (preset) {
                setMBaseUrl(preset.baseUrl);
                setMModelId(preset.models[0] || '');
                setMDisplayName(`${preset.label.split(' ')[0]} ${preset.models[0] || ''}`.trim());
              }
            }}
          >
            {Object.entries(MODEL_PROVIDER_PRESETS).map(([key, val]) => (
              <option key={key} value={key}>{val.label}</option>
            ))}
          </select>

          <label style={{ fontSize: 12, fontWeight: 600 }}>2. Select Model</label>
          <select
            value={(MODEL_PROVIDER_PRESETS[mProvider]?.models || []).includes(mModelId) ? mModelId : '__custom__'}
            onChange={(e) => {
              if (e.target.value !== '__custom__') {
                setMModelId(e.target.value);
                const pLabel = MODEL_PROVIDER_PRESETS[mProvider]?.label.split(' ')[0] || mProvider;
                setMDisplayName(`${pLabel} ${e.target.value}`);
              }
            }}
          >
            {(MODEL_PROVIDER_PRESETS[mProvider]?.models || []).map((mid) => (
              <option key={mid} value={mid}>{mid}</option>
            ))}
            <option value="__custom__">Custom Model ID...</option>
          </select>
          {!(MODEL_PROVIDER_PRESETS[mProvider]?.models || []).includes(mModelId) && (
            <input value={mModelId} onChange={(e) => setMModelId(e.target.value)} placeholder="Enter custom model ID" required />
          )}

          <label style={{ fontSize: 12, fontWeight: 600 }}>3. Base URL (Auto-filled)</label>
          <input value={mBaseUrl} onChange={(e) => setMBaseUrl(e.target.value)} placeholder="API Base URL" />

          <label style={{ fontSize: 12, fontWeight: 600 }}>4. Display Name</label>
          <input value={mDisplayName} onChange={(e) => setMDisplayName(e.target.value)} placeholder="Display Name" required />

          <label style={{ fontSize: 12, fontWeight: 600 }}>5. Paste API Key (Encrypted in Vault)</label>
          <input type="password" value={mApiKey} onChange={(e) => setMApiKey(e.target.value)} placeholder="Paste provider API key (optional for local Ollama)" />
          {me.is_superadmin && (
            <div style={{ display: 'grid', gap: 6 }}>
              <label style={{ fontSize: 13, display: 'flex', gap: 6, alignItems: 'center' }}>
                <input type="checkbox" checked={mIsGlobal} onChange={(e) => setMIsGlobal(e.target.checked)} /> Save as Global Platform Model
              </label>
              {mIsGlobal && (
                <label style={{ fontSize: 12.5, display: 'flex', gap: 6, alignItems: 'center', marginLeft: 18 }}>
                  <input type="checkbox" checked={mIsPublic} onChange={(e) => setMIsPublic(e.target.checked)} /> Make Public for All Tenants
                </label>
              )}
            </div>
          )}
          <button type="submit" className="btn-primary">Save AI Model</button>
        </form>
      </Modal>
    </div>
  );
}

