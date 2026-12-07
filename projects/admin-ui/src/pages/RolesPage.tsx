import { FormEvent, useCallback, useEffect, useState } from 'react';
import { apiRequest } from '../api';
import Modal from '../Modal';
import { ALL_MENU_OPTIONS } from '../TeamPanel';
import { RoleItem } from '../types/admin';

interface RolesPageProps {
  token: string;
  rolesList: RoleItem[];
  onRefresh: () => Promise<void>;
  onNotice: (msg: string) => void;
}

const INDUSTRIES = [
  'general', 'cab', 'hospital', 'school', 'hotel',
  'ecommerce', 'salon', 'realestate', 'finance', 'travel', 'auto',
];

export default function RolesPage({ token, rolesList, onRefresh, onNotice }: RolesPageProps) {
  const [scopeTab, setScopeTab] = useState<'audience' | 'staff' | 'catalog'>('audience');
  const [seedIndustry, setSeedIndustry] = useState('cab');
  const [catalogRoles, setCatalogRoles] = useState<RoleItem[]>([]);

  // Create form
  const [newRoleKey, setNewRoleKey] = useState('');
  const [newRoleName, setNewRoleName] = useState('');
  const [newRoleDesc, setNewRoleDesc] = useState('');
  const [newRoleScope, setNewRoleScope] = useState<'audience' | 'staff'>('audience');
  const [newCanModifyRag, setNewCanModifyRag] = useState(false);
  const [newCanDelete, setNewCanDelete] = useState(false);

  // Edit / Rename / Limits Modal
  const [editRole, setEditRole] = useState<RoleItem | null>(null);
  const [editName, setEditName] = useState('');
  const [editDesc, setEditDesc] = useState('');
  const [editActive, setEditActive] = useState(true);
  const [editCanModifyRag, setEditCanModifyRag] = useState(false);
  const [editCanDelete, setEditCanDelete] = useState(false);
  const [editCanManageRoles, setEditCanManageRoles] = useState(false);
  const [editMaxPayInr, setEditMaxPayInr] = useState('100000');
  const [editMenuPerms, setEditMenuPerms] = useState<Record<string, string[]>>({});

  const loadCatalog = useCallback(async () => {
    const rows = await apiRequest<RoleItem[]>('/api/v1/roles/global-templates', {}, token).catch(() => []);
    setCatalogRoles(rows);
  }, [token]);

  useEffect(() => {
    void loadCatalog();
  }, [loadCatalog]);

  async function seedIndustryRoles() {
    const created = await apiRequest<unknown[]>(
      '/api/v1/roles/seed-industry',
      { method: 'POST', body: JSON.stringify({ industry: seedIndustry }) },
      token,
    );
    onNotice(`Seeded ${created.length} roles for ${seedIndustry.toUpperCase()}!`);
    await onRefresh();
  }

  async function handleCreateRole(e: FormEvent) {
    e.preventDefault();
    if (!newRoleKey.trim() || !newRoleName.trim()) return;
    await apiRequest(
      '/api/v1/roles',
      {
        method: 'POST',
        body: JSON.stringify({
          role_key: newRoleKey.trim().toLowerCase().replace(/[^a-z0-9_]/g, '_'),
          display_name: newRoleName.trim(),
          role_scope: newRoleScope,
          description: newRoleDesc.trim(),
          limits: {
            can_modify_rag: newRoleScope === 'staff' ? newCanModifyRag : false,
            can_delete_records: newRoleScope === 'staff' ? newCanDelete : false,
          },
          menu_permissions:
            newRoleScope === 'staff'
              ? {
                  dashboard: ['read'],
                  inbox: ['read', 'add', 'edit'],
                  customers: ['read', 'add', 'edit'],
                  ...(newCanModifyRag ? { rag: ['read', 'add', 'edit'] } : {}),
                }
              : {},
        }),
      },
      token,
    );
    setNewRoleKey('');
    setNewRoleName('');
    setNewRoleDesc('');
    setNewCanModifyRag(false);
    setNewCanDelete(false);
    onNotice('Custom role created with strict limits!');
    await onRefresh();
  }

  function openEditModal(r: RoleItem) {
    setEditRole(r);
    setEditName(r.display_name);
    setEditDesc(r.description || '');
    setEditActive(r.is_active !== false);
    setEditCanModifyRag(Boolean(r.limits?.can_modify_rag));
    setEditCanDelete(Boolean(r.limits?.can_delete_records));
    setEditCanManageRoles(Boolean(r.limits?.can_manage_roles));
    setEditMaxPayInr(String(r.limits?.max_payment_inr ?? 100000));
    setEditMenuPerms(r.menu_permissions ? { ...r.menu_permissions } : {});
  }

  function toggleEditMenuAction(menuKey: string, action: 'read' | 'add' | 'edit' | 'delete') {
    const next = { ...editMenuPerms };
    delete next['*'];
    const cur = new Set(next[menuKey] || []);
    if (cur.has(action)) {
      cur.delete(action);
      if (action === 'read') cur.clear();
    } else {
      cur.add(action);
      cur.add('read');
    }
    if (cur.size === 0) delete next[menuKey];
    else next[menuKey] = Array.from(cur);
    setEditMenuPerms(next);
  }

  async function handleSaveRoleEdit(e: FormEvent) {
    e.preventDefault();
    if (!editRole) return;
    const isAudience = (editRole.role_scope || 'audience') === 'audience';
    await apiRequest(
      `/api/v1/roles/${editRole.id}`,
      {
        method: 'PATCH',
        body: JSON.stringify({
          display_name: editName.trim(),
          description: editDesc.trim(),
          is_active: editActive,
          menu_permissions: !isAudience ? editMenuPerms : undefined,
          limits: {
            ...(editRole.limits || {}),
            can_modify_rag: isAudience ? false : editCanModifyRag,
            can_delete_records: isAudience ? false : editCanDelete,
            can_manage_roles: isAudience ? false : editCanManageRoles,
            max_payment_inr: Number(editMaxPayInr) || 0,
          },
        }),
      },
      token,
    );
    setEditRole(null);
    onNotice(`Updated role "${editName.trim()}"!`);
    await onRefresh();
  }

  const audienceRoles = rolesList.filter((r) => (r.role_scope || 'audience') !== 'staff');
  const staffRoles = rolesList.filter((r) => r.role_scope === 'staff' || r.role_scope === 'both');
  const displayedRoles = scopeTab === 'staff' ? staffRoles : audienceRoles;
  const existingKeys = new Set(rolesList.map((r) => r.role_key));

  return (
    <div>
      <div className="page-header">
        <div>
          <h2 style={{ margin: 0, fontSize: 20 }}>Role &amp; Permission Governance ({rolesList.length})</h2>
          <div style={{ fontSize: 12, color: '#64748b' }}>
            Manage End-User chat roles (rename industry defaults, isolate RAG/Tools) and Staff portal roles (Read/Add/Edit/Delete limits)
          </div>
        </div>
        <div style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap' }}>
          <select value={seedIndustry} onChange={(e) => setSeedIndustry(e.target.value)} style={{ fontSize: 12, padding: '6px 8px' }}>
            {INDUSTRIES.map((ind) => (
              <option key={ind} value={ind}>{ind.toUpperCase()}</option>
            ))}
          </select>
          <button type="button" onClick={() => void seedIndustryRoles()}>+ Seed Industry Roles</button>
        </div>
      </div>

      <div style={{ display: 'flex', gap: 8, marginBottom: 14, flexWrap: 'wrap' }}>
        <button type="button" className={`btn ${scopeTab === 'audience' ? 'btn-primary' : ''}`} onClick={() => setScopeTab('audience')}>
          Chat &amp; End-User Roles ({audienceRoles.length})
        </button>
        <button type="button" className={`btn ${scopeTab === 'staff' ? 'btn-primary' : ''}`} onClick={() => setScopeTab('staff')}>
          Staff / Team Roles ({staffRoles.length})
        </button>
        <button type="button" className={`btn ${scopeTab === 'catalog' ? 'btn-primary' : ''}`} onClick={() => { setScopeTab('catalog'); void loadCatalog(); }}>
          Superadmin Public Role Catalog ({catalogRoles.length})
        </button>
      </div>

      {scopeTab === 'catalog' ? (
        <div className="card" style={{ padding: 0, overflow: 'hidden' }}>
          <table className="data-table">
            <thead>
              <tr><th>Scope</th><th>Industry</th><th>Role Key &amp; Name</th><th>Limits</th><th style={{ textAlign: 'right' }}>Action</th></tr>
            </thead>
            <tbody>
              {catalogRoles.map((tpl) => {
                const already = existingKeys.has(tpl.role_key);
                return (
                  <tr key={tpl.id}>
                    <td><span className="badge">{tpl.role_scope || 'audience'}</span></td>
                    <td><span className="badge">{tpl.industry}</span></td>
                    <td>
                      <code>{tpl.role_key}</code> — <strong>{tpl.display_name}</strong>
                      {tpl.description && <div style={{ fontSize: 11, color: '#64748b' }}>{tpl.description}</div>}
                    </td>
                    <td style={{ fontSize: 11, color: '#475569' }}>
                      RAG: {tpl.limits?.can_modify_rag ? 'Yes' : 'No'} | Del: {tpl.limits?.can_delete_records ? 'Yes' : 'No'}
                    </td>
                    <td style={{ textAlign: 'right' }}>
                      {already ? (
                        <span className="badge badge-ok">Added</span>
                      ) : (
                        <button
                          type="button"
                          className="btn btn-primary"
                          style={{ fontSize: 11.5, padding: '4px 10px' }}
                          onClick={async () => {
                            await apiRequest(`/api/v1/roles/global-templates/${tpl.id}/import`, { method: 'POST' }, token);
                            onNotice(`Imported "${tpl.display_name}" into your workspace.`);
                            await onRefresh();
                          }}
                        >
                          + Import Role
                        </button>
                      )}
                    </td>
                  </tr>
                );
              })}
              {catalogRoles.length === 0 && (
                <tr><td colSpan={5} style={{ textAlign: 'center', padding: 20, color: '#64748b' }}>No public role templates published by Superadmin yet.</td></tr>
              )}
            </tbody>
          </table>
        </div>
      ) : (
        <div className="grid-2">
          <div className="card" style={{ padding: 0, overflow: 'hidden' }}>
            <table className="data-table">
              <thead>
                <tr><th>Role</th><th>Industry &amp; Limits</th><th>{scopeTab === 'audience' ? 'Chat Default' : 'Status'}</th><th>Actions</th></tr>
              </thead>
              <tbody>
                {displayedRoles.map((r) => (
                  <tr key={r.id}>
                    <td>
                      <code>{r.role_key}</code>
                      <div><strong>{r.display_name}</strong></div>
                      {r.description && <div style={{ fontSize: 11, color: '#64748b' }}>{r.description}</div>}
                    </td>
                    <td style={{ fontSize: 11 }}>
                      <span className="badge">{r.industry}</span>
                      <div style={{ marginTop: 4, color: '#475569' }}>
                        RAG Write: {r.limits?.can_modify_rag ? 'Allowed' : 'Locked'} • Delete: {r.limits?.can_delete_records ? 'Allowed' : 'Locked'}
                      </div>
                    </td>
                    <td>
                      {scopeTab === 'audience' ? (
                        r.is_default ? (
                          <span className="badge badge-ok">Default Chat Signup</span>
                        ) : (
                          <button
                            type="button"
                            style={{ fontSize: 11, padding: '3px 8px' }}
                            onClick={async () => {
                              await apiRequest(`/api/v1/roles/${r.id}/set-default`, { method: 'PUT' }, token);
                              onNotice(`Set "${r.display_name}" as default public chat registration role.`);
                              await onRefresh();
                            }}
                          >
                            Set Default
                          </button>
                        )
                      ) : (
                        <span className={`badge ${r.is_active !== false ? 'badge-ok' : 'badge-warn'}`}>
                          {r.is_active !== false ? 'Active' : 'Inactive'}
                        </span>
                      )}
                    </td>
                    <td style={{ display: 'flex', gap: 6 }}>
                      <button type="button" style={{ fontSize: 11, padding: '3px 8px' }} onClick={() => openEditModal(r)}>
                        Edit / Rename
                      </button>
                      {r.role_key !== 'owner' && !r.is_default && (
                        <button
                          type="button"
                          className="btn-danger"
                          style={{ fontSize: 11, padding: '3px 8px' }}
                          onClick={async () => {
                            await apiRequest(`/api/v1/roles/${r.id}`, { method: 'DELETE' }, token);
                            onNotice(`Deleted role "${r.display_name}".`);
                            await onRefresh();
                          }}
                        >
                          Delete
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <form onSubmit={handleCreateRole} className="card" style={{ display: 'grid', gap: 10, height: 'fit-content' }}>
            <h3 style={{ marginTop: 0 }}>+ Add Custom Role</h3>
            <select value={newRoleScope} onChange={(e) => setNewRoleScope(e.target.value as 'audience' | 'staff')}>
              <option value="audience">Chat / End-User Role (Passenger, Patient, Broker...)</option>
              <option value="staff">Staff / Portal Role (Dispatcher, RAG Editor...)</option>
            </select>
            <input value={newRoleKey} onChange={(e) => setNewRoleKey(e.target.value)} placeholder="role_key (e.g. fleet_dispatcher)" required />
            <input value={newRoleName} onChange={(e) => setNewRoleName(e.target.value)} placeholder="Display Name (editable anytime)" required />
            <input value={newRoleDesc} onChange={(e) => setNewRoleDesc(e.target.value)} placeholder="What this role can access & limits" />
            {newRoleScope === 'staff' && (
              <div style={{ display: 'grid', gap: 6, fontSize: 12, background: '#f8fafc', padding: 10, borderRadius: 8 }}>
                <label style={{ display: 'flex', gap: 6, alignItems: 'center' }}>
                  <input type="checkbox" checked={newCanModifyRag} onChange={(e) => setNewCanModifyRag(e.target.checked)} />
                  Allow modifying RAG Knowledge Bases
                </label>
                <label style={{ display: 'flex', gap: 6, alignItems: 'center' }}>
                  <input type="checkbox" checked={newCanDelete} onChange={(e) => setNewCanDelete(e.target.checked)} />
                  Allow deleting records / documents / agents
                </label>
              </div>
            )}
            <button type="submit" className="btn-primary">Create Role</button>
          </form>
        </div>
      )}

      <Modal title={editRole ? `Edit Role — ${editRole.role_key}` : 'Edit Role'} open={Boolean(editRole)} onClose={() => setEditRole(null)}>
        <form onSubmit={handleSaveRoleEdit} style={{ display: 'grid', gap: 10 }}>
          <label style={{ fontSize: 12, fontWeight: 600 }}>Display Name (Rename freely for your business)</label>
          <input value={editName} onChange={(e) => setEditName(e.target.value)} required />
          <label style={{ fontSize: 12, fontWeight: 600 }}>Description</label>
          <input value={editDesc} onChange={(e) => setEditDesc(e.target.value)} />
          <label style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 13 }}>
            <input type="checkbox" checked={editActive} onChange={(e) => setEditActive(e.target.checked)} disabled={editRole?.role_key === 'owner'} />
            Role Active (Users with inactive role cannot act)
          </label>

          {editRole?.role_scope === 'staff' && editRole.role_key !== 'owner' && (
            <>
              <div style={{ display: 'grid', gap: 6, fontSize: 12, background: '#f8fafc', padding: 10, borderRadius: 8 }}>
                <strong>Role Limits</strong>
                <label style={{ display: 'flex', gap: 6, alignItems: 'center' }}>
                  <input type="checkbox" checked={editCanModifyRag} onChange={(e) => setEditCanModifyRag(e.target.checked)} />
                  Allow RAG Knowledge changes
                </label>
                <label style={{ display: 'flex', gap: 6, alignItems: 'center' }}>
                  <input type="checkbox" checked={editCanDelete} onChange={(e) => setEditCanDelete(e.target.checked)} />
                  Allow deleting records / KBs / documents
                </label>
                <label style={{ display: 'flex', gap: 6, alignItems: 'center' }}>
                  <input type="checkbox" checked={editCanManageRoles} onChange={(e) => setEditCanManageRoles(e.target.checked)} />
                  Allow managing tenant roles
                </label>
              </div>
              <div style={{ maxHeight: 220, overflowY: 'auto', border: '1px solid #e2e8f0', borderRadius: 8, padding: 8 }}>
                <table style={{ width: '100%', fontSize: 12, borderCollapse: 'collapse' }}>
                  <thead>
                    <tr style={{ textAlign: 'left', borderBottom: '1px solid #e2e8f0' }}>
                      <th>Menu</th><th>Read</th><th>Add</th><th>Edit</th><th>Delete</th>
                    </tr>
                  </thead>
                  <tbody>
                    {ALL_MENU_OPTIONS.map((opt) => {
                      const acts = editMenuPerms['*'] || editMenuPerms[opt.key] || [];
                      return (
                        <tr key={opt.key} style={{ borderBottom: '1px solid #f1f5f9' }}>
                          <td style={{ padding: '4px 6px' }}>{opt.label}</td>
                          {(['read', 'add', 'edit', 'delete'] as const).map((act) => (
                            <td key={act} style={{ textAlign: 'center' }}>
                              <input
                                type="checkbox"
                                checked={acts.includes(act)}
                                disabled={(act === 'delete' && !editCanDelete) || (opt.key === 'rag' && act !== 'read' && !editCanModifyRag)}
                                onChange={() => toggleEditMenuAction(opt.key, act)}
                              />
                            </td>
                          ))}
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </>
          )}

          {editRole?.role_scope !== 'staff' && (
            <div style={{ display: 'grid', gap: 6, fontSize: 12, background: '#f8fafc', padding: 10, borderRadius: 8 }}>
              <strong>Chat / AI Limits (RAG &amp; Delete always locked for customers)</strong>
              <label style={{ fontSize: 12 }}>Max Payment Link Amount (INR)</label>
              <input type="number" value={editMaxPayInr} onChange={(e) => setEditMaxPayInr(e.target.value)} />
            </div>
          )}

          <button type="submit" className="btn btn-primary">Save Role Changes</button>
        </form>
      </Modal>
    </div>
  );
}
