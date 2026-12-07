import { useState } from 'react';
import { MeInfo, NavGroup, TabKey, TenantItem } from '../types/admin';
import { canSeeTab } from '../utils/navigation';

interface TopNavShellProps {
  me: MeInfo;
  tab: TabKey;
  setTab: (next: TabKey) => void;
  uiMode: 'simple' | 'advanced';
  tenants: TenantItem[];
  conversationsCount: number;
  pendingApprovalsCount: number;
  brandLogoUrl: string;
  navGroups: NavGroup[];
  onImpersonate: (tenantId: string) => void;
  onExitImpersonation: () => void;
  onToggleCopilot: () => void;
  onOpenProfileModal: () => void;
  onOpenPasswordModal: () => void;
  onLogout: () => void;
}

export default function TopNavShell({
  me,
  tab,
  setTab,
  uiMode,
  tenants,
  conversationsCount,
  pendingApprovalsCount,
  brandLogoUrl,
  navGroups,
  onImpersonate,
  onExitImpersonation,
  onToggleCopilot,
  onOpenProfileModal,
  onOpenPasswordModal,
  onLogout,
}: TopNavShellProps) {
  const [showProfileMenu, setShowProfileMenu] = useState(false);
  const [showNotifMenu, setShowNotifMenu] = useState(false);
  const [openNavGroup, setOpenNavGroup] = useState<string | null>(null);

  return (
    <>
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
              {me.is_superadmin ? 'Platform Superadmin' : 'Workspace Admin'} • {conversationsCount} chats
            </div>
          </div>
          {me.is_superadmin && tenants.length > 0 && (
            <select
              value={me.active_tenant_id || ''}
              onChange={(e) => {
                if (!e.target.value && me.impersonated_by) onExitImpersonation();
                else if (e.target.value) onImpersonate(e.target.value);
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
              onClick={onToggleCopilot}
            >
              Ask Puruva AI
            </button>
          )}
          {me.impersonated_by && (
            <button className="btn" style={{ background: '#fef3c7', borderColor: '#f59e0b', color: '#92400e' }} onClick={onExitImpersonation}>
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
              <button onClick={() => { onOpenProfileModal(); setShowProfileMenu(false); }}>
                Update Profile
              </button>
              <button onClick={() => { onOpenPasswordModal(); setShowProfileMenu(false); }}>
                Change Password
              </button>
              <button className="btn-danger" onClick={onLogout}>
                Logout
              </button>
            </div>
          )}
        </div>
      </header>

      <nav className="top-nav" onMouseLeave={() => setOpenNavGroup(null)}>
        {me.is_superadmin && (
          <button
            className={`top-nav-btn ${tab === 'superadmin' ? 'active' : ''}`}
            onClick={() => { setTab('superadmin'); setOpenNavGroup(null); }}
          >
            Superuser Console
          </button>
        )}
        <button
          className={`top-nav-btn ${tab === 'autopilot' ? 'active' : ''}`}
          onClick={() => { setTab('autopilot'); setOpenNavGroup(null); }}
        >
          AI Autopilot
        </button>
        {canSeeTab(me, 'dashboard') && (
          <button
            className={`top-nav-btn ${tab === 'dashboard' ? 'active' : ''}`}
            onClick={() => { setTab('dashboard'); setOpenNavGroup(null); }}
          >
            Dashboard
          </button>
        )}
        {canSeeTab(me, 'reports') && (
          <button
            className={`top-nav-btn ${tab === 'reports' ? 'active' : ''}`}
            onClick={() => { setTab('reports'); setOpenNavGroup(null); }}
          >
            Reports
          </button>
        )}
        {uiMode === 'simple' ? (
          <>
            <button
              className={`top-nav-btn ${tab === 'agents' ? 'active' : ''}`}
              onClick={() => { setTab('agents'); setOpenNavGroup(null); }}
            >
              Agents
            </button>
            <button
              className={`top-nav-btn ${tab === 'inbox' ? 'active' : ''}`}
              onClick={() => { setTab('inbox'); setOpenNavGroup(null); }}
            >
              Live Inbox
            </button>
          </>
        ) : (
          navGroups.map((group) => {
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
          })
        )}
        <button
          className={`top-nav-btn ${tab === 'help' ? 'active' : ''}`}
          style={{ marginLeft: 'auto' }}
          onClick={() => { setTab('help'); setOpenNavGroup(null); }}
        >
          ? Help
        </button>
      </nav>
    </>
  );
}

