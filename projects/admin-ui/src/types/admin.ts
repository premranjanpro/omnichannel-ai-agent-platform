export interface MeInfo {
  user_id: string;
  email: string;
  full_name: string;
  is_superadmin: boolean;
  email_verified?: boolean;
  active_tenant_id: string | null;
  active_tenant_slug: string | null;
  role?: string | null;
  role_display_name?: string;
  allowed_menus?: string[];
  menu_permissions?: Record<string, string[]>;
  role_limits?: Record<string, unknown>;
  impersonated_by?: string | null;
}

export interface AgentItem {
  id: string;
  name: string;
  slug: string;
  public_slug: string;
  industry: string;
  is_public?: boolean;
  system_prompt?: string;
}

export interface TenantItem {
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

export interface ConvItem {
  id: string;
  channel: string;
  title: string | null;
  status: string;
}

export interface KBItem {
  id: string;
  name: string;
  embedding_model: string;
  audience_role?: string;
  document_count?: number;
  chunk_count?: number;
  documents?: { id: string; filename: string; status: string; chunks: number }[];
}

export interface PluginItem {
  plugin_id: string;
  name: string;
  category: string;
  description: string;
  credential_fields: string[];
}

export interface ToolItem {
  id: string;
  name: string;
  http_method: string;
  path: string;
  status: string;
}

export interface ApprovalItem {
  id: string;
  tool_name: string;
  status: string;
  arguments_json?: Record<string, unknown>;
  created_at: string;
}

export interface AdminLogItem {
  id: string;
  tenant_id: string;
  channel: string;
  role: string;
  content: string;
  model_used?: string | null;
  created_at: string;
}

export interface CampaignItem {
  id: string;
  name: string;
  status: string;
  total_recipients: number;
  sent_count: number;
  failed_count: number;
}

export interface FileItem {
  id: string;
  filename: string;
  content_type: string;
  download_url: string;
  created_at: string;
}

export interface SystemHealthInfo {
  status: string;
  database: { ok: boolean; dialect: string; latency_ms: number };
  redis: { status: string };
  storage: { backend: string };
  mailer: { mode: string };
  totals: { tenants: number; agents: number; conversations: number; customer_profiles: number };
}

export interface ModelItem {
  id: string;
  scope: string;
  display_name: string;
  provider: string;
  model_id: string;
  base_url: string;
  is_active?: boolean;
  is_public?: boolean;
}

export interface RoleItem {
  id: string;
  tenant_id?: string | null;
  role_key: string;
  display_name: string;
  role_scope?: 'audience' | 'staff' | 'both';
  industry: string;
  description: string;
  is_default?: boolean;
  is_default_public?: boolean;
  is_system?: boolean;
  is_active?: boolean;
  template_public?: boolean;
  menu_permissions?: Record<string, string[]>;
  limits?: {
    can_modify_rag?: boolean;
    can_delete_records?: boolean;
    can_export_data?: boolean;
    can_manage_roles?: boolean;
    allowed_kb_roles?: string[];
    allowed_tool_risk_levels?: string[];
    max_daily_messages?: number;
    max_payment_inr?: number;
  };
}

export interface ContactItem {
  id: string;
  channel: string;
  display_name: string;
  phone_e164?: string;
  last_message_preview: string;
  unread_count: number;
}

export type TabKey =
  | 'autopilot'
  | 'dashboard'
  | 'agents'
  | 'models'
  | 'flows'
  | 'rag'
  | 'catalog'
  | 'plugins'
  | 'apis'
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
  | 'superadmin'
  | 'help';

export interface NavGroup {
  id: string;
  label: string;
  items: { key: TabKey; label: string; badge?: number }[];
}

