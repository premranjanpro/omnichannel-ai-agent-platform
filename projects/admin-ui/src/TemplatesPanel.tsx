import { FormEvent, useState } from 'react';
import { apiRequest } from './api';
import Modal from './Modal';
import { WaChannelItem } from './WhatsAppPanel';

export interface WaTemplateItem {
  id: string;
  name: string;
  category: string;
  language?: string;
  body_text: string;
  status?: string;
}

export default function TemplatesPanel({
  token,
  channels,
  templates,
  onRefresh,
}: {
  token: string;
  channels: WaChannelItem[];
  templates: WaTemplateItem[];
  onRefresh: () => Promise<void>;
}) {
  const [notice, setNotice] = useState('');
  const [showCreate, setShowCreate] = useState(false);
  const [channelId, setChannelId] = useState(channels[0]?.id || '');
  const [name, setName] = useState('');
  const [category, setCategory] = useState('UTILITY');
  const [bodyText, setBodyText] = useState('');

  async function loadDefaults() {
    try {
      const created = await apiRequest<WaTemplateItem[]>(
        '/api/v1/channels/whatsapp/templates/seed-defaults',
        { method: 'POST' },
        token
      );
      setNotice(`Loaded ${created.length} default WhatsApp templates!`);
      await onRefresh();
    } catch (err) {
      setNotice(`Error: ${(err as Error).message}`);
    }
  }

  async function handleCreate(e: FormEvent) {
    e.preventDefault();
    const targetCh = channelId || channels[0]?.id;
    if (!targetCh) {
      setNotice('Connect a WhatsApp number first.');
      return;
    }
    await apiRequest(
      '/api/v1/channels/whatsapp/templates',
      {
        method: 'POST',
        body: JSON.stringify({
          channel_id: targetCh,
          name,
          category,
          language: 'en',
          body_text: bodyText,
        }),
      },
      token
    );
    setName('');
    setBodyText('');
    setShowCreate(false);
    setNotice('WhatsApp template created!');
    await onRefresh();
  }

  return (
    <div>
      <div className="page-header">
        <div>
          <h2 style={{ margin: 0, fontSize: 20 }}>WhatsApp Message Templates ({templates.length})</h2>
          <div style={{ fontSize: 12, color: '#64748b' }}>Pre-approved templates for welcome greetings, bookings, payment reminders &amp; OTPs</div>
        </div>
        <div style={{ display: 'flex', gap: 8 }}>
          <button onClick={() => void loadDefaults()}>Load 4 Default Templates</button>
          <button className="btn-primary" onClick={() => setShowCreate(true)}>+ Create Template</button>
        </div>
      </div>

      {notice && (
        <div style={{ padding: 10, marginBottom: 14, borderRadius: 10, background: '#eef2ff', color: '#3730a3', fontSize: 13 }}>
          {notice}
        </div>
      )}

      <div className="card" style={{ padding: 0, overflow: 'hidden' }}>
        <table className="data-table">
          <thead>
            <tr><th>Template Name</th><th>Category</th><th>Message Body</th><th>Status</th></tr>
          </thead>
          <tbody>
            {templates.length === 0 ? (
              <tr><td colSpan={4} style={{ textAlign: 'center', color: '#64748b', padding: 24 }}>No templates yet. Click &quot;Load 4 Default Templates&quot; or &quot;+ Create Template&quot;.</td></tr>
            ) : templates.map((t) => (
              <tr key={t.id}>
                <td><code>{t.name}</code></td>
                <td><span className="badge">{t.category}</span></td>
                <td>{t.body_text}</td>
                <td><span className="badge badge-ok">{t.status || 'approved'}</span></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <Modal title="Create Meta WhatsApp Template" open={showCreate} onClose={() => setShowCreate(false)}>
        <form onSubmit={handleCreate} style={{ display: 'grid', gap: 10 }}>
          <select value={channelId || channels[0]?.id || ''} onChange={(e) => setChannelId(e.target.value)} required>
            <option value="">-- Select WhatsApp Channel --</option>
            {channels.map((c) => <option key={c.id} value={c.id}>{c.phone_number_id}</option>)}
          </select>
          <input value={name} onChange={(e) => setName(e.target.value)} placeholder="template_name (lowercase_underscore)" required />
          <select value={category} onChange={(e) => setCategory(e.target.value)}>
            <option value="UTILITY">UTILITY</option>
            <option value="MARKETING">MARKETING</option>
            <option value="AUTHENTICATION">AUTHENTICATION</option>
          </select>
          <textarea rows={3} value={bodyText} onChange={(e) => setBodyText(e.target.value)} placeholder="Hi {{1}}, your booking #{{2}} is confirmed!" required />
          <button type="submit" className="btn-primary">Save Template</button>
        </form>
      </Modal>
    </div>
  );
}
