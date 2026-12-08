import { FormEvent, lazy, Suspense, useEffect, useState } from 'react';
import AdminCopilotDrawer from './AdminCopilotDrawer';
import type { StudioAgentItem } from './AgentsPage';
import ApiEventsModal from './ApiEventsModal';
import { apiRequest } from './api';
import BusinessOnboardingBanner from './BusinessOnboardingBanner';
import AuthScreen from './components/AuthScreen';
import { ChangePasswordModal, EmailVerificationBanner, ProfileModal } from './components/AccountModals';
import TopNavShell from './components/TopNavShell';
import type { CustomerProfileItem } from './CustomersPanel';
import { ApiToolItem, MarketplacePluginItem } from './PluginsApisPanel';
import type { RagKBItem } from './RagPanel';
import SetupCoachBar from './SetupCoachBar';

const AgentsPage = lazy(() => import('./AgentsPage'));
const AutopilotHome = lazy(() => import('./autopilot/AutopilotHome'));
const BusinessApisPage = lazy(() => import('./BusinessApisPage'));
const CustomersPanel = lazy(() => import('./CustomersPanel'));
const DashboardPanel = lazy(() => import('./DashboardPanel'));
const EvalsPanel = lazy(() => import('./EvalsPanel'));
const FlowBuilder = lazy(() => import('./FlowBuilder'));
const HelpCenterPage = lazy(() => import('./HelpCenterPage'));
const LiveInbox = lazy(() => import('./LiveInbox'));
const ApprovalsPage = lazy(() => import('./pages/ApprovalsPage'));
const CatalogRulesPanel = lazy(() => import('./CatalogRulesPanel'));
const GrowthSocialPanel = lazy(() => import('./GrowthSocialPanel'));
const ContactsPage = lazy(() => import('./pages/ContactsPage'));
const ModelsPage = lazy(() => import('./pages/ModelsPage'));
const RolesPage = lazy(() => import('./pages/RolesPage'));
const SuperadminConsolePage = lazy(() => import('./pages/SuperadminConsolePage'));
const PaymentsPanel = lazy(() => import('./PaymentsPanel'));
const PluginsPage = lazy(() => import('./PluginsPage'));
const RagPanel = lazy(() => import('./RagPanel'));
const ReportsPanel = lazy(() => import('./ReportsPanel'));
const SettingsPanel = lazy(() => import('./SettingsPanel'));
const TeamPanel = lazy(() => import('./TeamPanel'));
const TemplatesPanel = lazy(() => import('./TemplatesPanel'));
import {
  AdminLogItem,
  AgentItem,
  ApprovalItem,
  CampaignItem,
  ContactItem,
  ConvItem,
  FileItem,
  KBItem,
  MeInfo,
  ModelItem,
  PluginItem,
  RoleItem,
  SystemHealthInfo,
  TabKey,
  TenantItem,
  ToolItem,
} from './types/admin';
import {
  AuthMode,
  buildNavGroups,
  canDo,
  getInitialAuthModeFromUrl,
  getInitialTabFromUrl,
  VALID_TABS,
} from './utils/navigation';
import VoicePanel from './VoicePanel';
import WhatsAppPanel from './WhatsAppPanel';

export default function App() {
  const [token, setToken] = useState<string | null>(() => localStorage.getItem('agentos_token'));
  const [me, setMe] = useState<MeInfo | null>(null);
  const [tab, setTabState] = useState<TabKey>(getInitialTabFromUrl);
  const [authMode, setAuthMode] = useState<AuthMode>(getInitialAuthModeFromUrl);
  const [uiMode, setUiMode] = useState<'simple' | 'advanced'>('advanced');
  const [notice, setNotice] = useState('');

  const [approvals, setApprovals] = useState<ApprovalItem[]>([]);
  const [adminLogs, setAdminLogs] = useState<AdminLogItem[]>([]);
  const [sysHealth, setSysHealth] = useState<SystemHealthInfo | null>(null);
  const [customerProfiles, setCustomerProfiles] = useState<CustomerProfileItem[]>([]);
  const [eventHookTool, setEventHookTool] = useState<{ id: string; name: string } | null>(null);
  const [showCopilot, setShowCopilot] = useState(false);
  const [showProfileModal, setShowProfileModal] = useState(false);
  const [showPasswordModal, setShowPasswordModal] = useState(false);
  const [evalPrompt, setEvalPrompt] = useState('Be extra concise and always show pricing clearly.');
  const [shadowResults, setShadowResults] = useState('');
  const [campaigns, setCampaigns] = useState<CampaignItem[]>([]);
  const [campName, setCampName] = useState('');
  const [campTplId, setCampTplId] = useState('');
  const [campPhones, setCampPhones] = useState('+919999999999');
  const [brandColor, setBrandColor] = useState('#4f46e5');
  const [brandLogoUrl, setBrandLogoUrl] = useState('');
  const [customDomain, setCustomDomain] = useState('');
  const [filesList, setFilesList] = useState<FileItem[]>([]);
  const [csvFilename, setCsvFilename] = useState('leads_report.csv');
  const [csvHeaders, setCsvHeaders] = useState('Name,Phone,Status');
  const [csvRows, setCsvRows] = useState('Aarav,+919876543210,Qualified\nPriya,+919123456789,Pending');

  const [agents, setAgents] = useState<StudioAgentItem[]>([]);
  const [selectedAgentId, setSelectedAgentId] = useState('');
  const [tenants, setTenants] = useState<TenantItem[]>([]);
  const [conversations, setConversations] = useState<ConvItem[]>([]);
  const [kbs, setKbs] = useState<RagKBItem[]>([]);
  const [marketplace, setMarketplace] = useState<PluginItem[]>([]);
  const [installPluginId, setInstallPluginId] = useState('google-calendar');
  const [pluginCredsJson, setPluginCredsJson] = useState('{"access_token": "mock_gcal_token", "calendar_id": "primary"}');
  const [tools, setTools] = useState<ToolItem[]>([]);
  const [oaName, setOaName] = useState('Business API');
  const [oaBaseUrl, setOaBaseUrl] = useState('http://localhost:8001');
  const [oaSpecText, setOaSpecText] = useState('');

  const [waChannels, setWaChannels] = useState<{ id: string; phone_number_id: string }[]>([]);
  const [waTemplates, setWaTemplates] = useState<{ id: string; name: string; category: string; body_text: string }[]>([]);
  const [waConnected, setWaConnected] = useState(false);
  const [contacts, setContacts] = useState<ContactItem[]>([]);
  const [models, setModels] = useState<ModelItem[]>([]);
  const [rolesList, setRolesList] = useState<RoleItem[]>([]);

  const setTab = (next: TabKey) => {
    setTabState(next);
    if (token) {
      const targetPath = `/account/${next}`;
      if (window.location.pathname !== targetPath || window.location.search) {
        window.history.pushState(null, '', targetPath);
      }
    }
  };

  useEffect(() => {
    if (!token) {
      const authPath =
        authMode === 'signup'
          ? '/signup'
          : authMode === 'forgot'
            ? '/forgot-password'
            : authMode === 'reset'
              ? '/reset-password'
              : '/signin';
      if (window.location.pathname !== authPath || window.location.search) {
        window.history.replaceState(null, '', authPath);
      }
      return;
    }
    if (!me) return;
    const parts = window.location.pathname.replace(/^\/+|\/+$/g, '').split('/').filter(Boolean);
    const hasAccountRoute = parts[0] === 'account' && VALID_TABS.includes(parts[1] as TabKey);
    if (!hasAccountRoute) {
      window.history.replaceState(null, '', `/account/${tab}`);
    }
  }, [token, me, authMode]);

  useEffect(() => {
    const onPopState = () => {
      setTabState(getInitialTabFromUrl());
      setAuthMode(getInitialAuthModeFromUrl());
    };
    window.addEventListener('popstate', onPopState);
    return () => window.removeEventListener('popstate', onPopState);
  }, []);

  useEffect(() => {
    if (!token) {
      setMe(null);
      return;
    }
    apiRequest<MeInfo>('/api/v1/auth/me', {}, token)
      .then((info) => {
        setMe(info);
        const parts = window.location.pathname.replace(/^\/+|\/+$/g, '').split('/').filter(Boolean);
        const pathSeg = parts[0] === 'account' ? parts[1] : parts[0];
        const hasExplicitPage = Boolean(pathSeg && VALID_TABS.includes(pathSeg as TabKey));
        if (info.is_superadmin && !info.active_tenant_id && !hasExplicitPage) {
          setTab('superadmin');
        } else if (
          !info.is_superadmin &&
          info.allowed_menus &&
          !info.allowed_menus.includes('*') &&
          !info.allowed_menus.includes(tab)
        ) {
          setTab((info.allowed_menus[0] as TabKey) || 'inbox');
        } else if (!hasExplicitPage) {
          setTab('dashboard');
        }
      })
      .catch(() => {
        localStorage.removeItem('agentos_token');
        setToken(null);
      });
  }, [token]);

  async function refreshTenantData(tok: string, info: MeInfo) {
    if (info.active_tenant_id) {
      const [agList, convList, kbList, toolList, waChList, waTplList, chStat, ctList, modList] = await Promise.all([
        apiRequest<AgentItem[]>('/api/v1/agents', {}, tok).catch(() => []),
        apiRequest<ConvItem[]>('/api/v1/conversations', {}, tok).catch(() => []),
        apiRequest<KBItem[]>('/api/v1/knowledge-bases', {}, tok).catch(() => []),
        apiRequest<ToolItem[]>('/api/v1/tools', {}, tok).catch(() => []),
        apiRequest<{ id: string; phone_number_id: string }[]>('/api/v1/channels/whatsapp', {}, tok).catch(() => []),
        apiRequest<{ id: string; name: string; category: string; body_text: string }[]>('/api/v1/channels/whatsapp/templates', {}, tok).catch(() => []),
        apiRequest<{ whatsapp_connected: boolean }>('/api/v1/channels/status', {}, tok).catch(() => ({ whatsapp_connected: false })),
        apiRequest<ContactItem[]>('/api/v1/contacts', {}, tok).catch(() => []),
        apiRequest<ModelItem[]>('/api/v1/models', {}, tok).catch(() => []),
      ]);
      setAgents(agList);
      if (agList[0] && !selectedAgentId) setSelectedAgentId(agList[0].id);
      setConversations(convList);
      setKbs(kbList);
      setTools(toolList);
      setWaChannels(waChList);
      setWaTemplates(waTplList);
      setWaConnected(chStat.whatsapp_connected);
      setContacts(ctList);
      setModels(modList);

      const [appList, campList, brandInfo, fList, cpList, rList] = await Promise.all([
        apiRequest<ApprovalItem[]>('/api/v1/approvals', {}, tok).catch(() => []),
        apiRequest<CampaignItem[]>('/api/v1/campaigns', {}, tok).catch(() => []),
        apiRequest<{ brand_color?: string; brand_logo_url?: string; custom_domain?: string }>('/api/v1/tenants/me/branding', {}, tok).catch(
          () => ({} as { brand_color?: string; brand_logo_url?: string; custom_domain?: string })
        ),
        apiRequest<FileItem[]>('/api/v1/files', {}, tok).catch(() => []),
        apiRequest<CustomerProfileItem[]>('/api/v1/customers', {}, tok).catch(() => []),
        apiRequest<RoleItem[]>('/api/v1/roles', {}, tok).catch(() => []),
      ]);
      setApprovals(appList);
      setCampaigns(campList);
      if (brandInfo.brand_color) setBrandColor(brandInfo.brand_color);
      if (brandInfo.brand_logo_url) setBrandLogoUrl(brandInfo.brand_logo_url);
      if (brandInfo.custom_domain) setCustomDomain(brandInfo.custom_domain);
      setFilesList(fList);
      setCustomerProfiles(cpList);
      setRolesList(rList);
    }
    const mkt = await apiRequest<PluginItem[]>('/api/v1/plugins/marketplace', {}, tok).catch(() => []);
    setMarketplace(mkt);
    if (info.is_superadmin) {
      const [tList, logsList, healthInfo] = await Promise.all([
        apiRequest<TenantItem[]>('/api/v1/admin/tenants', {}, tok).catch(() => []),
        apiRequest<AdminLogItem[]>('/api/v1/admin/logs?limit=40', {}, tok).catch(() => []),
        apiRequest<SystemHealthInfo>('/api/v1/admin/health', {}, tok).catch(() => null),
      ]);
      setTenants(tList);
      setAdminLogs(logsList);
      setSysHealth(healthInfo);
    }
  }

  useEffect(() => {
    if (token && me) void refreshTenantData(token, me);
  }, [token, me]);

  async function decideApproval(approvalId: string, decision: 'approve' | 'reject') {
    if (!token) return;
    await apiRequest(`/api/v1/approvals/${approvalId}/decide`, { method: 'POST', body: JSON.stringify({ decision }) }, token);
    setNotice(`Approval ${decision}d.`);
    if (me) await refreshTenantData(token, me);
  }

  async function runShadowReplay(e: FormEvent) {
    e.preventDefault();
    if (!token || !selectedAgentId) return;
    const res = await apiRequest<unknown>(
      '/api/v1/ops/shadow-replay',
      { method: 'POST', body: JSON.stringify({ agent_id: selectedAgentId, candidate_system_prompt: evalPrompt, limit: 5 }) },
      token,
    );
    setShadowResults(JSON.stringify(res, null, 2));
    setNotice('Shadow replay complete.');
  }

  async function sendCampaign(e: FormEvent) {
    e.preventDefault();
    if (!token || !campName || !campTplId) return;
    const recipients = campPhones.split(',').map((p) => p.trim()).filter(Boolean).map((phone) => ({ phone }));
    const res = await apiRequest<CampaignItem>(
      '/api/v1/campaigns/whatsapp',
      { method: 'POST', body: JSON.stringify({ name: campName, template_id: campTplId, recipients }) },
      token,
    );
    setCampaigns((prev) => [res, ...prev]);
    setCampName('');
    setNotice(`Campaign '${res.name}' sent (${res.sent_count}/${res.total_recipients}).`);
  }

  async function saveBranding(e: FormEvent) {
    e.preventDefault();
    if (!token) return;
    await apiRequest(
      '/api/v1/tenants/me/branding',
      { method: 'PATCH', body: JSON.stringify({ brand_color: brandColor, brand_logo_url: brandLogoUrl, custom_domain: customDomain }) },
      token,
    );
    setNotice('White-label branding saved! Public chat widget updated.');
  }

  async function generateCsvReport(e: FormEvent) {
    e.preventDefault();
    if (!token) return;
    const headers = csvHeaders.split(',').map((h) => h.trim()).filter(Boolean);
    const rows = csvRows.split('\n').map((l) => l.trim()).filter(Boolean).map((l) => l.split(',').map((c) => c.trim()));
    const res = await apiRequest<FileItem>('/api/v1/files/generate-csv', { method: 'POST', body: JSON.stringify({ filename: csvFilename, headers, rows }) }, token);
    setFilesList((prev) => [res, ...prev]);
    setNotice(`Generated report: ${res.filename}`);
  }

  async function generatePdfReport() {
    if (!token) return;
    const lines = csvRows.split('\n').map((l) => l.trim()).filter(Boolean);
    const res = await apiRequest<FileItem>(
      '/api/v1/files/generate-pdf',
      { method: 'POST', body: JSON.stringify({ filename: csvFilename.replace(/\.csv$/i, '') + '.pdf', title: 'AgentOS Summary Report', lines: lines.length ? lines : ['No rows supplied'] }) },
      token,
    );
    setFilesList((prev) => [res, ...prev]);
    setNotice(`Generated PDF report: ${res.filename}`);
  }

  async function impersonateTenant(tenantId: string) {
    if (!token) return;
    const res = await apiRequest<{ access_token: string }>(`/api/v1/admin/tenants/${tenantId}/impersonate`, { method: 'POST' }, token);
    localStorage.setItem('agentos_token', res.access_token);
    setToken(res.access_token);
    setTab('agents');
  }

  async function exitImpersonation() {
    if (!token) return;
    const res = await apiRequest<{ access_token: string }>('/api/v1/admin/exit-impersonation', { method: 'POST' }, token);
    localStorage.setItem('agentos_token', res.access_token);
    setToken(res.access_token);
    setTab('superadmin');
  }

  async function handleImportOpenApi(e: FormEvent) {
    e.preventDefault();
    if (!token || !oaSpecText) return;
    try {
      const parsed = JSON.parse(oaSpecText);
      const res = await apiRequest<{ tools_imported: number }>(
        '/api/v1/tools/import-openapi',
        { method: 'POST', body: JSON.stringify({ connection_name: oaName, base_url: oaBaseUrl, spec_json: parsed, allow_private_network: true }) },
        token,
      );
      setNotice(`Imported ${res.tools_imported} tools (pending approval)`);
      if (me) await refreshTenantData(token, me);
    } catch (err) {
      setNotice(`Error: ${(err as Error).message}`);
    }
  }

  async function connectGoogleWorkspace() {
    if (!token) return;
    const res = await apiRequest<{ auth_url: string }>('/api/v1/integrations/google/auth-url', {}, token);
    window.open(res.auth_url, '_blank', 'noopener,noreferrer');
    setNotice('Opened Google OAuth consent screen in a new tab.');
  }

  async function handleInstallPlugin(e: FormEvent) {
    e.preventDefault();
    if (!token || !installPluginId) return;
    try {
      const creds = JSON.parse(pluginCredsJson);
      await apiRequest(`/api/v1/plugins/${installPluginId}/install`, { method: 'POST', body: JSON.stringify({ credentials: creds }) }, token);
      setNotice(`Installed plugin '${installPluginId}' (credentials encrypted in Vault)!`);
    } catch (err) {
      setNotice(`Error: ${(err as Error).message}`);
    }
  }

  async function approveTool(toolId: string) {
    if (!token) return;
    await apiRequest(`/api/v1/tools/${toolId}/approve`, { method: 'POST' }, token);
    if (selectedAgentId) await apiRequest(`/api/v1/agents/${selectedAgentId}/tools/${toolId}`, { method: 'POST' }, token);
    setNotice('Tool approved & attached to selected agent.');
    if (me) await refreshTenantData(token, me);
  }

  if (token && !me) {
    return (
      <div className="auth-shell" style={{ display: 'grid', placeItems: 'center', minHeight: '100vh' }}>
        <div style={{ textAlign: 'center', color: '#475569', fontSize: 14, fontWeight: 600 }}>Loading workspace...</div>
      </div>
    );
  }

  if (!token || !me) {
    return (
      <AuthScreen
        authMode={authMode}
        setAuthMode={setAuthMode}
        onAuthenticated={(accessToken) => {
          localStorage.setItem('agentos_token', accessToken);
          setTab('dashboard');
          setToken(accessToken);
        }}
      />
    );
  }

  const pendingApprovalsCount = approvals.filter((a) => a.status === 'pending').length;
  const navGroups = buildNavGroups(me, waConnected, pendingApprovalsCount);
  const refresh = async () => { if (me) await refreshTenantData(token, me); };

  return (
    <div className="top-shell">
      <TopNavShell
        me={me}
        tab={tab}
        setTab={setTab}
        uiMode={uiMode}
        tenants={tenants}
        conversationsCount={conversations.length}
        pendingApprovalsCount={pendingApprovalsCount}
        brandLogoUrl={brandLogoUrl}
        navGroups={navGroups}
        onImpersonate={(id) => void impersonateTenant(id)}
        onExitImpersonation={() => void exitImpersonation()}
        onToggleCopilot={() => setShowCopilot((v) => !v)}
        onOpenProfileModal={() => setShowProfileModal(true)}
        onOpenPasswordModal={() => setShowPasswordModal(true)}
        onLogout={() => { localStorage.removeItem('agentos_token'); setToken(null); setMe(null); setAuthMode('login'); }}
      />

      <main className="main-content">
        <BusinessOnboardingBanner token={token} hasTenantContext={Boolean(me.active_tenant_id)} onApplied={refresh} onNotice={setNotice} />
        <SetupCoachBar token={token} hasTenantContext={Boolean(me.active_tenant_id)} onNavigate={(p) => setTab(p as TabKey)} />
        <EmailVerificationBanner token={token} me={me} onVerified={setMe} onNotice={setNotice} />

        {notice && (
          <div style={{ padding: 10, marginBottom: 14, borderRadius: 8, background: '#eef2ff', color: '#3730a3', fontSize: 13 }}>
            {notice}
          </div>
        )}

        <Suspense fallback={<div className="card" style={{ padding: 24, textAlign: 'center', color: '#64748b' }}>Loading workspace panel...</div>}>
        {tab === 'superadmin' && me.is_superadmin && (
          <SuperadminConsolePage token={token} sysHealth={sysHealth} tenants={tenants} adminLogs={adminLogs} onRefresh={refresh} onImpersonate={(id) => void impersonateTenant(id)} onNotice={setNotice} />
        )}
        {tab === 'autopilot' && <AutopilotHome token={token} onNavigate={(p) => setTab(p as TabKey)} onNotice={setNotice} onUiModeChanged={setUiMode} />}
        {tab === 'help' && <HelpCenterPage onNavigate={(p) => setTab(p as TabKey)} />}
        {tab === 'agents' && <AgentsPage token={token} agents={agents} models={models} onSelectFlowBuilder={(agentId) => { setSelectedAgentId(agentId); setTab('flows'); }} onRefresh={refresh} onNotice={setNotice} />}
        {tab === 'models' && <ModelsPage token={token} me={me} models={models} onRefresh={refresh} onNotice={setNotice} />}
        {tab === 'flows' && <FlowBuilder token={token} agentId={selectedAgentId} />}
        {tab === 'rag' && <RagPanel token={token} kbs={kbs} rolesList={rolesList} selectedAgentId={selectedAgentId} onRefresh={refresh} onNotice={setNotice} />}
        {tab === 'catalog' && <CatalogRulesPanel token={token} hasTenantContext={Boolean(me.active_tenant_id)} onNotice={setNotice} />}
        {tab === 'plugins' && <PluginsPage token={token} onNotice={setNotice} marketplace={marketplace as MarketplacePluginItem[]} onConnectGoogle={connectGoogleWorkspace} installPluginId={installPluginId} setInstallPluginId={setInstallPluginId} pluginCredsJson={pluginCredsJson} setPluginCredsJson={setPluginCredsJson} onInstallPlugin={handleInstallPlugin} />}
        {tab === 'apis' && <BusinessApisPage token={token} tools={tools as ApiToolItem[]} rolesList={rolesList} oaName={oaName} setOaName={setOaName} oaBaseUrl={oaBaseUrl} setOaBaseUrl={setOaBaseUrl} oaSpecText={oaSpecText} setOaSpecText={setOaSpecText} onImportOpenApi={handleImportOpenApi} onApproveTool={approveTool} onOpenEventsModal={(t) => setEventHookTool(t)} onRefresh={refresh} onNotice={setNotice} />}
        {tab === 'wa' && <WhatsAppPanel token={token} selectedAgentId={selectedAgentId} channels={waChannels} onRefresh={refresh} />}
        {tab === 'templates' && <TemplatesPanel token={token} channels={waChannels} templates={waTemplates} onRefresh={refresh} />}
        {tab === 'voice' && <VoicePanel token={token} selectedAgentId={selectedAgentId} />}
        {tab === 'roles' && <RolesPage token={token} rolesList={rolesList} onRefresh={refresh} onNotice={setNotice} />}
        {tab === 'contacts' && waConnected && <ContactsPage contacts={contacts} />}
        {tab === 'customers' && <CustomersPanel token={token} hasTenantContext={Boolean(me.active_tenant_id)} customers={customerProfiles} rolesList={rolesList} onRefresh={refresh} />}
        {tab === 'inbox' && <LiveInbox token={token} />}
        {tab === 'payments' && <PaymentsPanel token={token} isPlatformScope={Boolean(me.is_superadmin && !me.active_tenant_id)} />}
        {tab === 'dashboard' && <DashboardPanel token={token} hasTenantContext={Boolean(me.active_tenant_id)} onNavigate={(nextTab) => setTab(nextTab === 'audit' ? 'reports' : (nextTab as TabKey))} />}
        {tab === 'team' && <TeamPanel token={token} hasTenantContext={Boolean(me.active_tenant_id)} canAdd={canDo(me, 'team', 'add')} canEdit={canDo(me, 'team', 'edit')} />}
        {tab === 'reports' && <ReportsPanel token={token} isSuperadmin={me.is_superadmin} hasTenantContext={Boolean(me.active_tenant_id)} tenants={tenants} />}
        {tab === 'approvals' && <ApprovalsPage approvals={approvals} onDecide={(id, dec) => void decideApproval(id, dec)} />}
        {tab === 'evals' && <EvalsPanel token={token} agents={agents} selectedAgentId={selectedAgentId} setSelectedAgentId={setSelectedAgentId} evalPrompt={evalPrompt} setEvalPrompt={setEvalPrompt} shadowResults={shadowResults} onRunReplay={runShadowReplay} onNotice={setNotice} />}
        {tab === 'campaigns' && (
          <>
            <GrowthSocialPanel
              token={token}
              hasTenantContext={Boolean(me.active_tenant_id)}
              tenantSlug={me.active_tenant_slug}
              defaultPublicSlug={agents[0]?.public_slug || 'demo-agent'}
              onNotice={setNotice}
            />
            <SettingsPanel tenantSlug={me.active_tenant_slug} defaultPublicSlug={agents[0]?.public_slug || 'demo-agent'} brandColor={brandColor} setBrandColor={setBrandColor} brandLogoUrl={brandLogoUrl} setBrandLogoUrl={setBrandLogoUrl} customDomain={customDomain} setCustomDomain={setCustomDomain} onSaveBranding={saveBranding} campName={campName} setCampName={setCampName} campTplId={campTplId} setCampTplId={setCampTplId} campPhones={campPhones} setCampPhones={setCampPhones} waTemplates={waTemplates} campaigns={campaigns} onSendCampaign={sendCampaign} csvFilename={csvFilename} setCsvFilename={setCsvFilename} csvHeaders={csvHeaders} setCsvHeaders={setCsvHeaders} csvRows={csvRows} setCsvRows={setCsvRows} filesList={filesList} onGenerateCsv={generateCsvReport} onGeneratePdf={generatePdfReport} onOpenProfile={() => setShowProfileModal(true)} onOpenPassword={() => setShowPasswordModal(true)} onNavigate={(nextTab) => setTab(nextTab)} />
          </>
        )}
        </Suspense>
      </main>

      <AdminCopilotDrawer token={token} open={showCopilot} onClose={() => setShowCopilot(false)} />
      <ApiEventsModal token={token} tool={eventHookTool} onClose={() => setEventHookTool(null)} onSaved={setNotice} />
      <ProfileModal open={showProfileModal} token={token} me={me} onClose={() => setShowProfileModal(false)} onUpdated={setMe} onNotice={setNotice} />
      <ChangePasswordModal open={showPasswordModal} token={token} onClose={() => setShowPasswordModal(false)} onNotice={setNotice} />
    </div>
  );
}
