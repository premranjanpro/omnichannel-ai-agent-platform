import { FormEvent, useCallback, useEffect, useState } from 'react';
import { API_BASE, apiRequest } from './api';

interface SocialChannelRow {
  id: string;
  platform: string;
  account_name: string;
  account_external_id: string;
  page_url: string;
  status: string;
  has_token: boolean;
}

interface GrowthCampaignRow {
  id: string;
  short_code: string;
  go_url: string;
  title: string;
  campaign_type: string;
  public_agent_slug: string;
  play_store_url: string;
  app_store_url: string;
  promo_headline: string;
  promo_cta_label: string;
  clicks_count: number;
  android_clicks: number;
  ios_clicks: number;
  web_clicks: number;
  leads_count: number;
  conversions_count: number;
  revenue_minor: number;
  social_posts?: Array<{ published_at: string; caption: string; cta_url: string }>;
}

interface GrowthAnalytics {
  connected_social_channels: number;
  total_campaigns: number;
  total_clicks: number;
  android_clicks: number;
  ios_clicks: number;
  web_clicks: number;
  total_leads: number;
  total_conversions: number;
  total_revenue_minor: number;
  broadcast_offers_total: number;
  broadcast_offers_paid: number;
}

interface BroadcastOfferRow {
  id: string;
  lead_record_id: string;
  target_name: string;
  target_identifier: string;
  title: string;
  summary_masked: string;
  customer_payout_minor: number;
  claim_fee_minor: number;
  currency: string;
  status: string;
}

export default function GrowthSocialPanel({
  token,
  hasTenantContext,
  tenantSlug,
  defaultPublicSlug,
  onNotice,
}: {
  token: string;
  hasTenantContext: boolean;
  tenantSlug: string | null;
  defaultPublicSlug: string;
  onNotice: (msg: string) => void;
}) {
  const [subTab, setSubTab] = useState<'campaigns' | 'social' | 'broadcasts'>('campaigns');
  const [analytics, setAnalytics] = useState<GrowthAnalytics | null>(null);
  const [channels, setChannels] = useState<SocialChannelRow[]>([]);
  const [campaigns, setCampaigns] = useState<GrowthCampaignRow[]>([]);
  const [offers, setOffers] = useState<BroadcastOfferRow[]>([]);

  // Connect Social form
  const [platform, setPlatform] = useState('facebook');
  const [accountName, setAccountName] = useState('');
  const [accountExtId, setAccountExtId] = useState('');
  const [accessToken, setAccessToken] = useState('');

  // Create Smart Campaign Link form
  const [title, setTitle] = useState('');
  const [campaignType, setCampaignType] = useState('product_sell');
  const [headline, setHeadline] = useState('');
  const [playUrl, setPlayUrl] = useState('');
  const [appUrl, setAppUrl] = useState('');

  // Dispatch Broadcast Offer form
  const [bcLeadId, setBcLeadId] = useState('');
  const [bcTitle, setBcTitle] = useState('');
  const [bcMasked, setBcMasked] = useState('');
  const [bcPayoutInr, setBcPayoutInr] = useState('1000');
  const [bcFeeInr, setBcFeeInr] = useState('100');
  const [bcTargets, setBcTargets] = useState('');

  const loadAll = useCallback(async () => {
    if (!hasTenantContext) return;
    const [a, ch, cp, bo] = await Promise.all([
      apiRequest<GrowthAnalytics>('/api/v1/growth/analytics', {}, token).catch(() => null),
      apiRequest<SocialChannelRow[]>('/api/v1/growth/social-channels', {}, token).catch(() => []),
      apiRequest<GrowthCampaignRow[]>('/api/v1/growth/campaigns', {}, token).catch(() => []),
      apiRequest<BroadcastOfferRow[]>('/api/v1/growth/broadcast-offers', {}, token).catch(() => []),
    ]);
    setAnalytics(a);
    setChannels(ch);
    setCampaigns(cp);
    setOffers(bo);
  }, [hasTenantContext, token]);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  if (!hasTenantContext) {
    return null;
  }

  async function handleConnectSocial(e: FormEvent) {
    e.preventDefault();
    if (!accountName.trim()) return;
    await apiRequest(
      '/api/v1/growth/social-channels',
      {
        method: 'POST',
        body: JSON.stringify({
          platform,
          account_name: accountName,
          account_external_id: accountExtId,
          access_token: accessToken,
        }),
      },
      token
    );
    setAccountName('');
    setAccountExtId('');
    setAccessToken('');
    onNotice(`Connected ${platform} account!`);
    await loadAll();
  }

  async function handleCreateCampaign(e: FormEvent) {
    e.preventDefault();
    if (!title.trim()) return;
    const res = await apiRequest<{ short_code: string; go_url: string }>(
      '/api/v1/growth/campaigns',
      {
        method: 'POST',
        body: JSON.stringify({
          title,
          campaign_type: campaignType,
          public_agent_slug: defaultPublicSlug,
          promo_headline: headline || title,
          play_store_url: playUrl,
          app_store_url: appUrl,
        }),
      },
      token
    );
    setTitle('');
    setHeadline('');
    setPlayUrl('');
    setAppUrl('');
    onNotice(`Smart link created: ${res.go_url}`);
    await loadAll();
  }

  async function handlePublishSocial(campaignId: string) {
    const res = await apiRequest<{ deliveries: Array<{ platform: string; status: string }> }>(
      `/api/v1/growth/campaigns/${campaignId}/publish-social`,
      { method: 'POST', body: JSON.stringify({ base_url: window.location.origin }) },
      token
    );
    onNotice(`Published post to ${res.deliveries.length} connected social channel(s)!`);
    await loadAll();
  }

  async function handleDispatchBroadcast(e: FormEvent) {
    e.preventDefault();
    if (!bcLeadId.trim() || !bcTitle.trim() || !bcTargets.trim()) return;
    const targets = bcTargets
      .split(/[\n,]/)
      .map((s) => s.trim())
      .filter(Boolean)
      .map((ident, idx) => ({ target_name: `Partner ${idx + 1}`, target_identifier: ident }));
    if (targets.length === 0) return;
    const res = await apiRequest<{ offers: Array<{ id: string }> }>(
      '/api/v1/growth/broadcast-offers/dispatch',
      {
        method: 'POST',
        body: JSON.stringify({
          lead_record_id: bcLeadId.trim(),
          title: bcTitle.trim(),
          summary_masked: bcMasked.trim() || 'Accept & pay claim fee to unlock full customer details.',
          customer_payout_minor: Math.round(Number(bcPayoutInr || 0) * 100),
          claim_fee_minor: Math.round(Number(bcFeeInr || 0) * 100),
          currency: 'INR',
          targets,
        }),
      },
      token
    );
    setBcTitle('');
    setBcMasked('');
    setBcTargets('');
    onNotice(`Dispatched ${res.offers.length} masked broadcast offer(s)!`);
    await loadAll();
  }

  const webhookUrl = `${API_BASE}/api/v1/growth/webhooks/meta-leads/${tenantSlug || 'your-tenant'}`;

  return (
    <div className="card" style={{ marginBottom: 20 }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 10, marginBottom: 14 }}>
        <div>
          <h2 style={{ margin: 0, fontSize: 18 }}>Growth, App Sell &amp; Social Channels</h2>
          <p style={{ margin: '4px 0 0', fontSize: 13, color: '#64748b' }}>
            Smart <code>/go/&#123;code&#125;</code> App-Install &amp; Chat Checkout links, 1-Click Social Auto-Post, Meta Lead Ads webhook, and Broadcast Claim-Lock.
          </p>
        </div>
        <div style={{ display: 'flex', gap: 6 }}>
          <button type="button" className={`btn ${subTab === 'campaigns' ? 'btn-primary' : ''}`} onClick={() => setSubTab('campaigns')}>
            Smart Links ({campaigns.length})
          </button>
          <button type="button" className={`btn ${subTab === 'social' ? 'btn-primary' : ''}`} onClick={() => setSubTab('social')}>
            Social Channels ({channels.length})
          </button>
          <button type="button" className={`btn ${subTab === 'broadcasts' ? 'btn-primary' : ''}`} onClick={() => setSubTab('broadcasts')}>
            Broadcast Offers ({offers.length})
          </button>
        </div>
      </div>

      {analytics && (
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(150px, 1fr))', gap: 10, marginBottom: 16 }}>
          <div style={{ padding: 12, borderRadius: 10, background: '#f8fafc', border: '1px solid #e2e8f0' }}>
            <div style={{ fontSize: 11, color: '#64748b', textTransform: 'uppercase' }}>Total Clicks</div>
            <div style={{ fontSize: 20, fontWeight: 700 }}>{analytics.total_clicks}</div>
            <div style={{ fontSize: 11, color: '#475569' }}>
              Android {analytics.android_clicks} · iOS {analytics.ios_clicks} · Web {analytics.web_clicks}
            </div>
          </div>
          <div style={{ padding: 12, borderRadius: 10, background: '#f8fafc', border: '1px solid #e2e8f0' }}>
            <div style={{ fontSize: 11, color: '#64748b', textTransform: 'uppercase' }}>Leads Captured</div>
            <div style={{ fontSize: 20, fontWeight: 700 }}>{analytics.total_leads}</div>
            <div style={{ fontSize: 11, color: '#475569' }}>Meta Ads + Direct Chat</div>
          </div>
          <div style={{ padding: 12, borderRadius: 10, background: '#f8fafc', border: '1px solid #e2e8f0' }}>
            <div style={{ fontSize: 11, color: '#64748b', textTransform: 'uppercase' }}>Closed-Won Sales</div>
            <div style={{ fontSize: 20, fontWeight: 700 }}>{analytics.total_conversions}</div>
            <div style={{ fontSize: 11, color: '#059669', fontWeight: 600 }}>
              INR {(analytics.total_revenue_minor / 100).toLocaleString('en-IN')}
            </div>
          </div>
          <div style={{ padding: 12, borderRadius: 10, background: '#f8fafc', border: '1px solid #e2e8f0' }}>
            <div style={{ fontSize: 11, color: '#64748b', textTransform: 'uppercase' }}>Broadcast Claims Paid</div>
            <div style={{ fontSize: 20, fontWeight: 700 }}>
              {analytics.broadcast_offers_paid} / {analytics.broadcast_offers_total}
            </div>
            <div style={{ fontSize: 11, color: '#475569' }}>Atomic Redis Lock</div>
          </div>
        </div>
      )}

      {subTab === 'campaigns' && (
        <div style={{ display: 'grid', gridTemplateColumns: 'minmax(280px, 1fr) 1.5fr', gap: 16 }}>
          <form onSubmit={handleCreateCampaign} style={{ display: 'grid', gap: 8, padding: 12, borderRadius: 10, border: '1px solid #e2e8f0', height: 'fit-content' }}>
            <strong style={{ fontSize: 14 }}>Create Smart /go/&#123;code&#125; Link</strong>
            <input className="input" placeholder="Campaign Title (e.g. RunX Pro Launch)" value={title} onChange={(e) => setTitle(e.target.value)} required />
            <select className="input" value={campaignType} onChange={(e) => setCampaignType(e.target.value)}>
              <option value="product_sell">Product Sell (Direct-to-Chat Checkout)</option>
              <option value="app_sell">App Sell (Android / iOS / Web Smart Router)</option>
              <option value="lead_gen">Lead Generation</option>
            </select>
            <input className="input" placeholder="Promo Headline" value={headline} onChange={(e) => setHeadline(e.target.value)} />
            {campaignType === 'app_sell' && (
              <>
                <input className="input" placeholder="Google Play Store URL (Android)" value={playUrl} onChange={(e) => setPlayUrl(e.target.value)} />
                <input className="input" placeholder="Apple App Store URL (iOS)" value={appUrl} onChange={(e) => setAppUrl(e.target.value)} />
              </>
            )}
            <button type="submit" className="btn btn-primary">Generate Smart Link</button>
            <div style={{ fontSize: 11, color: '#64748b', marginTop: 4 }}>
              Meta Lead Ads Webhook URL:<br />
              <code style={{ wordBreak: 'break-all' }}>{webhookUrl}</code>
            </div>
          </form>

          <div style={{ overflowX: 'auto' }}>
            <table className="table">
              <thead>
                <tr>
                  <th>Campaign</th>
                  <th>Smart Link</th>
                  <th>Funnel (Clicks / Leads / Sales)</th>
                  <th>Action</th>
                </tr>
              </thead>
              <tbody>
                {campaigns.map((c) => (
                  <tr key={c.id}>
                    <td>
                      <div style={{ fontWeight: 600 }}>{c.title}</div>
                      <div style={{ fontSize: 11, color: '#64748b' }}>{c.campaign_type}</div>
                    </td>
                    <td><code>{c.go_url}</code></td>
                    <td style={{ fontSize: 12 }}>
                      {c.clicks_count} clicks · {c.leads_count} leads · {c.conversions_count} sales
                    </td>
                    <td>
                      <button type="button" className="btn btn-sm btn-primary" onClick={() => void handlePublishSocial(c.id)}>
                        1-Click Social Post
                      </button>
                    </td>
                  </tr>
                ))}
                {campaigns.length === 0 && (
                  <tr><td colSpan={4} style={{ textAlign: 'center', color: '#64748b', padding: 16 }}>No smart campaign links yet.</td></tr>
                )}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {subTab === 'social' && (
        <div style={{ display: 'grid', gridTemplateColumns: 'minmax(260px, 1fr) 1.5fr', gap: 16 }}>
          <form onSubmit={handleConnectSocial} style={{ display: 'grid', gap: 8, padding: 12, borderRadius: 10, border: '1px solid #e2e8f0', height: 'fit-content' }}>
            <strong style={{ fontSize: 14 }}>1-Click Connect Social Account</strong>
            <select className="input" value={platform} onChange={(e) => setPlatform(e.target.value)}>
              <option value="facebook">Facebook Page</option>
              <option value="instagram">Instagram Business</option>
              <option value="linkedin">LinkedIn Page</option>
              <option value="x">X / Twitter</option>
            </select>
            <input className="input" placeholder="Account / Page Name" value={accountName} onChange={(e) => setAccountName(e.target.value)} required />
            <input className="input" placeholder="External Page ID (optional)" value={accountExtId} onChange={(e) => setAccountExtId(e.target.value)} />
            <input className="input" type="password" placeholder="OAuth Access Token (stored encrypted)" value={accessToken} onChange={(e) => setAccessToken(e.target.value)} />
            <button type="submit" className="btn btn-primary">Connect Channel</button>
          </form>

          <div style={{ overflowX: 'auto' }}>
            <table className="table">
              <thead>
                <tr>
                  <th>Platform</th>
                  <th>Account</th>
                  <th>Status</th>
                  <th>Action</th>
                </tr>
              </thead>
              <tbody>
                {channels.map((ch) => (
                  <tr key={ch.id}>
                    <td style={{ textTransform: 'capitalize', fontWeight: 600 }}>{ch.platform}</td>
                    <td>{ch.account_name}</td>
                    <td><span className="badge badge-success">{ch.status}</span></td>
                    <td>
                      <button
                        type="button"
                        className="btn btn-sm"
                        onClick={async () => {
                          await apiRequest(`/api/v1/growth/social-channels/${ch.id}`, { method: 'DELETE' }, token);
                          onNotice('Social channel disconnected.');
                          await loadAll();
                        }}
                      >
                        Disconnect
                      </button>
                    </td>
                  </tr>
                ))}
                {channels.length === 0 && (
                  <tr><td colSpan={4} style={{ textAlign: 'center', color: '#64748b', padding: 16 }}>No social channels connected yet.</td></tr>
                )}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {subTab === 'broadcasts' && (
        <div style={{ display: 'grid', gridTemplateColumns: 'minmax(270px, 1fr) 1.5fr', gap: 16 }}>
          <form onSubmit={handleDispatchBroadcast} style={{ display: 'grid', gap: 8, padding: 12, borderRadius: 10, border: '1px solid #e2e8f0', height: 'fit-content' }}>
            <strong style={{ fontSize: 14 }}>Dispatch Masked Broadcast Offer</strong>
            <input className="input" placeholder="Lead Record UUID" value={bcLeadId} onChange={(e) => setBcLeadId(e.target.value)} required />
            <input className="input" placeholder="Job Title (e.g. Airport Drop ₹1000)" value={bcTitle} onChange={(e) => setBcTitle(e.target.value)} required />
            <input className="input" placeholder="Masked Summary (hide phone/address)" value={bcMasked} onChange={(e) => setBcMasked(e.target.value)} />
            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 8 }}>
              <input className="input" type="number" placeholder="Payout INR" value={bcPayoutInr} onChange={(e) => setBcPayoutInr(e.target.value)} />
              <input className="input" type="number" placeholder="Claim Fee INR" value={bcFeeInr} onChange={(e) => setBcFeeInr(e.target.value)} />
            </div>
            <textarea
              className="input"
              rows={2}
              placeholder="Partner Phones / Emails (comma or newline separated)"
              value={bcTargets}
              onChange={(e) => setBcTargets(e.target.value)}
              required
            />
            <button type="submit" className="btn btn-primary">Dispatch Broadcast Offers</button>
          </form>

          <div style={{ overflowX: 'auto' }}>
            <table className="table">
              <thead>
                <tr>
                  <th>Offer</th>
                  <th>Partner</th>
                  <th>Payout / Claim Fee</th>
                  <th>Status</th>
                </tr>
              </thead>
              <tbody>
                {offers.map((o) => (
                  <tr key={o.id}>
                    <td>
                      <div style={{ fontWeight: 600 }}>{o.title}</div>
                      <div style={{ fontSize: 11, color: '#64748b' }}>{o.summary_masked}</div>
                    </td>
                    <td>{o.target_name} ({o.target_identifier})</td>
                    <td>
                      {o.currency} {(o.customer_payout_minor / 100).toFixed(0)} / Fee {(o.claim_fee_minor / 100).toFixed(0)}
                    </td>
                    <td><span className="badge">{o.status}</span></td>
                  </tr>
                ))}
                {offers.length === 0 && (
                  <tr><td colSpan={4} style={{ textAlign: 'center', color: '#64748b', padding: 16 }}>No broadcast offers dispatched yet.</td></tr>
                )}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}
