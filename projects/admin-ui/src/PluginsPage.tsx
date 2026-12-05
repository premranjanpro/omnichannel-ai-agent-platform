import { FormEvent, useMemo, useState } from 'react';
import McpHubCard from './McpHubCard';
import Modal from './Modal';
import { MarketplacePluginItem } from './PluginsApisPanel';

export default function PluginsPage({
  token,
  onNotice,
  marketplace,
  onConnectGoogle,
  installPluginId,
  setInstallPluginId,
  pluginCredsJson,
  setPluginCredsJson,
  onInstallPlugin,
}: {
  token: string;
  onNotice: (msg: string) => void;
  marketplace: MarketplacePluginItem[];
  onConnectGoogle: () => Promise<void>;
  installPluginId: string;
  setInstallPluginId: (v: string) => void;
  pluginCredsJson: string;
  setPluginCredsJson: (v: string) => void;
  onInstallPlugin: (e: FormEvent) => Promise<void>;
}) {
  const [search, setSearch] = useState('');
  const [category, setCategory] = useState('ALL');
  const [connectTarget, setConnectTarget] = useState<MarketplacePluginItem | null>(null);
  const [fieldValues, setFieldValues] = useState<Record<string, string>>({});

  const categories = useMemo(() => {
    const cats = new Set<string>(['ALL']);
    marketplace.forEach((p) => {
      if (p.category) cats.add(p.category.toUpperCase());
    });
    return Array.from(cats);
  }, [marketplace]);

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    return marketplace.filter((p) => {
      if (category !== 'ALL' && p.category.toUpperCase() !== category) return false;
      if (!q) return true;
      return (
        p.name.toLowerCase().includes(q) ||
        p.description.toLowerCase().includes(q) ||
        p.category.toLowerCase().includes(q)
      );
    });
  }, [marketplace, search, category]);

  function openConnectModal(plugin: MarketplacePluginItem) {
    setConnectTarget(plugin);
    setInstallPluginId(plugin.plugin_id);
    const init: Record<string, string> = {};
    plugin.credential_fields.forEach((f) => {
      init[f] = '';
    });
    setFieldValues(init);
    setPluginCredsJson(JSON.stringify(init, null, 2));
  }

  function updateField(field: string, val: string) {
    const next = { ...fieldValues, [field]: val };
    setFieldValues(next);
    setPluginCredsJson(JSON.stringify(next, null, 2));
  }

  return (
    <div style={{ display: 'grid', gap: 16 }}>
      <div className="page-header">
        <div>
          <h2 className="page-title">Plugins &amp; OAuth Integrations ({marketplace.length})</h2>
          <p className="page-subtitle">
            Connect Google Calendar, Gmail, Twilio, HubSpot, Zoho, Razorpay, Stripe, Shopify, Slack &amp; Webhooks into your encrypted tenant vault.
          </p>
        </div>
        <button type="button" className="btn btn-primary" onClick={() => void onConnectGoogle()}>
          1-Click Google (Cal &amp; Gmail)
        </button>
      </div>

      <div className="card" style={{ padding: '12px 14px', display: 'flex', gap: 10, flexWrap: 'wrap', alignItems: 'center', justifyContent: 'space-between' }}>
        <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
          {categories.map((cat) => (
            <button
              key={cat}
              type="button"
              className={`btn ${category === cat ? 'btn-primary' : ''}`}
              style={{ padding: '5px 11px', fontSize: 12 }}
              onClick={() => setCategory(cat)}
            >
              {cat === 'ALL' ? `All (${marketplace.length})` : cat}
            </button>
          ))}
        </div>
        <input
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          placeholder="Search plugins (CRM, Email, Payments, Calendar)..."
          style={{ minWidth: 260 }}
        />
      </div>

      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(280px, 1fr))', gap: 14 }}>
        {filtered.map((p) => (
          <div
            key={p.plugin_id}
            className="card"
            style={{ display: 'flex', flexDirection: 'column', justifyContent: 'space-between', gap: 12 }}
          >
            <div>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8, marginBottom: 6 }}>
                <strong style={{ fontSize: 15 }}>{p.name}</strong>
                <span className="badge" style={{ textTransform: 'uppercase', fontSize: 10 }}>{p.category}</span>
              </div>
              <p style={{ margin: 0, fontSize: 12.5, color: '#475569', lineHeight: 1.45 }}>{p.description}</p>
            </div>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', paddingTop: 8, borderTop: '1px solid #f1f5f9' }}>
              <span style={{ fontSize: 11, color: '#64748b' }}>
                {p.credential_fields.length} credential field(s)
              </span>
              <button type="button" className="btn btn-primary" onClick={() => openConnectModal(p)}>
                Configure &amp; Connect
              </button>
            </div>
          </div>
        ))}
      </div>

      <Modal
        title={connectTarget ? `Connect ${connectTarget.name}` : 'Connect Plugin'}
        open={Boolean(connectTarget)}
        onClose={() => setConnectTarget(null)}
      >
        {connectTarget && (
          <form
            onSubmit={async (e) => {
              await onInstallPlugin(e);
              setConnectTarget(null);
            }}
            style={{ display: 'grid', gap: 12 }}
          >
            <div style={{ fontSize: 12.5, color: '#475569' }}>{connectTarget.description}</div>
            {connectTarget.credential_fields.map((field) => (
              <div key={field}>
                <label style={{ fontSize: 12, fontWeight: 600 }}>{field}</label>
                <input
                  value={fieldValues[field] || ''}
                  onChange={(e) => updateField(field, e.target.value)}
                  placeholder={`Enter ${field}`}
                  style={{ width: '100%' }}
                  required
                />
              </div>
            ))}
            <input type="hidden" value={installPluginId} />
            <input type="hidden" value={pluginCredsJson} />
            <div style={{ display: 'flex', gap: 8, justifyContent: 'flex-end' }}>
              <button type="button" onClick={() => setConnectTarget(null)}>Cancel</button>
              <button type="submit" className="btn btn-primary">Save Encrypted Credentials</button>
            </div>
          </form>
        )}
      </Modal>

      <McpHubCard token={token} onNotice={onNotice} />
    </div>
  );
}
