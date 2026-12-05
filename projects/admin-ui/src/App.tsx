import { FormEvent, useEffect, useState } from 'react';
import AdminCopilotDrawer from './AdminCopilotDrawer';
import ApiEventsModal from './ApiEventsModal';
import { apiRequest } from './api';
import CustomersPanel, { CustomerProfileItem } from './CustomersPanel';
import DashboardPanel from './DashboardPanel';
import EvalsPanel from './EvalsPanel';
import FlowBuilder from './FlowBuilder';
import LiveInbox from './LiveInbox';
import Modal from './Modal';
import PaymentsPanel from './PaymentsPanel';
import PluginsApisPanel from './PluginsApisPanel';
import ReportsPanel from './ReportsPanel';
import SettingsPanel from './SettingsPanel';
import { DefaultQuotaModal, TenantQuotaModal } from './SuperadminQuotaModal';
import TeamPanel from './TeamPanel';
import TemplatesPanel from './TemplatesPanel';
import VoicePanel from './VoicePanel';
import WhatsAppPanel from './WhatsAppPanel';

const MODEL_PROVIDER_PRESETS: Record<string, { baseUrl: string; models: string[]; label: string }> = {
  groq: {
    label: 'Groq Cloud (Ultra-Fast)',
    baseUrl: 'https://api.groq.com/openai/v1',
    models: ['llama-3.3-70b-versatile', 'llama-3.1-8b-instant', 'mixtral-8x7b-32768', 'gemma2-9b-it', 'deepseek-r1-distill-llama-70b'],
  },
  openai: {
    label: 'OpenAI',
    baseUrl: 'https://api.openai.com/v1',
    models: ['gpt-4o', 'gpt-4o-mini', 'o3-mini', 'gpt-4.1'],
  },
  gemini: {
    label: 'Google Gemini',
    baseUrl: 'https://generativelanguage.googleapis.com/v1beta/openai',
    models: ['gemini-2.5-flash', 'gemini-2.5-pro', 'gemini-2.0-flash'],
  },
  anthropic: {
    label: 'Anthropic Claude',
    baseUrl: 'https://api.anthropic.com/v1',
    models: ['claude-3-7-sonnet-latest', 'claude-3-5-haiku-latest'],
  },
  openrouter: {
    label: 'OpenRouter',
    baseUrl: 'https://openrouter.ai/api/v1',
    models: ['openai/gpt-4o', 'anthropic/claude-3.7-sonnet', 'meta-llama/llama-3.3-70b-instruct'],
  },
  ollama: {
    label: 'Local Ollama',
    baseUrl: 'http://localhost:11434/v1',
    models: ['qwen2.5:14b', 'llama3.1:8b', 'mistral'],
  },
  vllm: {
    label: 'Local vLLM',
    baseUrl: 'http://localhost:8001/v1',
    models: ['meta-llama/Meta-Llama-3.1-8B-Instruct'],
  },
  mock: {
    label: 'Mock (Offline)',
    baseUrl: '',
    models: ['mock-gpt-4o'],
  },
};

interface MeInfo {
  user_id: string;
  email: string;
  full_name: string;
  is_superadmin: boolean;
  email_verified?: boolean;
  active_tenant_id: string | null;
  active_tenant_slug: string | null;
  role?: string | null;
  allowed_menus?: string[];
  menu_permissions?: Record<string, string[]>;
  impersonated_by?: string | null;
}

interface AgentItem {
  id: string;
  name: string;
  slug: string;
  public_slug: string;
  industry: string;
  is_public?: boolean;
  system_prompt?: string;
}

interface TenantItem {
  id: string;
  name: string;
  slug: string;
  status: string;
  plan: string;
  blocked_until?: string | null;
  superadmin_allowed_ips?: string[];
  superadmin_blocked_ips?: string[];
  quota_summary?: {
    plan: string;
    is_unlimited: boolean;
    monthly_token_limit: number;
    daily_token_limit: number;
    tokens_used: number;
    tokens_today: number;
    api_rpm_limit: number;
  };
}

interface ConvItem {
  id: string;
  channel: string;
  title: string | null;
  status: string;
}

interface KBItem {
  id: string;
  name: string;
  embedding_model: string;
  audience_role?: string;
  document_count?: number;
  chunk_count?: number;
  documents?: { id: string; filename: string; status: string; chunks: number }[];
}

interface PluginItem {
  plugin_id: string;
  name: string;
  category: string;
  description: string;
  credential_fields: string[];
}

interface ToolItem {
  id: string;
  name: string;
  http_method: string;
  path: string;
  status: string;
}

interface ApprovalItem {
  id: string;
  tool_name: string;
  status: string;
  arguments_json?: Record<string, unknown>;
  created_at: string;
}

interface AdminLogItem {
  id: string;
  tenant_id: string;
  channel: string;
  role: string;
  content: string;
  model_used?: string | null;
  created_at: string;
}

interface CampaignItem {
  id: string;
  name: string;
  status: string;
  total_recipients: number;
  sent_count: number;
  failed_count: number;
}

interface FileItem {
  id: string;
  filename: string;
  content_type: string;
  download_url: string;
  created_at: string;
}

interface SystemHealthInfo {
  status: string;
  database: { ok: boolean; dialect: string; latency_ms: number };
  redis: { status: string };
  storage: { backend: string };
  mailer: { mode: string };
  totals: { tenants: number; agents: number; conversations: number; customer_profiles: number };
}

type TabKey =
  | 'dashboard'
  | 'agents'
  | 'models'
  | 'flows'
  | 'rag'
  | 'plugins'
  | 'wa'
  | 'templates'
  | 'voice'
  | 'roles'
  | 'contacts'
  | 'customers'
  | 'inbox'
  | 'approvals'
  | 'evals'
  | 'campaigns'
  | 'payments'
  | 'team'
  | 'reports'
  | 'superadmin';

const VALID_TABS: TabKey[] = [
  'dashboard', 'agents', 'models', 'flows', 'rag', 'plugins', 'wa', 'templates',
  'voice', 'roles', 'contacts', 'customers', 'inbox', 'approvals', 'evals',
  'campaigns', 'payments', 'team', 'reports', 'superadmin',
];

function getInitialTabFromUrl(): TabKey {
  const parts = window.location.pathname.replace(/^\/+|\/+$/g, '').split('/').filter(Boolean);
  const seg = (parts[0] === 'account' ? parts[1] : parts[0]) as TabKey | undefined;
  if (seg && VALID_TABS.includes(seg)) return seg;
  const qp = new URLSearchParams(window.location.search).get('page') as TabKey | null;
  return qp && VALID_TABS.includes(qp) ? qp : 'dashboard';
}

function getInitialAuthModeFromUrl(): 'login' | 'signup' | 'forgot' | 'reset' {
  const seg = window.location.pathname.replace(/^\/+|\/+$/g, '').split('/')[0];
  if (seg === 'signup') return 'signup';
  if (seg === 'forgot-password') return 'forgot';
  if (seg === 'reset-password') return 'reset';
  return 'login';
}

export default function App() {
  const [token, setToken] = useState<string | null>(() => localStorage.getItem('agentos_token'));
  const [me, setMe] = useState<MeInfo | null>(null);
  const [tab, setTab] = useState<TabKey>(getInitialTabFromUrl);
  const [authMode, setAuthMode] = useState<'login' | 'signup' | 'forgot' | 'reset'>(getInitialAuthModeFromUrl);
  const [authLoading, setAuthLoading] = useState(false);

  useEffect(() => {
    if (!token || !me) {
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

    const parts = window.location.pathname.replace(/^\/+|\/+$/g, '').split('/').filter(Boolean);
    const currentPage = parts[0] === 'account' ? parts[1] || '' : parts[0] || '';
    const existingSub = parts[0] === 'account' ? parts[2] : parts[1];
    const subTab = ['reports', 'campaigns', 'customers'].includes(tab) && currentPage === tab && existingSub
      ? `/${existingSub}`
      : '';
    const targetPath = `/account/${tab}${subTab}`;
    if (window.location.pathname !== targetPath || window.location.search) {
      window.history.replaceState(null, '', targetPath);
    }
  }, [token, me, tab, authMode]);

  useEffect(() => {
    const onPopState = () => {
      setTab(getInitialTabFromUrl());
      setAuthMode(getInitialAuthModeFromUrl());
    };
    window.addEventListener('popstate', onPopState);
    return () => window.removeEventListener('popstate', onPopState);
  }, []);
  const [email, setEmail] = useState('premranjan.pro@gmail.com');
  const [password, setPassword] = useState('');
  const [resetCode, setResetCode] = useState('');
  const [resetNewPassword, setResetNewPassword] = useState('');
  const [verifyCode, setVerifyCode] = useState('');
  const [authInfoMsg, setAuthInfoMsg] = useState('');
  const [signupTenantName, setSignupTenantName] = useState('');
  const [signupTenantSlug, setSignupTenantSlug] = useState('');
  const [signupFullName, setSignupFullName] = useState('');
  const [authError, setAuthError] = useState('');
  const [notice, setNotice] = useState('');

  // Priority 1 & 2 Enterprise state
  const [approvals, setApprovals] = useState<ApprovalItem[]>([]);
  const [adminLogs, setAdminLogs] = useState<AdminLogItem[]>([]);
  const [quotaPlan, setQuotaPlan] = useState('pro');
  const [quotaTokens, setQuotaTokens] = useState(500000);
  const [quotaVoice, setQuotaVoice] = useState(300);
  const [quotaRpm, setQuotaRpm] = useState(120);
  const [sysHealth, setSysHealth] = useState<SystemHealthInfo | null>(null);
  const [customerProfiles, setCustomerProfiles] = useState<CustomerProfileItem[]>([]);
  const [showProfileMenu, setShowProfileMenu] = useState(false);
  const [showNotifMenu, setShowNotifMenu] = useState(false);
  const [openNavGroup, setOpenNavGroup] = useState<string | null>(null);
  const [govTenant, setGovTenant] = useState<TenantItem | null>(null);
  const [govStatus, setGovStatus] = useState('active');
  const [govBlockedUntil, setGovBlockedUntil] = useState('');
  const [govAllowIps, setGovAllowIps] = useState('');
  const [govBlockIps, setGovBlockIps] = useState('');
  const [showDefaultQuotaModal, setShowDefaultQuotaModal] = useState(false);
  const [quotaModalTenant, setQuotaModalTenant] = useState<TenantItem | null>(null);
  const [eventHookTool, setEventHookTool] = useState<{ id: string; name: string } | null>(null);
  const [showCopilot, setShowCopilot] = useState(false);
  const [showProfileModal, setShowProfileModal] = useState(false);
  const [showPasswordModal, setShowPasswordModal] = useState(false);
  const [showAddAgentModal, setShowAddAgentModal] = useState(false);
  const [showAddModelModal, setShowAddModelModal] = useState(false);
  const [editFullName, setEditFullName] = useState('');
  const [curPwd, setCurPwd] = useState('');
  const [newPwd, setNewPwd] = useState('');
  const [evalPrompt, setEvalPrompt] = useState('Be extra concise and always show pricing clearly.');
  const [shadowResults, setShadowResults] = useState<string>('');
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

  const [agents, setAgents] = useState<AgentItem[]>([]);
  const [selectedAgentId, setSelectedAgentId] = useState<string>('');
  const [newAgentName, setNewAgentName] = useState('');
  const [newAgentSlug, setNewAgentSlug] = useState('');
  const [newAgentIsPublic, setNewAgentIsPublic] = useState(false);
  const [newAgentPrompt, setNewAgentPrompt] = useState('');

  const [tenants, setTenants] = useState<TenantItem[]>([]);
  const [conversations, setConversations] = useState<ConvItem[]>([]);

  // RAG state
  const [kbs, setKbs] = useState<KBItem[]>([]);
  const [newKbName, setNewKbName] = useState('');
  const [selectedKbId, setSelectedKbId] = useState('');
  const [uploadFile, setUploadFile] = useState<File | null>(null);
  const [ragQuery, setRagQuery] = useState('');
  const [ragHits, setRagHits] = useState<string>('');

  // Plugins & Tools state
  const [marketplace, setMarketplace] = useState<PluginItem[]>([]);
  const [installPluginId, setInstallPluginId] = useState('google-calendar');
  const [pluginCredsJson, setPluginCredsJson] = useState('{"access_token": "mock_gcal_token", "calendar_id": "primary"}');
  const [tools, setTools] = useState<ToolItem[]>([]);
  const [oaName, setOaName] = useState('Business API');
  const [oaBaseUrl, setOaBaseUrl] = useState('http://localhost:8001');
  const [oaSpecText, setOaSpecText] = useState('');

  // Channels state
  const [waWabaId, setWaWabaId] = useState('');
  const [waPhoneId, setWaPhoneId] = useState('');
  const [waToken, setWaToken] = useState('');
  const [waSecret, setWaSecret] = useState('');
  const [waVerify, setWaVerify] = useState('agentos_verify');

  const [lkUrl, setLkUrl] = useState('');
  const [lkKey, setLkKey] = useState('');
  const [lkSecret, setLkSecret] = useState('');
  const [lkDid, setLkDid] = useState('');

  // WhatsApp Templates state
  const [waChannels, setWaChannels] = useState<{ id: string; phone_number_id: string }[]>([]);
  const [waTemplates, setWaTemplates] = useState<{ id: string; name: string; category: string; body_text: string }[]>([]);
  const [tplChannelId, setTplChannelId] = useState('');
  const [tplName, setTplName] = useState('');
  const [tplBody, setTplBody] = useState('');

  // Conditional WhatsApp CRM + Multi-Model AI Studio state
  const [waConnected, setWaConnected] = useState(false);
  const [contacts, setContacts] = useState<{ id: string; channel: string; display_name: string; phone_e164?: string; last_message_preview: string; unread_count: number }[]>([]);
  const [models, setModels] = useState<{ id: string; scope: string; display_name: string; provider: string; model_id: string; base_url: string }[]>([]);
  const [selectedModelId, setSelectedModelId] = useState('');
  const [mDisplayName, setMDisplayName] = useState('Groq Llama 3.3 70B');
  const [mProvider, setMProvider] = useState('groq');
  const [mModelId, setMModelId] = useState('llama-3.3-70b-versatile');
  const [mBaseUrl, setMBaseUrl] = useState('https://api.groq.com/openai/v1');
  const [mApiKey, setMApiKey] = useState('');
  const [mIsGlobal, setMIsGlobal] = useState(false);
  const [kbRole, setKbRole] = useState('all');
  const [rolesList, setRolesList] = useState<{ id: string; role_key: string; display_name: string; industry: string; description: string }[]>([]);
  const [newRoleKey, setNewRoleKey] = useState('');
  const [newRoleName, setNewRoleName] = useState('');
  const [newRoleDesc, setNewRoleDesc] = useState('');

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
        apiRequest<{ id: string; channel: string; display_name: string; phone_e164?: string; last_message_preview: string; unread_count: number }[]>('/api/v1/contacts', {}, tok).catch(() => []),
        apiRequest<{ id: string; scope: string; display_name: string; provider: string; model_id: string; base_url: string }[]>('/api/v1/models', {}, tok).catch(() => []),
      ]);
      setAgents(agList);
      if (agList[0] && !selectedAgentId) setSelectedAgentId(agList[0].id);
      setConversations(convList);
      setKbs(kbList);
      if (kbList[0] && !selectedKbId) setSelectedKbId(kbList[0].id);
      setTools(toolList);
      setWaChannels(waChList);
      if (waChList[0] && !tplChannelId) setTplChannelId(waChList[0].id);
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
        apiRequest<{ id: string; role_key: string; display_name: string; industry: string; description: string }[]>('/api/v1/roles', {}, tok).catch(() => []),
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

  async function handleLogin(e: FormEvent) {
    e.preventDefault();
    setAuthError('');
    setAuthLoading(true);
    try {
      const res = await apiRequest<{ access_token: string }>('/api/v1/auth/login', {
        method: 'POST',
        body: JSON.stringify({ email: email.trim(), password }),
      });
      localStorage.setItem('agentos_token', res.access_token);
      setTab('dashboard');
      setToken(res.access_token);
    } catch (err) {
      setAuthError((err as Error).message);
    } finally {
      setAuthLoading(false);
    }
  }

  async function handleSignup(e: FormEvent) {
    e.preventDefault();
    setAuthError('');
    setAuthLoading(true);
    try {
      const res = await apiRequest<{ access_token: string }>('/api/v1/auth/register-tenant', {
        method: 'POST',
        body: JSON.stringify({
          tenant_name: signupTenantName,
          tenant_slug: signupTenantSlug,
          full_name: signupFullName,
          email: email.trim(),
          password,
        }),
      });
      localStorage.setItem('agentos_token', res.access_token);
      setTab('dashboard');
      setToken(res.access_token);
    } catch (err) {
      setAuthError((err as Error).message);
    } finally {
      setAuthLoading(false);
    }
  }

  async function decideApproval(approvalId: string, decision: 'approve' | 'reject') {
    if (!token) return;
    await apiRequest(
      `/api/v1/approvals/${approvalId}/decide`,
      { method: 'POST', body: JSON.stringify({ decision }) },
      token
    );
    setNotice(`Approval ${decision}d.`);
    if (me) await refreshTenantData(token, me);
  }

  async function updateQuota(tenantId: string) {
    if (!token) return;
    await apiRequest(
      `/api/v1/admin/tenants/${tenantId}/quota`,
      {
        method: 'POST',
        body: JSON.stringify({
          plan: quotaPlan,
          monthly_token_limit: Number(quotaTokens),
          voice_minutes_limit: Number(quotaVoice),
          api_rpm_limit: Number(quotaRpm),
        }),
      },
      token
    );
    setNotice(`Updated quota & plan (${quotaPlan}, ${quotaRpm} RPM) for tenant.`);
    if (me) await refreshTenantData(token, me);
  }

  async function handleUpdateProfile(e: FormEvent) {
    e.preventDefault();
    if (!token || !me) return;
    const updated = await apiRequest<MeInfo>(
      '/api/v1/auth/me',
      { method: 'PATCH', body: JSON.stringify({ full_name: editFullName }) },
      token
    );
    setMe(updated);
    setShowProfileModal(false);
    setNotice('Profile updated!');
  }

  async function handleChangePassword(e: FormEvent) {
    e.preventDefault();
    if (!token) return;
    await apiRequest(
      '/api/v1/auth/change-password',
      { method: 'POST', body: JSON.stringify({ current_password: curPwd, new_password: newPwd }) },
      token
    );
    setCurPwd('');
    setNewPwd('');
    setShowPasswordModal(false);
    setNotice('Password changed successfully!');
  }

  async function runShadowReplay(e: FormEvent) {
    e.preventDefault();
    if (!token || !selectedAgentId) return;
    const res = await apiRequest<unknown>(
      '/api/v1/ops/shadow-replay',
      {
        method: 'POST',
        body: JSON.stringify({
          agent_id: selectedAgentId,
          candidate_system_prompt: evalPrompt,
          limit: 5,
        }),
      },
      token
    );
    setShadowResults(JSON.stringify(res, null, 2));
    setNotice('Shadow replay complete.');
  }

  async function sendCampaign(e: FormEvent) {
    e.preventDefault();
    if (!token || !campName || !campTplId) return;
    const recipients = campPhones
      .split(',')
      .map((p) => p.trim())
      .filter(Boolean)
      .map((phone) => ({ phone }));
    const res = await apiRequest<CampaignItem>(
      '/api/v1/campaigns/whatsapp',
      {
        method: 'POST',
        body: JSON.stringify({ name: campName, template_id: campTplId, recipients }),
      },
      token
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
      {
        method: 'PATCH',
        body: JSON.stringify({
          brand_color: brandColor,
          brand_logo_url: brandLogoUrl,
          custom_domain: customDomain,
        }),
      },
      token
    );
    setNotice('White-label branding saved! Public chat widget updated.');
  }

  async function generateCsvReport(e: FormEvent) {
    e.preventDefault();
    if (!token) return;
    const headers = csvHeaders.split(',').map((h) => h.trim()).filter(Boolean);
    const rows = csvRows
      .split('\n')
      .map((line) => line.trim())
      .filter(Boolean)
      .map((line) => line.split(',').map((cell) => cell.trim()));
    const res = await apiRequest<FileItem>(
      '/api/v1/files/generate-csv',
      { method: 'POST', body: JSON.stringify({ filename: csvFilename, headers, rows }) },
      token
    );
    setFilesList((prev) => [res, ...prev]);
    setNotice(`Generated report: ${res.filename}`);
  }

  async function generatePdfReport() {
    if (!token) return;
    const lines = csvRows.split('\n').map((l) => l.trim()).filter(Boolean);
    const res = await apiRequest<FileItem>(
      '/api/v1/files/generate-pdf',
      {
        method: 'POST',
        body: JSON.stringify({
          filename: csvFilename.replace(/\.csv$/i, '') + '.pdf',
          title: 'AgentOS Summary Report',
          lines: lines.length ? lines : ['No rows supplied'],
        }),
      },
      token
    );
    setFilesList((prev) => [res, ...prev]);
    setNotice(`Generated PDF report: ${res.filename}`);
  }

  async function impersonateTenant(tenantId: string) {
    if (!token) return;
    const res = await apiRequest<{ access_token: string }>(
      `/api/v1/admin/tenants/${tenantId}/impersonate`,
      { method: 'POST' },
      token
    );
    localStorage.setItem('agentos_token', res.access_token);
    setToken(res.access_token);
    setTab('agents');
  }

  async function exitImpersonation() {
    if (!token) return;
    const res = await apiRequest<{ access_token: string }>(
      '/api/v1/admin/exit-impersonation',
      { method: 'POST' },
      token
    );
    localStorage.setItem('agentos_token', res.access_token);
    setToken(res.access_token);
    setTab('superadmin');
  }

  async function toggleBlockTenant(t: TenantItem) {
    if (!token) return;
    const nextStatus = t.status === 'active' ? 'suspended' : 'active';
    await apiRequest(
      `/api/v1/admin/tenants/${t.id}/status`,
      { method: 'PATCH', body: JSON.stringify({ status: nextStatus }) },
      token
    );
    setNotice(`Tenant ${t.slug} is now ${nextStatus}`);
    if (me) await refreshTenantData(token, me);
  }

  async function createWaTemplate(e: FormEvent) {
    e.preventDefault();
    if (!token || !tplChannelId || !tplName || !tplBody) return;
    await apiRequest(
      '/api/v1/channels/whatsapp/templates',
      {
        method: 'POST',
        body: JSON.stringify({
          channel_id: tplChannelId,
          name: tplName,
          category: 'UTILITY',
          language: 'en_US',
          body_text: tplBody,
        }),
      },
      token
    );
    setTplName('');
    setTplBody('');
    setNotice('Meta WhatsApp template created!');
    if (me) await refreshTenantData(token, me);
  }

  async function provisionBlueprint(industry: string) {
    if (!token) return;
    try {
      const res = await apiRequest<{ public_slug: string }>(
        `/api/v1/ops/blueprints/${industry}/provision`,
        { method: 'POST' },
        token
      );
      setNotice(`Provisioned ${industry} pack! Public URL: /chat/${res.public_slug}`);
      if (me) await refreshTenantData(token, me);
    } catch (err) {
      setNotice(`Error: ${(err as Error).message}`);
    }
  }

  async function createAgent(e: FormEvent) {
    e.preventDefault();
    if (!token || !newAgentName || !newAgentSlug) return;
    const created = await apiRequest<AgentItem>(
      '/api/v1/agents',
      {
        method: 'POST',
        body: JSON.stringify({
          name: newAgentName,
          slug: newAgentSlug,
          is_public: newAgentIsPublic,
          system_prompt: newAgentPrompt.trim() || 'You are a specialized internal task AI agent.',
          model_config_id: selectedModelId || null,
        }),
      },
      token
    );
    setAgents((prev) => [created, ...prev]);
    setSelectedAgentId(created.id);
    setNewAgentName('');
    setNewAgentSlug('');
    setNewAgentIsPublic(false);
    setNewAgentPrompt('');
  }

  async function handleAddModel(e: FormEvent) {
    e.preventDefault();
    if (!token || !mDisplayName || !mModelId) return;
    const endpoint = mIsGlobal && me?.is_superadmin ? '/api/v1/admin/models' : '/api/v1/models';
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
        }),
      },
      token
    );
    setMDisplayName('');
    setMApiKey('');
    setNotice('AI Model added!');
    if (me) await refreshTenantData(token, me);
  }

  async function testWaHealth(channelId: string) {
    if (!token) return;
    const res = await apiRequest<{ healthy: boolean; summary?: string; field?: string }>(
      `/api/v1/channels/whatsapp/${channelId}/test-health`,
      { method: 'POST' },
      token
    );
    setNotice(res.healthy ? 'WhatsApp Channel is Healthy!' : `Meta Error (${res.field || 'check'}): ${res.summary}`);
  }

  async function createKb(e: FormEvent) {
    e.preventDefault();
    if (!token || !newKbName) return;
    const created = await apiRequest<KBItem>(
      '/api/v1/knowledge-bases',
      { method: 'POST', body: JSON.stringify({ name: newKbName, audience_role: kbRole }) },
      token
    );
    setKbs((prev) => [created, ...prev]);
    setSelectedKbId(created.id);
    setNewKbName('');
    setNotice(`Created Knowledge Group (${kbRole}): ${created.name}`);
  }

  async function seedIndustryRoles(ind: string) {
    if (!token) return;
    const created = await apiRequest<unknown[]>(
      '/api/v1/roles/seed-industry',
      { method: 'POST', body: JSON.stringify({ industry: ind }) },
      token
    );
    setNotice(`Seeded ${created.length} roles for ${ind.toUpperCase()}!`);
    if (me) await refreshTenantData(token, me);
  }

  async function handleCreateRole(e: FormEvent) {
    e.preventDefault();
    if (!token || !newRoleKey || !newRoleName) return;
    await apiRequest(
      '/api/v1/roles',
      {
        method: 'POST',
        body: JSON.stringify({ role_key: newRoleKey, display_name: newRoleName, description: newRoleDesc }),
      },
      token
    );
    setNewRoleKey('');
    setNewRoleName('');
    setNewRoleDesc('');
    setNotice('Custom user role created!');
    if (me) await refreshTenantData(token, me);
  }

  async function handleUploadDoc(e: FormEvent) {
    e.preventDefault();
    if (!token || !selectedKbId || !uploadFile) return;
    const form = new FormData();
    form.append('file', uploadFile);
    const res = await apiRequest<{ filename: string; chunks_created: number }>(
      `/api/v1/knowledge-bases/${selectedKbId}/documents`,
      { method: 'POST', body: form },
      token
    );
    setNotice(`Ingested ${res.filename} (${res.chunks_created} chunks)`);
    if (selectedAgentId) {
      await apiRequest(`/api/v1/agents/${selectedAgentId}/knowledge-bases/${selectedKbId}`, { method: 'POST' }, token);
    }
  }

  async function handleRagSearch(e: FormEvent) {
    e.preventDefault();
    if (!token || !selectedKbId || !ragQuery) return;
    const hits = await apiRequest<unknown[]>(
      `/api/v1/knowledge-bases/${selectedKbId}/search`,
      { method: 'POST', body: JSON.stringify({ query: ragQuery, top_k: 3 }) },
      token
    );
    setRagHits(JSON.stringify(hits, null, 2));
  }

  async function handleImportOpenApi(e: FormEvent) {
    e.preventDefault();
    if (!token || !oaSpecText) return;
    try {
      const parsed = JSON.parse(oaSpecText);
      const res = await apiRequest<{ tools_imported: number }>(
        '/api/v1/tools/import-openapi',
        {
          method: 'POST',
          body: JSON.stringify({
            connection_name: oaName,
            base_url: oaBaseUrl,
            spec_json: parsed,
            allow_private_network: true,
          }),
        },
        token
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
      await apiRequest(
        `/api/v1/plugins/${installPluginId}/install`,
        { method: 'POST', body: JSON.stringify({ credentials: creds }) },
        token
      );
      setNotice(`Installed plugin '${installPluginId}' (credentials encrypted in Vault)!`);
    } catch (err) {
      setNotice(`Error: ${(err as Error).message}`);
    }
  }

  async function approveTool(toolId: string) {
    if (!token) return;
    await apiRequest(`/api/v1/tools/${toolId}/approve`, { method: 'POST' }, token);
    if (selectedAgentId) {
      await apiRequest(`/api/v1/agents/${selectedAgentId}/tools/${toolId}`, { method: 'POST' }, token);
    }
    setNotice('Tool approved & attached to selected agent.');
    if (me) await refreshTenantData(token, me);
  }

  async function connectWhatsApp(e: FormEvent) {
    e.preventDefault();
    if (!token || !selectedAgentId) return;
    const res = await apiRequest<{ webhook_url: string }>(
      '/api/v1/channels/whatsapp/connect',
      {
        method: 'POST',
        body: JSON.stringify({
          agent_id: selectedAgentId,
          waba_id: waWabaId,
          phone_number_id: waPhoneId,
          access_token: waToken,
          app_secret: waSecret,
          verify_token: waVerify,
        }),
      },
      token
    );
    setNotice(`WhatsApp connected! Webhook URL: ${res.webhook_url}`);
  }

  async function connectLiveKit(e: FormEvent) {
    e.preventDefault();
    if (!token || !selectedAgentId) return;
    const res = await apiRequest<{ webhook_base: string }>(
      '/api/v1/channels/voice/connect',
      {
        method: 'POST',
        body: JSON.stringify({
          agent_id: selectedAgentId,
          provider: 'livekit',
          livekit_url: lkUrl,
          livekit_api_key: lkKey,
          livekit_api_secret: lkSecret,
          phone_did: lkDid || null,
        }),
      },
      token
    );
    setNotice(`LiveKit Voice connected! Webhook base: ${res.webhook_base}`);
  }

  async function handleForgotPassword(e: FormEvent) {
    e.preventDefault();
    setAuthError('');
    setAuthInfoMsg('');
    try {
      await apiRequest('/api/v1/auth/forgot-password', {
        method: 'POST',
        body: JSON.stringify({ email }),
      });
      setAuthInfoMsg('If that email exists, a 6-digit reset code was sent.');
      setAuthMode('reset');
    } catch (err) {
      setAuthError((err as Error).message);
    }
  }

  async function handleResetPassword(e: FormEvent) {
    e.preventDefault();
    setAuthError('');
    setAuthInfoMsg('');
    try {
      await apiRequest('/api/v1/auth/reset-password', {
        method: 'POST',
        body: JSON.stringify({ email, code: resetCode, new_password: resetNewPassword }),
      });
      setAuthInfoMsg('Password updated! Please sign in with your new password.');
      setAuthMode('login');
    } catch (err) {
      setAuthError((err as Error).message);
    }
  }

  async function handleVerifyEmail(e: FormEvent) {
    e.preventDefault();
    if (!token || !me) return;
    await apiRequest('/api/v1/auth/verify-email', {
      method: 'POST',
      body: JSON.stringify({ email: me.email, code: verifyCode }),
    }, token);
    setMe({ ...me, email_verified: true });
    setVerifyCode('');
    setNotice('Email verified successfully!');
  }

  async function handleResendVerification() {
    if (!token || !me) return;
    await apiRequest('/api/v1/auth/resend-verification', {
      method: 'POST',
      body: JSON.stringify({ email: me.email }),
    }, token);
    setNotice(`Verification code sent to ${me.email}`);
  }

  async function toggleTakeover(conv: ConvItem) {
    if (!token) return;
    const action = conv.status === 'human_assigned' ? 'handback' : 'takeover';
    await apiRequest(`/api/v1/conversations/${conv.id}/${action}`, { method: 'POST' }, token);
    const updated = await apiRequest<ConvItem[]>('/api/v1/conversations', {}, token);
    setConversations(updated);
  }

  if (!token || !me) {
    return (
      <div className="auth-shell">
        <div className="auth-card">
          <div style={{ display: 'flex', gap: 8, marginBottom: 16 }}>
            <button
              type="button"
              className={`btn ${authMode === 'login' ? 'btn-primary' : ''}`}
              style={{ flex: 1 }}
              onClick={() => { setAuthMode('login'); setAuthError(''); }}
            >
              Sign In
            </button>
            <button
              type="button"
              className={`btn ${authMode === 'signup' ? 'btn-primary' : ''}`}
              style={{ flex: 1 }}
              onClick={() => { setAuthMode('signup'); setAuthError(''); }}
            >
              Create Tenant
            </button>
          </div>
          <h2 style={{ marginTop: 0, marginBottom: 4 }}>
            {authMode === 'login' ? 'AgentOS Studio Login' : 'Create Your AI Workspace'}
          </h2>
          <p style={{ fontSize: 13, color: '#64748b', marginTop: 0 }}>
            {authMode === 'login'
              ? <>Sign in as Tenant Admin or Superuser (<code>premranjan.pro@gmail.com</code>).</>
              : 'Launch a multi-channel AI agent & WhatsApp CRM workspace in seconds.'}
          </p>
          {authMode === 'login' ? (
            <form onSubmit={handleLogin} style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
              <input value={email} onChange={(e) => setEmail(e.target.value)} placeholder="Email" required />
              <input type="password" value={password} onChange={(e) => setPassword(e.target.value)} placeholder="Password" required />
              {authError && <div style={{ color: '#dc2626', fontSize: 13 }}>{authError}</div>}
              {authInfoMsg && <div style={{ color: '#16a34a', fontSize: 13 }}>{authInfoMsg}</div>}
              <button type="submit" className="btn btn-primary" style={{ padding: 11 }} disabled={authLoading}>
                {authLoading ? 'Signing in...' : 'Sign In'}
              </button>
              <button
                type="button"
                onClick={() => { setAuthMode('forgot'); setAuthError(''); setAuthInfoMsg(''); }}
                style={{ background: 'none', border: 'none', color: '#4f46e5', fontSize: 12, cursor: 'pointer', textAlign: 'right' }}
              >
                Forgot Password?
              </button>
            </form>
          ) : authMode === 'forgot' ? (
            <form onSubmit={handleForgotPassword} style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
              <input value={email} onChange={(e) => setEmail(e.target.value)} placeholder="Account Email" required />
              {authError && <div style={{ color: '#dc2626', fontSize: 13 }}>{authError}</div>}
              <button type="submit" className="btn btn-primary" style={{ padding: 11 }}>
                Send Reset Code
              </button>
              <button type="button" className="btn" onClick={() => setAuthMode('login')}>Back to Sign In</button>
            </form>
          ) : authMode === 'reset' ? (
            <form onSubmit={handleResetPassword} style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
              <input value={email} onChange={(e) => setEmail(e.target.value)} placeholder="Account Email" required />
              <input value={resetCode} onChange={(e) => setResetCode(e.target.value)} placeholder="6-digit Reset Code" required />
              <input type="password" value={resetNewPassword} onChange={(e) => setResetNewPassword(e.target.value)} placeholder="New Password (min 8 chars)" required />
              {authError && <div style={{ color: '#dc2626', fontSize: 13 }}>{authError}</div>}
              {authInfoMsg && <div style={{ color: '#16a34a', fontSize: 13 }}>{authInfoMsg}</div>}
              <button type="submit" className="btn btn-primary" style={{ padding: 11 }}>
                Update Password
              </button>
            </form>
          ) : (
            <form onSubmit={handleSignup} style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
              <input value={signupTenantName} onChange={(e) => setSignupTenantName(e.target.value)} placeholder="Business / Workspace Name" required />
              <input value={signupTenantSlug} onChange={(e) => setSignupTenantSlug(e.target.value)} placeholder="Workspace Slug (e.g. acme-dental)" required />
              <input value={signupFullName} onChange={(e) => setSignupFullName(e.target.value)} placeholder="Your Full Name" required />
              <input value={email} onChange={(e) => setEmail(e.target.value)} placeholder="Work Email" required />
              <input type="password" value={password} onChange={(e) => setPassword(e.target.value)} placeholder="Password" required />
              {authError && <div style={{ color: '#dc2626', fontSize: 13 }}>{authError}</div>}
              <button type="submit" className="btn btn-primary" style={{ padding: 11 }} disabled={authLoading}>
                {authLoading ? 'Creating Workspace...' : 'Create Workspace & Sign In'}
              </button>
            </form>
          )}
        </div>
      </div>
    );
  }

  const pendingApprovalsCount = approvals.filter((a) => a.status === 'pending').length;
  const canDo = (key: TabKey, action: 'read' | 'add' | 'edit') => {
    if (me.is_superadmin || me.role === 'owner') return true;
    const perms = me.menu_permissions;
    if (perms && Object.keys(perms).length > 0) {
      if (perms['*'] && (perms['*'].includes(action) || perms['*'].includes('*'))) return true;
      if (perms[key] && (perms[key].includes(action) || perms[key].includes('*'))) return true;
      return false;
    }
    if (!canSeeTab(key)) return false;
    return me.role !== 'viewer' || action === 'read';
  };

  const canSeeTab = (key: TabKey) => {
    if (me.is_superadmin || me.role === 'owner') return true;
    const perms = me.menu_permissions;
    if (perms && Object.keys(perms).length > 0) {
      return Boolean(perms['*'] || (perms[key] && perms[key].length > 0));
    }
    return (me.allowed_menus || ['*']).includes('*') || (me.allowed_menus || []).includes(key);
  };

  const navGroups: {
    id: string;
    label: string;
    items: { key: TabKey; label: string; badge?: number }[];
  }[] = [
    {
      id: 'ai-studio',
      label: 'AI Studio',
      items: ([
        { key: 'agents' as TabKey, label: 'Agents' },
        { key: 'models' as TabKey, label: 'AI Models' },
        { key: 'flows' as TabKey, label: 'Flow Builder' },
        { key: 'rag' as TabKey, label: 'RAG Knowledge' },
        { key: 'roles' as TabKey, label: 'User Roles' },
        { key: 'plugins' as TabKey, label: 'Plugins & APIs' },
        { key: 'evals' as TabKey, label: 'Evals & Replay' },
      ]).filter((item) => canSeeTab(item.key)),
    },
    {
      id: 'channels',
      label: 'Channels',
      items: ([
        { key: 'wa' as TabKey, label: 'WhatsApp' },
        { key: 'templates' as TabKey, label: 'WA Templates' },
        ...(waConnected ? [{ key: 'contacts' as TabKey, label: 'WA Contacts' }] : []),
        { key: 'voice' as TabKey, label: 'Voice & LiveKit' },
      ]).filter((item) => canSeeTab(item.key)),
    },
    {
      id: 'operations',
      label: 'Operations',
      items: ([
        { key: 'inbox' as TabKey, label: 'Live Inbox' },
        { key: 'approvals' as TabKey, label: 'Approvals', badge: pendingApprovalsCount },
        { key: 'campaigns' as TabKey, label: 'Campaigns & Brand' },
      ]).filter((item) => canSeeTab(item.key)),
    },
    {
      id: 'customers-billing',
      label: 'Customers & Billing',
      items: ([
        { key: 'customers' as TabKey, label: 'Customers & Wallets' },
        { key: 'payments' as TabKey, label: 'Payments & Gateways' },
      ]).filter((item) => canSeeTab(item.key)),
    },
    {
      id: 'admin-security',
      label: 'Admin & Security',
      items: ([
        { key: 'team' as TabKey, label: 'Team & Permissions' },
      ]).filter((item) => canSeeTab(item.key)),
    },
  ].filter((g) => g.items.length > 0);

  return (
    <div className="top-shell">
      {/* Top Header: Left Logo & Tenant Name | Right Notification, Settings, Profile & Logout */}
      <header className="top-header">
        <div className="brand-box">
          {brandLogoUrl ? (
            <img src={brandLogoUrl} alt="Logo" style={{ width: 36, height: 36, borderRadius: 10, objectFit: 'cover' }} />
          ) : (
            <div className="brand-logo">{(me.active_tenant_slug || 'A').slice(0, 1).toUpperCase()}</div>
          )}
          <div>
            <div style={{ fontWeight: 700, fontSize: 15 }}>
              {me.active_tenant_slug ? `Tenant: ${me.active_tenant_slug}` : 'AgentOS Platform'}
            </div>
            <div style={{ fontSize: 11, color: '#94a3b8' }}>
              {me.is_superadmin ? 'Platform Superadmin' : 'Workspace Admin'} • {conversations.length} chats
            </div>
          </div>
          {me.is_superadmin && tenants.length > 0 && (
            <select
              value={me.active_tenant_id || ''}
              onChange={(e) => {
                if (!e.target.value && me.impersonated_by) void exitImpersonation();
                else if (e.target.value) void impersonateTenant(e.target.value);
              }}
              style={{ marginLeft: 12, background: '#1e293b', color: '#f8fafc', borderColor: '#334155', fontSize: 12, padding: '6px 10px' }}
            >
              <option value="">Platform Scope (Superadmin)</option>
              {tenants.map((t) => (
                <option key={t.id} value={t.id}>Switch to: {t.name}</option>
              ))}
            </select>
          )}
        </div>

        <div className="header-actions">
          {me.active_tenant_id && (
            <button
              type="button"
              className="btn btn-primary"
              style={{ padding: '6px 12px', fontSize: 12 }}
              onClick={() => setShowCopilot((v) => !v)}
            >
              Ask Puruva AI
            </button>
          )}
          {me.impersonated_by && (
            <button className="btn" style={{ background: '#fef3c7', borderColor: '#f59e0b', color: '#92400e' }} onClick={exitImpersonation}>
              Exit Silent Login
            </button>
          )}
          <button
            type="button"
            className="icon-pill"
            onClick={() => { setShowNotifMenu((v) => !v); setShowProfileMenu(false); }}
            title="Notifications"
          >
            🔔 {pendingApprovalsCount > 0 && <span className="badge badge-warn">{pendingApprovalsCount}</span>}
          </button>
          <button
            type="button"
            className="icon-pill"
            onClick={() => setTab('campaigns')}
            title="Workspace Settings & Branding"
          >
            ⚙️ Settings
          </button>
          <button
            type="button"
            className="icon-pill"
            onClick={() => { setShowProfileMenu((v) => !v); setShowNotifMenu(false); }}
          >
            <span style={{ width: 22, height: 22, borderRadius: 999, background: '#4f46e5', color: '#fff', display: 'inline-flex', alignItems: 'center', justifyContent: 'center', fontSize: 11 }}>
              {(me.full_name || me.email).slice(0, 1).toUpperCase()}
            </span>
            <span>{me.full_name || me.email.split('@')[0]}</span>
          </button>

          {showNotifMenu && (
            <div className="dropdown-panel">
              <strong style={{ fontSize: 13 }}>Notifications</strong>
              <div style={{ fontSize: 12, color: '#64748b' }}>
                {pendingApprovalsCount} pending approval(s)
              </div>
              <button onClick={() => { setTab('approvals'); setShowNotifMenu(false); }}>View Approvals</button>
            </div>
          )}

          {showProfileMenu && (
            <div className="dropdown-panel">
              <div style={{ padding: '4px 6px', borderBottom: '1px solid #e2e8f0' }}>
                <div style={{ fontWeight: 700, fontSize: 13 }}>{me.full_name}</div>
                <div style={{ fontSize: 11, color: '#64748b' }}>{me.email}</div>
              </div>
              <button onClick={() => { setEditFullName(me.full_name); setShowProfileModal(true); setShowProfileMenu(false); }}>
                Update Profile
              </button>
              <button onClick={() => { setShowPasswordModal(true); setShowProfileMenu(false); }}>
                Change Password
              </button>
              <button className="btn-danger" onClick={() => { localStorage.removeItem('agentos_token'); setToken(null); setMe(null); setAuthMode('login'); }}>
                Logout
              </button>
            </div>
          )}
        </div>
      </header>

      {/* Top Horizontal Menu Bar with Parent Dropdown Sub-Menus (No Scrollbar) */}
      <nav className="top-nav" onMouseLeave={() => setOpenNavGroup(null)}>
        {me.is_superadmin && (
          <button
            className={`top-nav-btn ${tab === 'superadmin' ? 'active' : ''}`}
            onClick={() => { setTab('superadmin'); setOpenNavGroup(null); }}
          >
            Superuser Console
          </button>
        )}
        {canSeeTab('dashboard') && (
          <button
            className={`top-nav-btn ${tab === 'dashboard' ? 'active' : ''}`}
            onClick={() => { setTab('dashboard'); setOpenNavGroup(null); }}
          >
            Dashboard
          </button>
        )}
        {canSeeTab('reports') && (
          <button
            className={`top-nav-btn ${tab === 'reports' ? 'active' : ''}`}
            onClick={() => { setTab('reports'); setOpenNavGroup(null); }}
          >
            Reports
          </button>
        )}
        {navGroups.map((group) => {
          const isGroupActive = group.items.some((i) => i.key === tab);
          const activeItem = group.items.find((i) => i.key === tab);
          const isOpen = openNavGroup === group.id;
          const groupBadge = group.items.reduce((acc, i) => acc + (i.badge || 0), 0);
          return (
            <div
              key={group.id}
              className="nav-group"
              onMouseEnter={() => setOpenNavGroup(group.id)}
            >
              <button
                type="button"
                className={`top-nav-btn ${isGroupActive ? 'active' : ''}`}
                onClick={() => setOpenNavGroup(isOpen ? null : group.id)}
              >
                {group.label}
                {activeItem ? ` · ${activeItem.label}` : ''}
                {groupBadge > 0 && <span className="badge badge-warn" style={{ marginLeft: 6 }}>{groupBadge}</span>}
                <span style={{ marginLeft: 6, fontSize: 10, opacity: 0.7 }}>▾</span>
              </button>
              {isOpen && (
                <div className="nav-dropdown">
                  {group.items.map((item) => (
                    <button
                      key={item.key}
                      type="button"
                      className={`nav-sub-btn ${tab === item.key ? 'active' : ''}`}
                      onClick={() => {
                        setTab(item.key);
                        setOpenNavGroup(null);
                      }}
                    >
                      <span>{item.label}</span>
                      {item.badge && item.badge > 0 ? (
                        <span className="badge badge-warn">{item.badge}</span>
                      ) : null}
                    </button>
                  ))}
                </div>
              )}
            </div>
          );
        })}
      </nav>

      <main className="main-content">

      {!me.email_verified && !me.is_superadmin && (
        <form onSubmit={handleVerifyEmail} className="card" style={{ display: 'flex', gap: 8, alignItems: 'center', background: '#fffbeb', borderColor: '#fde68a', flexWrap: 'wrap' }}>
          <span style={{ fontSize: 13, color: '#92400e', fontWeight: 600 }}>
            Verify your email ({me.email}):
          </span>
          <input value={verifyCode} onChange={(e) => setVerifyCode(e.target.value)} placeholder="6-digit OTP" style={{ width: 130 }} required />
          <button type="submit" className="btn btn-primary">Verify</button>
          <button type="button" className="btn" onClick={() => void handleResendVerification()}>Resend Code</button>
        </form>
      )}

      {notice && (
        <div style={{ padding: 10, marginBottom: 14, borderRadius: 8, background: '#eef2ff', color: '#3730a3', fontSize: 13 }}>
          {notice}
        </div>
      )}

      {tab === 'superadmin' && me.is_superadmin && (
        <div>
          <div className="card">
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 10 }}>
              <h3 style={{ margin: 0 }}>Superadmin System Health Check</h3>
              <button className="btn" onClick={() => me && refreshTenantData(token, me)}>Refresh Health</button>
            </div>
            {sysHealth && (
              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(180px, 1fr))', gap: 10 }}>
                <div style={{ padding: 10, border: '1px solid #e2e8f0', borderRadius: 8 }}>
                  <div style={{ fontSize: 12, color: '#64748b' }}>Database ({sysHealth.database.dialect})</div>
                  <strong>{sysHealth.database.ok ? 'HEALTHY' : 'DOWN'} ({sysHealth.database.latency_ms} ms)</strong>
                </div>
                <div style={{ padding: 10, border: '1px solid #e2e8f0', borderRadius: 8 }}>
                  <div style={{ fontSize: 12, color: '#64748b' }}>Redis Cache / Rate Limit</div>
                  <strong>{sysHealth.redis.status}</strong>
                </div>
                <div style={{ padding: 10, border: '1px solid #e2e8f0', borderRadius: 8 }}>
                  <div style={{ fontSize: 12, color: '#64748b' }}>Storage &amp; Mailer</div>
                  <strong>{sysHealth.storage.backend.toUpperCase()} / {sysHealth.mailer.mode}</strong>
                </div>
                <div style={{ padding: 10, border: '1px solid #e2e8f0', borderRadius: 8 }}>
                  <div style={{ fontSize: 12, color: '#64748b' }}>Platform Totals</div>
                  <strong>{sysHealth.totals.tenants} Tenants • {sysHealth.totals.customer_profiles} Profiles</strong>
                </div>
              </div>
            )}
          </div>
          <div className="card">
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 10, marginBottom: 12 }}>
              <h3 style={{ margin: 0 }}>Superuser Tenant &amp; Quota Management ({tenants.length} Tenants)</h3>
              <button type="button" className="btn btn-primary" onClick={() => setShowDefaultQuotaModal(true)}>
                Platform Default Quota &amp; Controls
              </button>
            </div>
            <table className="data-table">
              <thead>
                <tr>
                  <th>Name</th><th>Slug</th><th>Status</th><th>Plan</th><th>Assigned Quota &amp; Usage</th><th>Action</th>
                </tr>
              </thead>
              <tbody>
                {tenants.map((t) => {
                  const qs = t.quota_summary;
                  return (
                    <tr key={t.id}>
                      <td>{t.name}</td>
                      <td><code>{t.slug}</code></td>
                      <td><span className={`badge ${t.status === 'active' ? 'badge-ok' : 'badge-warn'}`}>{t.status}</span></td>
                      <td>{qs?.plan || t.plan}</td>
                      <td style={{ fontSize: 12 }}>
                        {qs ? (
                          qs.is_unlimited ? (
                            <span><strong style={{ color: '#047857' }}>Unlimited</strong> • Used: {qs.tokens_used.toLocaleString()} mo / {qs.tokens_today.toLocaleString()} today • {qs.api_rpm_limit} RPM</span>
                          ) : (
                            <span><strong>{qs.tokens_used.toLocaleString()}</strong> / {qs.monthly_token_limit.toLocaleString()} mo • {qs.tokens_today.toLocaleString()} / {qs.daily_token_limit.toLocaleString()} today • {qs.api_rpm_limit} RPM</span>
                          )
                        ) : (
                          <span style={{ color: '#64748b' }}>Platform Default</span>
                        )}
                      </td>
                      <td style={{ display: 'flex', gap: 6 }}>
                        <button className="btn" onClick={() => impersonateTenant(t.id)}>Silent Login</button>
                        <button className="btn btn-primary" onClick={() => setQuotaModalTenant(t)}>Quota &amp; Usage</button>
                        <button
                          className="btn"
                          onClick={() => {
                            setGovTenant(t);
                            setGovStatus(t.status);
                            setGovBlockedUntil(t.blocked_until ? t.blocked_until.slice(0, 16) : '');
                            setGovAllowIps((t.superadmin_allowed_ips || []).join('\n'));
                            setGovBlockIps((t.superadmin_blocked_ips || []).join('\n'));
                          }}
                        >
                          Governance &amp; IP
                        </button>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          <DefaultQuotaModal
            open={showDefaultQuotaModal}
            onClose={() => setShowDefaultQuotaModal(false)}
            token={token}
            onSaved={(msg) => {
              setNotice(msg);
              if (me) void refreshTenantData(token, me);
            }}
          />
          <TenantQuotaModal
            tenantId={quotaModalTenant?.id || null}
            tenantName={quotaModalTenant?.name || ''}
            onClose={() => setQuotaModalTenant(null)}
            token={token}
            onSaved={(msg) => {
              setNotice(msg);
              if (me) void refreshTenantData(token, me);
            }}
          />
          <div className="card">
            <h3 style={{ marginTop: 0 }}>Global Q&amp;A Audit Logs ({adminLogs.length})</h3>
            <table className="data-table">
              <thead>
                <tr><th>Tenant</th><th>Channel</th><th>Role</th><th>Model</th><th>Message</th></tr>
              </thead>
              <tbody>
                {adminLogs.map((l) => (
                  <tr key={l.id}>
                    <td><code>{l.tenant_id.slice(0, 8)}</code></td>
                    <td>{l.channel}</td>
                    <td>{l.role}</td>
                    <td><code>{l.model_used || '-'}</code></td>
                    <td>{l.content.slice(0, 120)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {tab === 'agents' && (
        <div>
          <div className="page-header">
            <div>
              <h2 style={{ margin: 0, fontSize: 20 }}>AI Agents ({agents.length})</h2>
              <div style={{ fontSize: 12, color: '#64748b' }}>Create agents or provision 1-Click Industry Blueprints</div>
            </div>
            <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
              {['school', 'hospital', 'cab', 'ecommerce', 'hr'].map((ind) => (
                <button key={ind} onClick={() => provisionBlueprint(ind)}>
                  + {ind.toUpperCase()} Pack
                </button>
              ))}
              <button
                type="button"
                className="btn"
                onClick={async () => {
                  try {
                    const created = await apiRequest<AgentItem[]>('/api/v1/agents/specialist-pack', { method: 'POST' }, token);
                    setNotice(`Provisioned ${created.length} connected Specialist Agents (Sales, Follow-Up, Support)!`);
                    if (me) await refreshTenantData(token, me);
                  } catch (err) {
                    setNotice(err instanceof Error ? err.message : 'Failed to create specialist pack');
                  }
                }}
              >
                + 3 Specialist Agents Pack
              </button>
              <button className="btn-primary" onClick={() => setShowAddAgentModal(true)}>+ New Agent</button>
            </div>
          </div>
          <div className="card" style={{ padding: 0, overflow: 'hidden' }}>
            <table className="data-table">
              <thead>
                <tr><th>Name</th><th>Mode</th><th>Industry</th><th>Public Chat Link / Assigned Task</th><th>Actions</th></tr>
              </thead>
              <tbody>
                {agents.length === 0 ? (
                  <tr><td colSpan={5} style={{ textAlign: 'center', color: '#64748b', padding: 24 }}>No agents yet. Click &quot;+ New Agent&quot;.</td></tr>
                ) : agents.map((a) => (
                  <tr key={a.id}>
                    <td><strong>{a.name}</strong></td>
                    <td>
                      <span className={`badge ${a.is_public !== false ? 'badge-ok' : ''}`}>
                        {a.is_public !== false ? 'Public Customer Agent' : 'Internal Admin Task'}
                      </span>
                    </td>
                    <td><span className="badge">{a.industry}</span></td>
                    <td>
                      {a.is_public !== false ? (
                        <a href={`http://localhost:5174/?agent=${a.public_slug}`} target="_blank" rel="noreferrer">/chat/{a.public_slug}</a>
                      ) : (
                        <span style={{ fontSize: 12, color: '#475569' }}>
                          {a.system_prompt ? a.system_prompt.slice(0, 80) : 'Internal automated task agent'}
                        </span>
                      )}
                    </td>
                    <td>
                      <button onClick={() => { setSelectedAgentId(a.id); setTab('flows'); }}>Flow Builder</button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <Modal title="Create New AI Agent" open={showAddAgentModal} onClose={() => setShowAddAgentModal(false)}>
            <form onSubmit={async (e) => { await createAgent(e); setShowAddAgentModal(false); }} style={{ display: 'grid', gap: 10 }}>
              <input value={newAgentName} onChange={(e) => setNewAgentName(e.target.value)} placeholder="Agent Name (e.g. Lead Qualifier)" required />
              <input value={newAgentSlug} onChange={(e) => setNewAgentSlug(e.target.value)} placeholder="Slug (e.g. lead-qualifier)" required />
              <select value={newAgentIsPublic ? 'public' : 'internal'} onChange={(e) => setNewAgentIsPublic(e.target.value === 'public')}>
                <option value="internal">Internal Admin Task Agent (Separate task, not public)</option>
                <option value="public">Public Customer-Facing Agent (Single public chat bot)</option>
              </select>
              <textarea
                rows={3}
                value={newAgentPrompt}
                onChange={(e) => setNewAgentPrompt(e.target.value)}
                placeholder="Assigned Task / System Prompt (e.g. Qualify today's hot leads and send follow-up emails)"
              />
              <select value={selectedModelId} onChange={(e) => setSelectedModelId(e.target.value)}>
                <option value="">Default Mock / Env Model</option>
                {models.map((m) => (
                  <option key={m.id} value={m.id}>
                    [{m.scope}] {m.display_name} ({m.provider}/{m.model_id})
                  </option>
                ))}
              </select>
              <button type="submit" className="btn-primary">Create Agent</button>
            </form>
          </Modal>
        </div>
      )}

      {tab === 'models' && (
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
                            setNotice(`Activated ${res.model_id} across ${res.updated_agents} agent(s)!`);
                            if (me) await refreshTenantData(token, me);
                          } catch (err) {
                            setNotice(err instanceof Error ? err.message : 'Failed to activate model');
                          }
                        }}
                      >
                        Set Active Default
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <Modal title="Add AI Model (Auto-Config)" open={showAddModelModal} onClose={() => setShowAddModelModal(false)}>
            <form onSubmit={async (e) => { await handleAddModel(e); setShowAddModelModal(false); }} style={{ display: 'grid', gap: 10 }}>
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
                <label style={{ fontSize: 13, display: 'flex', gap: 6, alignItems: 'center' }}>
                  <input type="checkbox" checked={mIsGlobal} onChange={(e) => setMIsGlobal(e.target.checked)} /> Save as Global Platform Model
                </label>
              )}
              <button type="submit" className="btn-primary">Save AI Model</button>
            </form>
          </Modal>
        </div>
      )}

      {tab === 'flows' && <FlowBuilder token={token} agentId={selectedAgentId} />}

      {tab === 'rag' && (
        <div className="card" style={{ display: 'grid', gap: 16 }}>
          <h3 style={{ marginTop: 0 }}>Role-Scoped RAG Knowledge Groups &amp; PDF Ingestion</h3>
          <form onSubmit={createKb} style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
            <input value={newKbName} onChange={(e) => setNewKbName(e.target.value)} placeholder="Knowledge Group Name (e.g. Driver Policies)" required style={{ flex: 1 }} />
            <select value={kbRole} onChange={(e) => setKbRole(e.target.value)}>
              <option value="all">Role: All Users</option>
              <option value="customer">Role: customer</option>
              <option value="driver">Role: driver</option>
              <option value="vendor">Role: vendor</option>
              <option value="corporate">Role: corporate</option>
              {rolesList.filter((r) => !['customer', 'driver', 'vendor', 'corporate'].includes(r.role_key)).map((r) => (
                <option key={r.id} value={r.role_key}>Role: {r.role_key}</option>
              ))}
            </select>
            <button type="submit" className="btn-primary">Create RAG Group</button>
          </form>
          <form onSubmit={handleUploadDoc} style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
            <select value={selectedKbId} onChange={(e) => setSelectedKbId(e.target.value)} style={{ padding: 8 }}>
              {kbs.map((k) => <option key={k.id} value={k.id}>{k.name}</option>)}
            </select>
            <input type="file" onChange={(e) => setUploadFile(e.target.files?.[0] || null)} />
            <button type="submit">Upload &amp; Index</button>
          </form>
          <form onSubmit={handleRagSearch} style={{ display: 'flex', gap: 8 }}>
            <input value={ragQuery} onChange={(e) => setRagQuery(e.target.value)} placeholder="Test RAG query..." style={{ padding: 8, flex: 1 }} />
            <button type="submit">Search KB</button>
          </form>
          {ragHits && <pre style={{ background: '#f8fafc', padding: 12, borderRadius: 8 }}>{ragHits}</pre>}

          <div style={{ marginTop: 4 }}>
            <div style={{ fontWeight: 700, fontSize: 14, marginBottom: 8 }}>
              Role-Scoped Knowledge Groups &amp; Indexed Documents ({kbs.length})
            </div>
            {kbs.length === 0 ? (
              <div style={{ fontSize: 13, color: '#64748b', padding: 12, background: '#f8fafc', borderRadius: 8 }}>
                No RAG groups yet for this tenant. Create a group above and upload a TXT/PDF/MD document.
              </div>
            ) : (
              <div style={{ overflowX: 'auto' }}>
                <table>
                  <thead>
                    <tr>
                      <th>Knowledge Group</th>
                      <th>User Role</th>
                      <th>Indexed Documents &amp; Chunks</th>
                      <th>Quick Test</th>
                    </tr>
                  </thead>
                  <tbody>
                    {kbs.map((k) => (
                      <tr key={k.id}>
                        <td>
                          <div style={{ fontWeight: 600 }}>{k.name}</div>
                          <div style={{ fontSize: 11, color: '#64748b' }}>{k.embedding_model}</div>
                        </td>
                        <td>
                          <span className="badge" style={{ textTransform: 'capitalize' }}>
                            {k.audience_role || 'all'}
                          </span>
                        </td>
                        <td>
                          {k.documents && k.documents.length > 0 ? (
                            <div style={{ display: 'grid', gap: 4 }}>
                              {k.documents.map((d) => (
                                <div key={d.id} style={{ fontSize: 12 }}>
                                  <code>{d.filename}</code>{' '}
                                  <span style={{ color: '#64748b' }}>({d.chunks} chunks • {d.status})</span>
                                </div>
                              ))}
                            </div>
                          ) : (
                            <span style={{ fontSize: 12, color: '#94a3b8' }}>No documents uploaded</span>
                          )}
                        </td>
                        <td>
                          <button
                            type="button"
                            onClick={() => {
                              setSelectedKbId(k.id);
                              setRagQuery(k.name.split(' ')[0] || 'policy');
                            }}
                          >
                            Select &amp; Prefill
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </div>
      )}

      {tab === 'plugins' && (
        <PluginsApisPanel
          tools={tools}
          marketplace={marketplace}
          oaName={oaName}
          setOaName={setOaName}
          oaBaseUrl={oaBaseUrl}
          setOaBaseUrl={setOaBaseUrl}
          oaSpecText={oaSpecText}
          setOaSpecText={setOaSpecText}
          onImportOpenApi={handleImportOpenApi}
          onApproveTool={approveTool}
          onOpenEventsModal={(t) => setEventHookTool(t)}
          onConnectGoogle={connectGoogleWorkspace}
          installPluginId={installPluginId}
          setInstallPluginId={setInstallPluginId}
          pluginCredsJson={pluginCredsJson}
          setPluginCredsJson={setPluginCredsJson}
          onInstallPlugin={handleInstallPlugin}
        />
      )}

      {tab === 'wa' && (
        <WhatsAppPanel
          token={token}
          selectedAgentId={selectedAgentId}
          channels={waChannels}
          onRefresh={() => refreshTenantData(token, me)}
        />
      )}

      {tab === 'templates' && (
        <TemplatesPanel
          token={token}
          channels={waChannels}
          templates={waTemplates}
          onRefresh={() => refreshTenantData(token, me)}
        />
      )}

      {tab === 'voice' && (
        <VoicePanel token={token} selectedAgentId={selectedAgentId} />
      )}

      {tab === 'roles' && (
        <div>
          <div className="page-header">
            <div>
              <h2 style={{ margin: 0, fontSize: 20 }}>Multi-Industry User Roles ({rolesList.length})</h2>
              <div style={{ fontSize: 12, color: '#64748b' }}>Define roles (Customer, Driver, Vendor, Corporate, Student, Patient) to isolate RAG, Flows &amp; API Tools</div>
            </div>
            <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
              {['cab', 'school', 'hospital', 'ecommerce'].map((ind) => (
                <button key={ind} onClick={() => void seedIndustryRoles(ind)}>+ {ind.toUpperCase()} Roles</button>
              ))}
            </div>
          </div>
          <div className="grid-2">
            <div className="card" style={{ padding: 0, overflow: 'hidden' }}>
              <table className="data-table">
                <thead><tr><th>Role Key</th><th>Display Name</th><th>Industry</th><th>Description</th></tr></thead>
                <tbody>
                  {rolesList.map((r) => (
                    <tr key={r.id}>
                      <td><code>{r.role_key}</code></td>
                      <td><strong>{r.display_name}</strong></td>
                      <td><span className="badge">{r.industry}</span></td>
                      <td>{r.description}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <form onSubmit={handleCreateRole} className="card" style={{ display: 'grid', gap: 10, height: 'fit-content' }}>
              <h3 style={{ marginTop: 0 }}>+ Add Custom Role</h3>
              <input value={newRoleKey} onChange={(e) => setNewRoleKey(e.target.value)} placeholder="role_key (e.g. fleet_manager)" required />
              <input value={newRoleName} onChange={(e) => setNewRoleName(e.target.value)} placeholder="Display Name (e.g. Fleet Manager)" required />
              <input value={newRoleDesc} onChange={(e) => setNewRoleDesc(e.target.value)} placeholder="What this role can access" />
              <button type="submit" className="btn-primary">Create Role</button>
            </form>
          </div>
        </div>
      )}

      {tab === 'contacts' && waConnected && (
        <div>
          <h3>WhatsApp &amp; Omnichannel Contacts ({contacts.length})</h3>
          <table style={{ width: '100%', borderCollapse: 'collapse' }}>
            <thead>
              <tr style={{ textAlign: 'left', borderBottom: '1px solid #e5e7eb' }}>
                <th>Channel</th><th>Name</th><th>Phone / ID</th><th>Last Message</th><th>Unread</th>
              </tr>
            </thead>
            <tbody>
              {contacts.map((c) => (
                <tr key={c.id} style={{ borderBottom: '1px solid #f1f5f9' }}>
                  <td style={{ padding: 8 }}><code>{c.channel}</code></td>
                  <td>{c.display_name}</td>
                  <td>{c.phone_e164 || '-'}</td>
                  <td>{c.last_message_preview}</td>
                  <td>{c.unread_count}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {tab === 'customers' && (
        <CustomersPanel
          token={token}
          hasTenantContext={Boolean(me.active_tenant_id)}
          customers={customerProfiles}
          onRefresh={() => refreshTenantData(token, me)}
        />
      )}

      {tab === 'inbox' && <LiveInbox token={token} />}

      {tab === 'payments' && (
        <PaymentsPanel
          token={token}
          isPlatformScope={Boolean(me.is_superadmin && !me.active_tenant_id)}
        />
      )}

      {tab === 'dashboard' && (
        <DashboardPanel
          token={token}
          hasTenantContext={Boolean(me.active_tenant_id)}
          onNavigate={(nextTab) => setTab(nextTab === 'audit' ? 'reports' : nextTab)}
        />
      )}

      {tab === 'team' && (
        <TeamPanel
          token={token}
          hasTenantContext={Boolean(me.active_tenant_id)}
          canAdd={canDo('team', 'add')}
          canEdit={canDo('team', 'edit')}
        />
      )}

      {tab === 'reports' && (
        <ReportsPanel
          token={token}
          isSuperadmin={me.is_superadmin}
          hasTenantContext={Boolean(me.active_tenant_id)}
          tenants={tenants}
        />
      )}

      {tab === 'approvals' && (
        <div className="card">
          <h3 style={{ marginTop: 0 }}>Human-in-the-Loop Tool Approvals ({approvals.length})</h3>
          <table className="data-table">
            <thead>
              <tr><th>Tool</th><th>Status</th><th>Arguments</th><th>Action</th></tr>
            </thead>
            <tbody>
              {approvals.map((a) => (
                <tr key={a.id}>
                  <td><code>{a.tool_name}</code></td>
                  <td><span className={`badge ${a.status === 'pending' ? 'badge-warn' : 'badge-ok'}`}>{a.status}</span></td>
                  <td><code>{JSON.stringify(a.arguments_json || {})}</code></td>
                  <td style={{ display: 'flex', gap: 6 }}>
                    {a.status === 'pending' && (
                      <>
                        <button className="btn btn-success" onClick={() => decideApproval(a.id, 'approve')}>Approve</button>
                        <button className="btn btn-danger" onClick={() => decideApproval(a.id, 'reject')}>Reject</button>
                      </>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {tab === 'evals' && (
        <EvalsPanel
          token={token}
          agents={agents}
          selectedAgentId={selectedAgentId}
          setSelectedAgentId={setSelectedAgentId}
          evalPrompt={evalPrompt}
          setEvalPrompt={setEvalPrompt}
          shadowResults={shadowResults}
          onRunReplay={runShadowReplay}
          onNotice={setNotice}
        />
      )}

      {tab === 'campaigns' && (
        <SettingsPanel
          tenantSlug={me.active_tenant_slug}
          defaultPublicSlug={agents[0]?.public_slug || 'demo-agent'}
          brandColor={brandColor}
          setBrandColor={setBrandColor}
          brandLogoUrl={brandLogoUrl}
          setBrandLogoUrl={setBrandLogoUrl}
          customDomain={customDomain}
          setCustomDomain={setCustomDomain}
          onSaveBranding={saveBranding}
          campName={campName}
          setCampName={setCampName}
          campTplId={campTplId}
          setCampTplId={setCampTplId}
          campPhones={campPhones}
          setCampPhones={setCampPhones}
          waTemplates={waTemplates}
          campaigns={campaigns}
          onSendCampaign={sendCampaign}
          csvFilename={csvFilename}
          setCsvFilename={setCsvFilename}
          csvHeaders={csvHeaders}
          setCsvHeaders={setCsvHeaders}
          csvRows={csvRows}
          setCsvRows={setCsvRows}
          filesList={filesList}
          onGenerateCsv={generateCsvReport}
          onGeneratePdf={generatePdfReport}
          onOpenProfile={() => { setEditFullName(me.full_name); setShowProfileModal(true); }}
          onOpenPassword={() => setShowPasswordModal(true)}
          onNavigate={(nextTab) => setTab(nextTab)}
        />
      )}
      </main>

      <Modal
        title={govTenant ? `Tenant Governance & IP — ${govTenant.name}` : 'Tenant Governance'}
        open={Boolean(govTenant)}
        onClose={() => setGovTenant(null)}
      >
        <form
          onSubmit={async (e) => {
            e.preventDefault();
            if (!govTenant) return;
            try {
              await apiRequest(
                `/api/v1/admin/tenants/${govTenant.id}/governance`,
                {
                  method: 'PATCH',
                  body: JSON.stringify({
                    status: govStatus,
                    blocked_until: govBlockedUntil ? new Date(govBlockedUntil).toISOString() : null,
                    superadmin_allowed_ips: govAllowIps.split(/[\n,]+/).map((s) => s.trim()).filter(Boolean),
                    superadmin_blocked_ips: govBlockIps.split(/[\n,]+/).map((s) => s.trim()).filter(Boolean),
                  }),
                },
                token,
              );
              setGovTenant(null);
              setNotice(`Updated governance & IP rules for ${govTenant.name}`);
              if (me) await refreshTenantData(token, me);
            } catch (err) {
              setNotice(err instanceof Error ? err.message : 'Failed to update governance');
            }
          }}
          style={{ display: 'grid', gap: 10 }}
        >
          <label style={{ fontSize: 12, fontWeight: 600 }}>Tenant Access Mode</label>
          <select value={govStatus} onChange={(e) => setGovStatus(e.target.value)}>
            <option value="active">Active (Full Access)</option>
            <option value="read_only">Read-Only (View Only, No Edits)</option>
            <option value="blocked">Blocked (Login &amp; API Disabled)</option>
            <option value="suspended">Suspended</option>
          </select>

          <label style={{ fontSize: 12, fontWeight: 600 }}>Timed Block Until (optional)</label>
          <div style={{ display: 'flex', gap: 8 }}>
            <input
              type="datetime-local"
              value={govBlockedUntil}
              onChange={(e) => setGovBlockedUntil(e.target.value)}
              style={{ flex: 1 }}
            />
            <button type="button" className="btn" onClick={() => setGovBlockedUntil('')}>Clear</button>
          </div>

          <label style={{ fontSize: 12, fontWeight: 600 }}>Superadmin IP Allowlist (empty = allow all)</label>
          <textarea rows={2} value={govAllowIps} onChange={(e) => setGovAllowIps(e.target.value)} placeholder="One IP/CIDR per line" />

          <label style={{ fontSize: 12, fontWeight: 600 }}>Superadmin IP Blocklist</label>
          <textarea rows={2} value={govBlockIps} onChange={(e) => setGovBlockIps(e.target.value)} placeholder="One IP/CIDR per line" />

          <button type="submit" className="btn btn-primary">Save Governance &amp; IP Rules</button>
        </form>
      </Modal>

      <AdminCopilotDrawer
        token={token}
        open={showCopilot}
        onClose={() => setShowCopilot(false)}
      />

      <ApiEventsModal
        token={token}
        tool={eventHookTool}
        onClose={() => setEventHookTool(null)}
        onSaved={(msg) => setNotice(msg)}
      />

      <Modal title="Update My Profile" open={showProfileModal} onClose={() => setShowProfileModal(false)}>
        <form onSubmit={handleUpdateProfile} style={{ display: 'grid', gap: 10 }}>
          <input value={editFullName} onChange={(e) => setEditFullName(e.target.value)} placeholder="Full Name" required />
          <button type="submit" className="btn-primary">Save Profile</button>
        </form>
      </Modal>

      <Modal title="Change Password" open={showPasswordModal} onClose={() => setShowPasswordModal(false)}>
        <form onSubmit={handleChangePassword} style={{ display: 'grid', gap: 10 }}>
          <input type="password" value={curPwd} onChange={(e) => setCurPwd(e.target.value)} placeholder="Current Password" required />
          <input type="password" value={newPwd} onChange={(e) => setNewPwd(e.target.value)} placeholder="New Password (min 8 chars)" minLength={8} required />
          <button type="submit" className="btn-primary">Update Password</button>
        </form>
      </Modal>
    </div>
  );
}
