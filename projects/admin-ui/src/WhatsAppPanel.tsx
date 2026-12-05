import { FormEvent, useState } from 'react';
import { apiRequest } from './api';
import Modal from './Modal';

export interface WaChannelItem {
  id: string;
  phone_number_id: string;
  waba_id?: string;
  status?: string;
}

export default function WhatsAppPanel({
  token,
  selectedAgentId,
  channels,
  onRefresh,
}: {
  token: string;
  selectedAgentId: string;
  channels: WaChannelItem[];
  onRefresh: () => Promise<void>;
}) {
  const [notice, setNotice] = useState('');
  const [showConnectModal, setShowConnectModal] = useState(false);
  const [connectMode, setConnectMode] = useState<'manual' | 'embedded'>('manual');
  const [wabaId, setWabaId] = useState('');
  const [phoneId, setPhoneId] = useState('');
  const [accessToken, setAccessToken] = useState('');
  const [appSecret, setAppSecret] = useState('');
  const [verifyToken, setVerifyToken] = useState('agentos_verify');
  const [oauthCode, setOauthCode] = useState('');

  async function handleConnect(e: FormEvent) {
    e.preventDefault();
    if (!selectedAgentId) {
      setNotice('Please select or create an AI Agent first.');
      return;
    }
    if (connectMode === 'embedded') {
      const res = await apiRequest<{ webhook_url: string }>(
        '/api/v1/channels/whatsapp/embedded-signup',
        {
          method: 'POST',
          body: JSON.stringify({
            agent_id: selectedAgentId,
            code: oauthCode,
            waba_id: wabaId,
            phone_number_id: phoneId,
          }),
        },
        token
      );
      setNotice(`1-Click WhatsApp connected! Webhook: ${res.webhook_url}`);
    } else {
      const res = await apiRequest<{ webhook_url: string }>(
        '/api/v1/channels/whatsapp/connect',
        {
          method: 'POST',
          body: JSON.stringify({
            agent_id: selectedAgentId,
            waba_id: wabaId,
            phone_number_id: phoneId,
            access_token: accessToken,
            app_secret: appSecret,
            verify_token: verifyToken,
          }),
        },
        token
      );
      setNotice(`WhatsApp connected! Webhook: ${res.webhook_url}`);
    }
    setShowConnectModal(false);
    await onRefresh();
  }

  async function testHealth(channelId: string) {
    const res = await apiRequest<{ healthy: boolean; summary?: string; field?: string }>(
      `/api/v1/channels/whatsapp/${channelId}/test-health`,
      { method: 'POST' },
      token
    );
    setNotice(res.healthy ? 'WhatsApp Channel is Healthy!' : `Meta Error (${res.field || 'check'}): ${res.summary}`);
  }

  return (
    <div>
      <div className="page-header">
        <div>
          <h2 style={{ margin: 0, fontSize: 20 }}>WhatsApp Cloud API ({channels.length})</h2>
          <div style={{ fontSize: 12, color: '#64748b' }}>Connect Meta WhatsApp via 1-Click Signup or Manual Keys &amp; test webhook health</div>
        </div>
        <button className="btn-primary" onClick={() => setShowConnectModal(true)}>+ Connect WhatsApp</button>
      </div>

      {notice && (
        <div style={{ padding: 10, marginBottom: 14, borderRadius: 10, background: '#eef2ff', color: '#3730a3', fontSize: 13 }}>
          {notice}
        </div>
      )}

      <div className="card" style={{ padding: 0, overflow: 'hidden' }}>
        <table className="data-table">
          <thead>
            <tr><th>Phone Number ID</th><th>WABA ID</th><th>Status</th><th>Actions</th></tr>
          </thead>
          <tbody>
            {channels.length === 0 ? (
              <tr><td colSpan={4} style={{ textAlign: 'center', color: '#64748b', padding: 24 }}>No WhatsApp numbers connected yet. Click &quot;+ Connect WhatsApp&quot;.</td></tr>
            ) : channels.map((c) => (
              <tr key={c.id}>
                <td><strong>{c.phone_number_id}</strong></td>
                <td><code>{c.waba_id || '-'}</code></td>
                <td><span className="badge badge-ok">{c.status || 'active'}</span></td>
                <td><button onClick={() => void testHealth(c.id)}>Test Meta Health</button></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <Modal title="Connect Meta WhatsApp Business" open={showConnectModal} onClose={() => setShowConnectModal(false)}>
        <div style={{ display: 'flex', gap: 8, marginBottom: 12 }}>
          <button type="button" className={connectMode === 'manual' ? 'btn-primary' : ''} style={{ flex: 1 }} onClick={() => setConnectMode('manual')}>
            Manual Credentials
          </button>
          <button type="button" className={connectMode === 'embedded' ? 'btn-primary' : ''} style={{ flex: 1 }} onClick={() => setConnectMode('embedded')}>
            1-Click Embedded Signup
          </button>
        </div>
        <form onSubmit={handleConnect} style={{ display: 'grid', gap: 10 }}>
          <input value={wabaId} onChange={(e) => setWabaId(e.target.value)} placeholder="WABA ID" required />
          <input value={phoneId} onChange={(e) => setPhoneId(e.target.value)} placeholder="Phone Number ID" required />
          {connectMode === 'embedded' ? (
            <input value={oauthCode} onChange={(e) => setOauthCode(e.target.value)} placeholder="Meta Embedded Signup OAuth Code" required />
          ) : (
            <>
              <input type="password" value={accessToken} onChange={(e) => setAccessToken(e.target.value)} placeholder="Permanent Access Token" required />
              <input type="password" value={appSecret} onChange={(e) => setAppSecret(e.target.value)} placeholder="Meta App Secret" required />
              <input value={verifyToken} onChange={(e) => setVerifyToken(e.target.value)} placeholder="Webhook Verify Token" required />
            </>
          )}
          <button type="submit" className="btn-primary">Save WhatsApp Channel</button>
        </form>
      </Modal>
    </div>
  );
}
