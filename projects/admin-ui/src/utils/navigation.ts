import { MeInfo, NavGroup, TabKey } from '../types/admin';

export type AuthMode = 'login' | 'signup' | 'forgot' | 'reset';

export const VALID_TABS: TabKey[] = [
  'autopilot', 'dashboard', 'agents', 'models', 'flows', 'rag', 'catalog', 'plugins', 'apis', 'wa', 'templates',
  'voice', 'roles', 'contacts', 'customers', 'inbox', 'approvals', 'evals',
  'campaigns', 'payments', 'team', 'reports', 'superadmin', 'help',
];

export function getInitialTabFromUrl(): TabKey {
  const parts = window.location.pathname.replace(/^\/+|\/+$/g, '').split('/').filter(Boolean);
  const seg = (parts[0] === 'account' ? parts[1] : parts[0]) as TabKey | undefined;
  if (seg && VALID_TABS.includes(seg)) return seg;
  const qp = new URLSearchParams(window.location.search).get('page') as TabKey | null;
  return qp && VALID_TABS.includes(qp) ? qp : 'dashboard';
}

export function getInitialAuthModeFromUrl(): AuthMode {
  const seg = window.location.pathname.replace(/^\/+|\/+$/g, '').split('/')[0];
  if (seg === 'signup') return 'signup';
  if (seg === 'forgot-password') return 'forgot';
  if (seg === 'reset-password') return 'reset';
  return 'login';
}

export function canSeeTab(me: MeInfo, key: TabKey): boolean {
  if (me.is_superadmin || me.role === 'owner') return true;
  const perms = me.menu_permissions;
  if (perms && Object.keys(perms).length > 0) {
    return Boolean(perms['*'] || (perms[key] && perms[key].length > 0));
  }
  return (me.allowed_menus || ['*']).includes('*') || (me.allowed_menus || []).includes(key);
}

export function canDo(me: MeInfo, key: TabKey, action: 'read' | 'add' | 'edit' | 'delete'): boolean {
  if (me.is_superadmin || me.role === 'owner') return true;
  const limits = (me.role_limits || {}) as Record<string, unknown>;
  if (action === 'delete' && limits.can_delete_records === false) return false;
  if (key === 'rag' && action !== 'read' && limits.can_modify_rag === false) return false;
  if (key === 'roles' && action !== 'read' && limits.can_manage_roles === false) return false;

  const perms = me.menu_permissions;
  if (perms && Object.keys(perms).length > 0) {
    if (perms['*'] && (perms['*'].includes(action) || perms['*'].includes('*'))) return true;
    if (perms[key] && (perms[key].includes(action) || perms[key].includes('*'))) return true;
    return false;
  }
  if (!canSeeTab(me, key)) return false;
  if (action === 'delete') return me.role === 'admin';
  return me.role !== 'viewer' || action === 'read';
}

export function buildNavGroups(me: MeInfo, waConnected: boolean, pendingApprovalsCount: number): NavGroup[] {
  return [
    {
      id: 'integrations-data',
      label: '1. Integrations & Data',
      items: ([
        { key: 'apis' as TabKey, label: 'Business APIs' },
        { key: 'plugins' as TabKey, label: 'Plugins & MCP' },
        { key: 'rag' as TabKey, label: 'RAG Knowledge' },
        { key: 'catalog' as TabKey, label: 'Catalog & Rules' },
        { key: 'roles' as TabKey, label: 'User Roles' },
      ]).filter((item) => canSeeTab(me, item.key)),
    },
    {
      id: 'agents-flows',
      label: '2. Agents & Flows',
      items: ([
        { key: 'agents' as TabKey, label: 'Agents & Playground' },
        { key: 'models' as TabKey, label: 'AI Models' },
        { key: 'flows' as TabKey, label: 'Flow Builder' },
        { key: 'evals' as TabKey, label: 'Evals & Replay' },
      ]).filter((item) => canSeeTab(me, item.key)),
    },
    {
      id: 'channels-inbox',
      label: '3. Channels & Inbox',
      items: ([
        { key: 'inbox' as TabKey, label: 'Live Inbox' },
        { key: 'approvals' as TabKey, label: 'Approvals', badge: pendingApprovalsCount },
        { key: 'wa' as TabKey, label: 'WhatsApp' },
        { key: 'templates' as TabKey, label: 'WA Templates' },
        ...(waConnected ? [{ key: 'contacts' as TabKey, label: 'WA Contacts' }] : []),
        { key: 'voice' as TabKey, label: 'Voice & LiveKit' },
      ]).filter((item) => canSeeTab(me, item.key)),
    },
    {
      id: 'business-team',
      label: '4. Business & Team',
      items: ([
        { key: 'team' as TabKey, label: 'Team & Permissions' },
        { key: 'customers' as TabKey, label: 'Customers & Wallets' },
        { key: 'payments' as TabKey, label: 'Payments & Gateways' },
        { key: 'campaigns' as TabKey, label: 'Campaigns & Brand' },
      ]).filter((item) => canSeeTab(me, item.key)),
    },
  ].filter((g) => g.items.length > 0);
}

