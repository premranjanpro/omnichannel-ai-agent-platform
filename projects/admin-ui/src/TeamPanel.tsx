import { FormEvent, useCallback, useEffect, useState } from 'react';
import { apiRequest } from './api';
import Modal from './Modal';

export interface StaffMemberItem {
  user_id: string;
  email: string;
  full_name: string;
  role: string;
  allowed_menus: string[];
}

export const ALL_MENU_OPTIONS: { key: string; label: string }[] = [
  { key: 'dashboard', label: 'Dashboard' },
  { key: 'agents', label: 'Agents' },
  { key: 'models', label: 'AI Models' },
  { key: 'flows', label: 'Flow Builder' },
  { key: 'rag', label: 'RAG' },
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
  { key: 'audit', label: 'Audit Trail' },
];

const ROLE_PRESETS: Record<string, string[]> = {
  owner: ['*'],
  admin: ALL_MENU_OPTIONS.map((m) => m.key).filter((k) => k !== 'payments'),
  manager: ['dashboard', 'agents', 'flows', 'rag', 'roles', 'customers', 'inbox', 'approvals', 'campaigns', 'wa', 'templates', 'contacts'],
  operator: ['inbox', 'customers', 'approvals', 'contacts', 'wa'],
  viewer: ['dashboard', 'inbox', 'customers', 'evals'],
};

export default function TeamPanel({
  token,
  hasTenantContext,
}: {
  token: string;
  hasTenantContext: boolean;
}) {
  const [members, setMembers] = useState<StaffMemberItem[]>([]);
  const [notice, setNotice] = useState('');
  const [loading, setLoading] = useState(false);

  // Add Staff Modal
  const [showAddModal, setShowAddModal] = useState(false);
  const [newEmail, setNewEmail] = useState('');
  const [newFullName, setNewFullName] = useState('');
  const [newPassword, setNewPassword] = useState('12345678');
  const [newRole, setNewRole] = useState('manager');
  const [newMenus, setNewMenus] = useState<string[]>(ROLE_PRESETS.manager);

  // Edit Permissions Modal
  const [editingMember, setEditingMember] = useState<StaffMemberItem | null>(null);
  const [editRole, setEditRole] = useState('manager');
  const [editMenus, setEditMenus] = useState<string[]>([]);

  const loadMembers = useCallback(async () => {
    if (!hasTenantContext) return;
    setLoading(true);
    try {
      const list = await apiRequest<StaffMemberItem[]>('/api/v1/tenants/me/members', {}, token);
      setMembers(list);
    } catch (err) {
      setNotice(err instanceof Error ? err.message : 'Failed to load staff members');
    } finally {
      setLoading(false);
    }
  }, [hasTenantContext, token]);

  useEffect(() => {
    void loadMembers();
  }, [loadMembers]);

  function toggleMenu(list: string[], setList: (v: string[]) => void, key: string) {
    if (key === '*') {
      setList(list.includes('*') ? [] : ['*']);
      return;
    }
    const base = list.includes('*') ? ALL_MENU_OPTIONS.map((m) => m.key) : [...list];
    if (base.includes(key)) {
      setList(base.filter((k) => k !== key));
    } else {
      setList([...base, key]);
    }
  }

  async function handleAddStaff(e: FormEvent) {
    e.preventDefault();
    setNotice('');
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
            allowed_menus: newMenus,
          }),
        },
        token,
      );
      setShowAddModal(false);
      setNewEmail('');
      setNewFullName('');
      setNewPassword('12345678');
      setNewRole('manager');
      setNewMenus(ROLE_PRESETS.manager);
      setNotice('Staff user added with custom menu permissions.');
      await loadMembers();
    } catch (err) {
      setNotice(err instanceof Error ? err.message : 'Failed to add staff user');
    }
  }

  function openEditModal(m: StaffMemberItem) {
    setEditingMember(m);
    setEditRole(m.role);
    setEditMenus(m.allowed_menus && m.allowed_menus.length > 0 ? m.allowed_menus : ['*']);
  }

  async function handleSavePermissions(e: FormEvent) {
    e.preventDefault();
    if (!editingMember) return;
    setNotice('');
    try {
      await apiRequest<StaffMemberItem>(
        `/api/v1/tenants/me/members/${editingMember.user_id}/permissions`,
        {
          method: 'PATCH',
          body: JSON.stringify({
            role: editRole,
            allowed_menus: editMenus,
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

  if (!hasTenantContext) {
    return (
      <div className="card">
        <p style={{ margin: 0, color: '#64748b' }}>
          Select or switch to a tenant first to manage staff users and menu permissions.
        </p>
      </div>
    );
  }

  return (
    <div>
      <div className="page-header">
        <div>
          <h2 className="page-title">Team &amp; Menu Permissions ({members.length})</h2>
          <p className="page-subtitle">
            Manage internal staff users (Owner, Admin, Manager, Operator, Viewer) and control which top-menu tabs each user can access.
          </p>
        </div>
        <button className="btn btn-primary" onClick={() => setShowAddModal(true)}>
          + Add Staff User
        </button>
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
              <th>Allowed Menus</th>
              <th style={{ textAlign: 'right' }}>Actions</th>
            </tr>
          </thead>
          <tbody>
            {members.map((m) => (
              <tr key={m.user_id}>
                <td><strong>{m.full_name}</strong></td>
                <td>{m.email}</td>
                <td>
                  <span className="badge" style={{ textTransform: 'capitalize' }}>
                    {m.role}
                  </span>
                </td>
                <td>
                  {m.allowed_menus?.includes('*') ? (
                    <span className="badge badge-success">All Menus (*)</span>
                  ) : (
                    <div style={{ display: 'flex', flexWrap: 'wrap', gap: 4 }}>
                      {(m.allowed_menus || []).map((menuKey) => {
                        const label = ALL_MENU_OPTIONS.find((o) => o.key === menuKey)?.label || menuKey;
                        return (
                          <span key={menuKey} className="badge" style={{ fontSize: 11 }}>
                            {label}
                          </span>
                        );
                      })}
                    </div>
                  )}
                </td>
                <td style={{ textAlign: 'right' }}>
                  <button className="btn" onClick={() => openEditModal(m)}>
                    Edit Permissions
                  </button>
                </td>
              </tr>
            ))}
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
          <input
            value={newFullName}
            onChange={(e) => setNewFullName(e.target.value)}
            placeholder="Full Name (e.g. Riya Sharma)"
            required
          />
          <input
            type="email"
            value={newEmail}
            onChange={(e) => setNewEmail(e.target.value)}
            placeholder="Staff Email"
            required
          />
          <input
            type="password"
            value={newPassword}
            onChange={(e) => setNewPassword(e.target.value)}
            placeholder="Initial Password (min 8 chars)"
            minLength={8}
            required
          />
          <label style={{ fontSize: 12, fontWeight: 600 }}>Staff Role</label>
          <select
            value={newRole}
            onChange={(e) => {
              const r = e.target.value;
              setNewRole(r);
              setNewMenus(ROLE_PRESETS[r] || ['inbox']);
            }}
          >
            <option value="owner">Owner (Full Access)</option>
            <option value="admin">Admin</option>
            <option value="manager">Manager</option>
            <option value="operator">Operator</option>
            <option value="viewer">Viewer</option>
          </select>

          <label style={{ fontSize: 12, fontWeight: 600, marginTop: 4 }}>Allowed Menus</label>
          <label style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 13, fontWeight: 600 }}>
            <input
              type="checkbox"
              checked={newMenus.includes('*')}
              onChange={() => toggleMenu(newMenus, setNewMenus, '*')}
            />
            Full Access (All Menus *)
          </label>
          {!newMenus.includes('*') && (
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(2, 1fr)', gap: 6, maxHeight: 220, overflowY: 'auto', padding: 8, border: '1px solid #e2e8f0', borderRadius: 8 }}>
              {ALL_MENU_OPTIONS.map((opt) => (
                <label key={opt.key} style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: 12 }}>
                  <input
                    type="checkbox"
                    checked={newMenus.includes(opt.key)}
                    onChange={() => toggleMenu(newMenus, setNewMenus, opt.key)}
                  />
                  {opt.label}
                </label>
              ))}
            </div>
          )}

          <button type="submit" className="btn btn-primary">Create Staff User</button>
        </form>
      </Modal>

      <Modal
        title={editingMember ? `Edit Permissions — ${editingMember.full_name}` : 'Edit Permissions'}
        open={Boolean(editingMember)}
        onClose={() => setEditingMember(null)}
      >
        <form onSubmit={handleSavePermissions} style={{ display: 'grid', gap: 10 }}>
          <label style={{ fontSize: 12, fontWeight: 600 }}>Staff Role</label>
          <select value={editRole} onChange={(e) => setEditRole(e.target.value)}>
            <option value="owner">Owner</option>
            <option value="admin">Admin</option>
            <option value="manager">Manager</option>
            <option value="operator">Operator</option>
            <option value="viewer">Viewer</option>
          </select>

          <label style={{ fontSize: 12, fontWeight: 600, marginTop: 4 }}>Allowed Menus</label>
          <label style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 13, fontWeight: 600 }}>
            <input
              type="checkbox"
              checked={editMenus.includes('*')}
              onChange={() => toggleMenu(editMenus, setEditMenus, '*')}
            />
            Full Access (All Menus *)
          </label>
          {!editMenus.includes('*') && (
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(2, 1fr)', gap: 6, maxHeight: 240, overflowY: 'auto', padding: 8, border: '1px solid #e2e8f0', borderRadius: 8 }}>
              {ALL_MENU_OPTIONS.map((opt) => (
                <label key={opt.key} style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: 12 }}>
                  <input
                    type="checkbox"
                    checked={editMenus.includes(opt.key)}
                    onChange={() => toggleMenu(editMenus, setEditMenus, opt.key)}
                  />
                  {opt.label}
                </label>
              ))}
            </div>
          )}

          <button type="submit" className="btn btn-primary">Save Permissions</button>
        </form>
      </Modal>
    </div>
  );
}
