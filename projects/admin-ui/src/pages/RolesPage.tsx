import { FormEvent, useState } from 'react';
import { apiRequest } from '../api';
import { RoleItem } from '../types/admin';

interface RolesPageProps {
  token: string;
  rolesList: RoleItem[];
  onRefresh: () => Promise<void>;
  onNotice: (msg: string) => void;
}

export default function RolesPage({ token, rolesList, onRefresh, onNotice }: RolesPageProps) {
  const [newRoleKey, setNewRoleKey] = useState('');
  const [newRoleName, setNewRoleName] = useState('');
  const [newRoleDesc, setNewRoleDesc] = useState('');

  async function seedIndustryRoles(ind: string) {
    const created = await apiRequest<unknown[]>(
      '/api/v1/roles/seed-industry',
      { method: 'POST', body: JSON.stringify({ industry: ind }) },
      token,
    );
    onNotice(`Seeded ${created.length} roles for ${ind.toUpperCase()}!`);
    await onRefresh();
  }

  async function handleCreateRole(e: FormEvent) {
    e.preventDefault();
    if (!newRoleKey || !newRoleName) return;
    await apiRequest(
      '/api/v1/roles',
      {
        method: 'POST',
        body: JSON.stringify({ role_key: newRoleKey, display_name: newRoleName, description: newRoleDesc }),
      },
      token,
    );
    setNewRoleKey('');
    setNewRoleName('');
    setNewRoleDesc('');
    onNotice('Custom user role created!');
    await onRefresh();
  }

  return (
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
            <thead><tr><th>Role Key</th><th>Display Name</th><th>Industry</th><th>Public Default</th><th>Actions</th></tr></thead>
            <tbody>
              {rolesList.map((r) => (
                <tr key={r.id}>
                  <td><code>{r.role_key}</code></td>
                  <td>
                    <strong>{r.display_name}</strong>
                    {r.description && <div style={{ fontSize: 11, color: '#64748b' }}>{r.description}</div>}
                  </td>
                  <td><span className="badge">{r.industry}</span></td>
                  <td>
                    {r.is_default ? (
                      <span className="badge badge-ok">Default Public Signup</span>
                    ) : (
                      <button
                        type="button"
                        style={{ fontSize: 11, padding: '3px 8px' }}
                        onClick={async () => {
                          await apiRequest(`/api/v1/roles/${r.id}/set-default`, { method: 'PUT' }, token);
                          onNotice(`Set "${r.display_name}" as default public signup User Type.`);
                          await onRefresh();
                        }}
                      >
                        Set as Default
                      </button>
                    )}
                  </td>
                  <td>
                    <button
                      type="button"
                      className="btn-danger"
                      style={{ fontSize: 11, padding: '3px 8px' }}
                      onClick={async () => {
                        await apiRequest(`/api/v1/roles/${r.id}`, { method: 'DELETE' }, token);
                        onNotice(`Deleted User Type "${r.display_name}".`);
                        await onRefresh();
                      }}
                    >
                      Delete
                    </button>
                  </td>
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
  );
}

