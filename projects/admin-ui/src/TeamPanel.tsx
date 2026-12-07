import { FormEvent, useCallback, useEffect, useState } from 'react';
import { apiRequest } from './api';
import Modal from './Modal';
import { RoleItem } from './types/admin';

export interface StaffMemberItem {
  user_id: string;
  email: string;
  full_name: string;
  role: string;
  allowed_menus: string[];
  menu_permissions?: Record<string, string[]>;
}

export const ALL_MENU_OPTIONS: { key: string; label: string }[] = [
  { key: 'dashboard', label: 'Dashboard' },
  { key: 'agents', label: 'Agents' },
  { key: 'models', label: 'AI Models' },
  { key: 'flows', label: 'Flow Builder' },
  { key: 'rag', label: 'RAG' },
  { key: 'catalog', label: 'Catalog & Rules' },
  { key: 'plugins', label: 'Plugins & APIs' },
  { key: 'wa', label: 'WhatsApp' },
  { key: 'templates', label: 'WA Templates' },
  { key: 'voice', label: 'Voice & LiveKit' },
  { key: 'roles', label: 'User Roles' },
  { key: 'contacts', label: 'WA Contacts' },
  { key: 'customers', label: 'Customers & Wallets' },
  { key: 'inbox', label: 'Live Inbox' },
  { key: 'approvals', label: 'Approvals' },
  { key: 'evals', label: 'Evals' },
  { key: 'campaigns', label: 'Campaigns & Brand' },
  { key: 'payments', label: 'Payments & Gateways' },
  { key: 'team', label: 'Team & Permissions' },
  { key: 'reports', label: 'Reports & Logs' },
];

const ROLE_PRESETS: Record<string, string[]> = {
  owner: ['*'],
  admin: ALL_MENU_OPTIONS.map((m) => m.key).filter((k) => k !== 'payments'),
  manager: ['dashboard', 'agents', 'flows', 'rag', 'roles', 'customers', 'inbox', 'approvals', 'campaigns', 'wa', 'templates', 'contacts', 'reports'],
  operator: ['inbox', 'customers', 'approvals', 'contacts', 'wa'],
  viewer: ['dashboard', 'inbox', 'customers', 'evals', 'reports'],
};

function buildDefaultPerms(role: string, menus: string[]): Record<string, string[]> {
  if (role === 'owner' || menus.includes('*')) return { '*': ['read', 'add', 'edit', 'delete'] };
  const actions = role === 'viewer' ? ['read'] : role === 'admin' ? ['read', 'add', 'edit', 'delete'] : ['read', 'add', 'edit'];
  const map: Record<string, string[]> = {};
  for (const m of menus) map[m] = [...actions];
  return map;
}

const FALLBACK_STAFF_ROLES: RoleItem[] = [
  { id: 'owner', role_key: 'owner', display_name: 'Owner (Full Access)', industry: 'general', description: '', role_scope: 'staff', menu_permissions: { '*': ['read', 'add', 'edit', 'delete'] } },
  { id: 'admin', role_key: 'admin', display_name: 'Operations Admin', industry: 'general', description: '', role_scope: 'staff' },
  { id: 'manager', role_key: 'manager', display_name: 'Manager', industry: 'general', description: '', role_scope: 'staff' },
  { id: 'operator', role_key: 'operator', display_name: 'Operator', industry: 'general', description: '', role_scope: 'staff' },
  { id: 'viewer', role_key: 'viewer', display_name: 'Viewer (Read-Only)', industry: 'general', description: '', role_scope: 'staff' },
];

export default function TeamPanel({
  token,
  hasTenantContext,
  canAdd = true,
  canEdit = true,
}: {
  token: string;
  hasTenantContext: boolean;
  canAdd?: boolean;
  canEdit?: boolean;
}) {
  const [members, setMembers] = useState<StaffMemberItem[]>([]);
  const [staffRoles, setStaffRoles] = useState<RoleItem[]>(FALLBACK_STAFF_ROLES);
  const [notice, setNotice] = useState('');
  const [loading, setLoading] = useState(false);

  // Add Staff Modal
  const [showAddModal, setShowAddModal] = useState(false);
  const [newEmail, setNewEmail] = useState('');
  const [newFullName, setNewFullName] = useState('');
  const [newPassword, setNewPassword] = useState('12345678');
  const [newRole, setNewRole] = useState('manager');
  const [newPerms, setNewPerms] = useState<Record<string, string[]>>(() =>
    buildDefaultPerms('manager', ROLE_PRESETS.manager),
  );

  // Edit Permissions Modal
  const [editingMember, setEditingMember] = useState<StaffMemberItem | null>(null);
  const [editRole, setEditRole] = useState('manager');
  const [editPerms, setEditPerms] = useState<Record<string, string[]>>({});

  // IP Policy Modal
  const [showIpModal, setShowIpModal] = useState(false);
  const [allowedIpsText, setAllowedIpsText] = useState('');
  const [blockedIpsText, setBlockedIpsText] = useState('');
  const [saAllowedIps, setSaAllowedIps] = useState<string[]>([]);
  const [saBlockedIps, setSaBlockedIps] = useState<string[]>([]);

  const loadMembers = useCallback(async () => {
    if (!hasTenantContext) return;
    setLoading(true);
    try {
      const [list, dynamicStaffRoles] = await Promise.all([
        apiRequest<StaffMemberItem[]>('/api/v1/tenants/me/members', {}, token),
        apiRequest<RoleItem[]>('/api/v1/roles?scope=staff&include_inactive=false', {}, token).catch(() => []),
      ]);
      setMembers(list);
      if (dynamicStaffRoles.length > 0) setStaffRoles(dynamicStaffRoles);
    } catch (err) {
      setNotice(err instanceof Error ? err.message : 'Failed to load staff members');
    } finally {
      setLoading(false);
    }
  }, [hasTenantContext, token]);

  useEffect(() => {
    void loadMembers();
  }, [loadMembers]);

  async function openIpPolicyModal() {
    setShowIpModal(true);
    try {
      const pol = await apiRequest<{
        allowed_ips: string[];
        blocked_ips: string[];
        superadmin_allowed_ips: string[];
        superadmin_blocked_ips: string[];
      }>('/api/v1/tenants/me/ip-policy', {}, token);
      setAllowedIpsText((pol.allowed_ips || []).join('\n'));
      setBlockedIpsText((pol.blocked_ips || []).join('\n'));
      setSaAllowedIps(pol.superadmin_allowed_ips || []);
      setSaBlockedIps(pol.superadmin_blocked_ips || []);
    } catch (err) {
      setNotice(err instanceof Error ? err.message : 'Failed to load IP policy');
    }
  }

  async function handleSaveIpPolicy(e: FormEvent) {
    e.preventDefault();
    try {
      await apiRequest(
        '/api/v1/tenants/me/ip-policy',
        {
          method: 'PATCH',
          body: JSON.stringify({
            allowed_ips: allowedIpsText.split(/[\n,]+/).map((s) => s.trim()).filter(Boolean),
            blocked_ips: blockedIpsText.split(/[\n,]+/).map((s) => s.trim()).filter(Boolean),
          }),
        },
        token,
      );
      setShowIpModal(false);
      setNotice('Tenant IP Allowlist / Blocklist updated.');
    } catch (err) {
      setNotice(err instanceof Error ? err.message : 'Failed to save IP policy');
    }
  }

  function permsForRoleKey(roleKey: string): Record<string, string[]> {
    const matched = staffRoles.find((r) => r.role_key === roleKey);
    if (matched?.menu_permissions && Object.keys(matched.menu_permissions).length > 0) {
      return { ...matched.menu_permissions };
    }
    return buildDefaultPerms(roleKey, ROLE_PRESETS[roleKey] || ['inbox', 'customers']);
  }

  function toggleAction(
    perms: Record<string, string[]>,
    setPerms: (v: Record<string, string[]>) => void,
    menuKey: string,
    action: 'read' | 'add' | 'edit' | 'delete',
  ) {
    const next = { ...perms };
    delete next['*'];
    const cur = new Set(next[menuKey] || []);
    if (cur.has(action)) {
      cur.delete(action);
      if (action === 'read') {
        cur.clear();
      }
    } else {
      cur.add(action);
      cur.add('read'); // add/edit/delete implies read
    }
    if (cur.size === 0) {
      delete next[menuKey];
    } else {
      next[menuKey] = Array.from(cur);
    }
    setPerms(next);
  }

  async function handleAddStaff(e: FormEvent) {
    e.preventDefault();
    setNotice('');
    const allowedMenus = newPerms['*'] ? ['*'] : Object.keys(newPerms);
    if (allowedMenus.length === 0) {
      setNotice('Select at least one menu permission.');
      return;
    }
    try {
      await apiRequest<StaffMemberItem>(
        '/api/v1/tenants/me/members',
        {
          method: 'POST',
          body: JSON.stringify({
            email: newEmail,
            full_name: newFullName,
            password: newPassword,
            role: newRole,
            allowed_menus: allowedMenus,
            menu_permissions: newPerms,
          }),
        },
        token,
      );
      setShowAddModal(false);
      setNewEmail('');
      setNewFullName('');
      setNewPassword('12345678');
      setNewRole('manager');
      setNewPerms(buildDefaultPerms('manager', ROLE_PRESETS.manager));
      setNotice('Staff user added with read/add/edit permissions.');
      await loadMembers();
    } catch (err) {
      setNotice(err instanceof Error ? err.message : 'Failed to add staff user');
    }
  }

  function openEditModal(m: StaffMemberItem) {
    setEditingMember(m);
    setEditRole(m.role);
    setEditPerms(
      m.menu_permissions && Object.keys(m.menu_permissions).length > 0
        ? m.menu_permissions
        : buildDefaultPerms(m.role, m.allowed_menus || ['*']),
    );
  }

  async function handleSavePermissions(e: FormEvent) {
    e.preventDefault();
    if (!editingMember) return;
    setNotice('');
    const allowedMenus = editPerms['*'] ? ['*'] : Object.keys(editPerms);
    if (allowedMenus.length === 0) {
      setNotice('Select at least one menu permission.');
      return;
    }
    try {
      await apiRequest<StaffMemberItem>(
        `/api/v1/tenants/me/members/${editingMember.user_id}/permissions`,
        {
          method: 'PATCH',
          body: JSON.stringify({
            role: editRole,
            allowed_menus: allowedMenus,
            menu_permissions: editPerms,
          }),
        },
        token,
      );
      setEditingMember(null);
      setNotice(`Updated permissions for ${editingMember.full_name}.`);
      await loadMembers();
    } catch (err) {
      setNotice(err instanceof Error ? err.message : 'Failed to update permissions');
    }
  }

  function renderPermissionMatrix(
    perms: Record<string, string[]>,
    setPerms: (v: Record<string, string[]>) => void,
    roleKey: string,
  ) {
    const activeRole = staffRoles.find((r) => r.role_key === roleKey);
    const canDeleteByRole = activeRole?.limits?.can_delete_records !== false;
    const canRagByRole = activeRole?.limits?.can_modify_rag !== false;
    const isFull = Boolean(perms['*']);
    return (
      <div>
        <label style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 13, fontWeight: 600, marginBottom: 8 }}>
          <input
            type="checkbox"
            checked={isFull}
            onChange={() =>
              setPerms(
                isFull
                  ? buildDefaultPerms('viewer', ['dashboard', 'inbox'])
                  : { '*': ['read', 'add', 'edit', ...(canDeleteByRole ? ['delete'] : [])] },
              )
            }
          />
          Full Access (All Menus)
        </label>
        {!isFull && (
          <div style={{ maxHeight: 250, overflowY: 'auto', border: '1px solid #e2e8f0', borderRadius: 8, padding: 8 }}>
            <table style={{ width: '100%', fontSize: 12, borderCollapse: 'collapse' }}>
              <thead>
                <tr style={{ textAlign: 'left', borderBottom: '1px solid #e2e8f0' }}>
                  <th style={{ padding: '4px 6px' }}>Menu</th>
                  <th style={{ textAlign: 'center' }}>Read</th>
                  <th style={{ textAlign: 'center' }}>Add</th>
                  <th style={{ textAlign: 'center' }}>Edit</th>
                  <th style={{ textAlign: 'center' }}>Delete</th>
                </tr>
              </thead>
              <tbody>
                {ALL_MENU_OPTIONS.map((opt) => {
                  const acts = perms[opt.key] || [];
                  return (
                    <tr key={opt.key} style={{ borderBottom: '1px solid #f1f5f9' }}>
                      <td style={{ padding: '4px 6px', fontWeight: 500 }}>{opt.label}</td>
                      {(['read', 'add', 'edit', 'delete'] as const).map((act) => (
                        <td key={act} style={{ textAlign: 'center' }}>
                          <input
                            type="checkbox"
                            checked={acts.includes(act)}
                            disabled={(act === 'delete' && !canDeleteByRole) || (opt.key === 'rag' && act !== 'read' && !canRagByRole)}
                            onChange={() => toggleAction(perms, setPerms, opt.key, act)}
                          />
                        </td>
                      ))}
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>
    );
  }

  if (!hasTenantContext) {
    return (
      <div className="card">
        <p style={{ margin: 0, color: '#64748b' }}>
          Select or switch to a tenant first to manage staff users, permissions, and IP policies.
        </p>
      </div>
    );
  }

  return (
    <div>
      <div className="page-header">
        <div>
          <h2 className="page-title">Team &amp; Granular Permissions ({members.length})</h2>
          <p className="page-subtitle">
            Assign per-menu Read / Add / Edit permissions to staff and manage tenant IP Allowlist / Blocklist.
          </p>
        </div>
        <div style={{ display: 'flex', gap: 8 }}>
          {canEdit && (
            <button className="btn" onClick={() => void openIpPolicyModal()}>
              IP Allow / Block Policy
            </button>
          )}
          {canAdd && (
            <button className="btn btn-primary" onClick={() => setShowAddModal(true)}>
              + Add Staff User
            </button>
          )}
        </div>
      </div>

      {notice && (
        <div style={{ padding: 10, marginBottom: 14, borderRadius: 8, background: '#eef2ff', color: '#3730a3', fontSize: 13 }}>
          {notice}
        </div>
      )}

      <div className="card" style={{ padding: 0, overflow: 'hidden' }}>
        <table className="data-table" style={{ width: '100%', borderCollapse: 'collapse' }}>
          <thead>
            <tr>
              <th>Full Name</th>
              <th>Email</th>
              <th>Role</th>
              <th>Permissions (Read / Add / Edit)</th>
              <th style={{ textAlign: 'right' }}>Actions</th>
            </tr>
          </thead>
          <tbody>
            {members.map((m) => {
              const perms = m.menu_permissions || {};
              return (
                <tr key={m.user_id}>
                  <td><strong>{m.full_name}</strong></td>
                  <td>{m.email}</td>
                  <td>
                    <span className="badge" style={{ textTransform: 'capitalize' }}>
                      {m.role}
                    </span>
                  </td>
                  <td>
                    {perms['*'] || m.allowed_menus?.includes('*') ? (
                      <span className="badge badge-success">Full Access (*: R/A/E)</span>
                    ) : (
                      <div style={{ display: 'flex', flexWrap: 'wrap', gap: 4 }}>
                        {Object.entries(perms).map(([menuKey, acts]) => {
                          const label = ALL_MENU_OPTIONS.find((o) => o.key === menuKey)?.label || menuKey;
                          const short = acts.map((a) => a[0].toUpperCase()).join('/');
                          return (
                            <span key={menuKey} className="badge" style={{ fontSize: 11 }}>
                              {label} ({short})
                            </span>
                          );
                        })}
                      </div>
                    )}
                  </td>
                  <td style={{ textAlign: 'right' }}>
                    {canEdit && (
                      <button className="btn" onClick={() => openEditModal(m)}>
                        Edit Permissions
                      </button>
                    )}
                  </td>
                </tr>
              );
            })}
            {members.length === 0 && !loading && (
              <tr>
                <td colSpan={5} style={{ textAlign: 'center', color: '#64748b', padding: 24 }}>
                  No staff members found.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>

      <Modal title="Add Staff User" open={showAddModal} onClose={() => setShowAddModal(false)}>
        <form onSubmit={handleAddStaff} style={{ display: 'grid', gap: 10 }}>
          <input value={newFullName} onChange={(e) => setNewFullName(e.target.value)} placeholder="Full Name" required />
          <input type="email" value={newEmail} onChange={(e) => setNewEmail(e.target.value)} placeholder="Staff Email" required />
          <input type="password" value={newPassword} onChange={(e) => setNewPassword(e.target.value)} placeholder="Initial Password (min 8 chars)" minLength={8} required />
          <label style={{ fontSize: 12, fontWeight: 600 }}>Staff Role (Dynamic from User Roles)</label>
          <select
            value={newRole}
            onChange={(e) => {
              const r = e.target.value;
              setNewRole(r);
              setNewPerms(permsForRoleKey(r));
            }}
          >
            {staffRoles.map((sr) => (
              <option key={sr.role_key} value={sr.role_key}>
                {sr.display_name} ({sr.role_key})
              </option>
            ))}
          </select>
          <label style={{ fontSize: 12, fontWeight: 600, marginTop: 4 }}>Menu Action Permissions</label>
          {renderPermissionMatrix(newPerms, setNewPerms, newRole)}
          <button type="submit" className="btn btn-primary">Create Staff User</button>
        </form>
      </Modal>

      <Modal
        title={editingMember ? `Edit Permissions — ${editingMember.full_name}` : 'Edit Permissions'}
        open={Boolean(editingMember)}
        onClose={() => setEditingMember(null)}
      >
        <form onSubmit={handleSavePermissions} style={{ display: 'grid', gap: 10 }}>
          <label style={{ fontSize: 12, fontWeight: 600 }}>Staff Role (Dynamic from User Roles)</label>
          <select
            value={editRole}
            onChange={(e) => {
              const r = e.target.value;
              setEditRole(r);
              setEditPerms(permsForRoleKey(r));
            }}
          >
            {staffRoles.map((sr) => (
              <option key={sr.role_key} value={sr.role_key}>
                {sr.display_name} ({sr.role_key})
              </option>
            ))}
          </select>
          <label style={{ fontSize: 12, fontWeight: 600, marginTop: 4 }}>Menu Action Permissions</label>
          {renderPermissionMatrix(editPerms, setEditPerms, editRole)}
          <button type="submit" className="btn btn-primary">Save Permissions</button>
        </form>
      </Modal>

      <Modal title="Tenant IP Allowlist & Blocklist" open={showIpModal} onClose={() => setShowIpModal(false)}>
        <form onSubmit={handleSaveIpPolicy} style={{ display: 'grid', gap: 10 }}>
          <label style={{ fontSize: 12, fontWeight: 600 }}>
            Allowed IPs / CIDRs (leave empty to allow all; one per line or comma-separated)
          </label>
          <textarea
            rows={3}
            value={allowedIpsText}
            onChange={(e) => setAllowedIpsText(e.target.value)}
            placeholder="e.g. 203.0.113.10&#10;10.0.0.0/8"
          />
          <label style={{ fontSize: 12, fontWeight: 600 }}>Blocked IPs / CIDRs</label>
          <textarea
            rows={3}
            value={blockedIpsText}
            onChange={(e) => setBlockedIpsText(e.target.value)}
            placeholder="e.g. 198.51.100.42"
          />
          {(saAllowedIps.length > 0 || saBlockedIps.length > 0) && (
            <div style={{ fontSize: 11, color: '#64748b', background: '#f8fafc', padding: 8, borderRadius: 6 }}>
              <div><strong>Platform Superadmin Allowlist:</strong> {saAllowedIps.join(', ') || 'None'}</div>
              <div><strong>Platform Superadmin Blocklist:</strong> {saBlockedIps.join(', ') || 'None'}</div>
            </div>
          )}
          <button type="submit" className="btn btn-primary">Save IP Policy</button>
        </form>
      </Modal>
    </div>
  );
}
