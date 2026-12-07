import { FormEvent, useEffect, useMemo, useState } from 'react';
import { API_BASE, apiRequest } from './api';
import Modal from './Modal';

export interface RagDocItem {
  id: string;
  filename: string;
  status: string;
  chunks: number;
}

export interface RagKBItem {
  id: string;
  name: string;
  description?: string;
  embedding_model: string;
  audience_role?: string;
  document_count?: number;
  chunk_count?: number;
  documents?: RagDocItem[];
}

interface SearchHit {
  chunk_id: string;
  document_id: string;
  filename: string;
  page_number: number;
  chunk_index: number;
  content: string;
  lexical_score: number;
  semantic_score: number;
  hybrid_score: number;
}

export default function RagPanel({
  token,
  kbs,
  rolesList,
  selectedAgentId,
  onRefresh,
  onNotice,
}: {
  token: string;
  kbs: RagKBItem[];
  rolesList: { id: string; role_key: string; display_name: string; role_scope?: string }[];
  selectedAgentId: string;
  onRefresh: () => Promise<void>;
  onNotice: (msg: string) => void;
}) {
  const [roleFilter, setRoleFilter] = useState('ALL');
  const [searchFilter, setSearchFilter] = useState('');
  const [globalKbTemplates, setGlobalKbTemplates] = useState<{ id: string; name: string; description: string; industry: string }[]>([]);
  const [cloningKbId, setCloningKbId] = useState<string | null>(null);

  useEffect(() => {
    void apiRequest<{ id: string; name: string; description: string; industry: string }[]>('/api/v1/knowledge-bases/global-templates', {}, token)
      .then((rows) => setGlobalKbTemplates(rows))
      .catch(() => setGlobalKbTemplates([]));
  }, [token]);

  // Add / Edit Group Modal
  const [groupModalOpen, setGroupModalOpen] = useState(false);
  const [editingKb, setEditingKb] = useState<RagKBItem | null>(null);
  const [gName, setGName] = useState('');
  const [gDesc, setGDesc] = useState('');
  const [gRole, setGRole] = useState('all');
  const [savingGroup, setSavingGroup] = useState(false);

  // Delete Group Modal
  const [deleteTarget, setDeleteTarget] = useState<RagKBItem | null>(null);
  const [deleting, setDeleting] = useState(false);

  // Upload / Paste Content Modal
  const [ingestKb, setIngestKb] = useState<RagKBItem | null>(null);
  const [ingestMode, setIngestMode] = useState<'file' | 'paste' | 'url'>('file');
  const [uploadFile, setUploadFile] = useState<File | null>(null);
  const [pasteTitle, setPasteTitle] = useState('');
  const [pasteContent, setPasteContent] = useState('');
  const [ingestUrl, setIngestUrl] = useState('');
  const [ingesting, setIngesting] = useState(false);

  // Search Modal
  const [searchModalOpen, setSearchModalOpen] = useState(false);
  const [searchKbId, setSearchKbId] = useState('');
  const [searchQuery, setSearchQuery] = useState('');
  const [searchHits, setSearchHits] = useState<SearchHit[]>([]);
  const [searching, setSearching] = useState(false);

  // Chunks Preview Modal
  const [previewDoc, setPreviewDoc] = useState<{ kbName: string; doc: RagDocItem } | null>(null);
  const [previewChunks, setPreviewChunks] = useState<{ id: string; chunk_index: number; page_number: number; content: string }[]>([]);
  const [loadingChunks, setLoadingChunks] = useState(false);

  const availableRoles = useMemo(() => {
    const set = new Set<string>(['all', 'customer', 'driver', 'vendor', 'corporate']);
    rolesList
      .filter((r) => (r.role_scope || 'audience') !== 'staff')
      .forEach((r) => set.add(r.role_key));
    kbs.forEach((k) => {
      if (k.audience_role) set.add(k.audience_role);
    });
    return Array.from(set);
  }, [rolesList, kbs]);

  const filteredKbs = useMemo(() => {
    return kbs.filter((k) => {
      const r = k.audience_role || 'all';
      if (roleFilter !== 'ALL' && r !== roleFilter) return false;
      if (searchFilter.trim()) {
        const q = searchFilter.trim().toLowerCase();
        const docsText = (k.documents || []).map((d) => d.filename).join(' ').toLowerCase();
        if (!k.name.toLowerCase().includes(q) && !r.toLowerCase().includes(q) && !docsText.includes(q)) {
          return false;
        }
      }
      return true;
    });
  }, [kbs, roleFilter, searchFilter]);

  const totalDocs = kbs.reduce((acc, k) => acc + (k.document_count ?? k.documents?.length ?? 0), 0);
  const totalChunks = kbs.reduce(
    (acc, k) => acc + (k.chunk_count ?? (k.documents || []).reduce((s, d) => s + d.chunks, 0)),
    0
  );
  const uniqueRolesCount = new Set(kbs.map((k) => k.audience_role || 'all')).size;

  function openAddModal() {
    setEditingKb(null);
    setGName('');
    setGDesc('');
    setGRole('all');
    setGroupModalOpen(true);
  }

  function openEditModal(kb: RagKBItem) {
    setEditingKb(kb);
    setGName(kb.name);
    setGDesc(kb.description || '');
    setGRole(kb.audience_role || 'all');
    setGroupModalOpen(true);
  }

  async function handleSaveGroup(e: FormEvent) {
    e.preventDefault();
    if (!gName.trim()) return;
    setSavingGroup(true);
    try {
      if (editingKb) {
        await apiRequest(
          `/api/v1/knowledge-bases/${editingKb.id}`,
          {
            method: 'PUT',
            body: JSON.stringify({ name: gName.trim(), description: gDesc.trim(), audience_role: gRole }),
          },
          token
        );
        onNotice(`Updated RAG group "${gName.trim()}" (${gRole}).`);
      } else {
        const created = await apiRequest<RagKBItem>(
          '/api/v1/knowledge-bases',
          {
            method: 'POST',
            body: JSON.stringify({ name: gName.trim(), description: gDesc.trim(), audience_role: gRole }),
          },
          token
        );
        if (selectedAgentId) {
          await apiRequest(`/api/v1/agents/${selectedAgentId}/knowledge-bases/${created.id}`, { method: 'POST' }, token).catch(() => {});
        }
        onNotice(`Created RAG group "${created.name}" (${gRole}).`);
      }
      setGroupModalOpen(false);
      await onRefresh();
    } catch (err) {
      onNotice(err instanceof Error ? err.message : 'Failed to save RAG group');
    } finally {
      setSavingGroup(false);
    }
  }

  async function handleDeleteGroup() {
    if (!deleteTarget) return;
    setDeleting(true);
    try {
      await apiRequest(`/api/v1/knowledge-bases/${deleteTarget.id}`, { method: 'DELETE' }, token);
      onNotice(`Deleted RAG group "${deleteTarget.name}".`);
      setDeleteTarget(null);
      await onRefresh();
    } catch (err) {
      onNotice(err instanceof Error ? err.message : 'Failed to delete RAG group');
    } finally {
      setDeleting(false);
    }
  }

  async function handleIngestSubmit(e: FormEvent) {
    e.preventDefault();
    if (!ingestKb) return;
    setIngesting(true);
    try {
      if (ingestMode === 'file') {
        if (!uploadFile) return;
        const form = new FormData();
        form.append('file', uploadFile);
        const res = await fetch(
          `${API_BASE}/api/v1/knowledge-bases/${ingestKb.id}/documents`,
          { method: 'POST', headers: { Authorization: `Bearer ${token}` }, body: form }
        );
        if (!res.ok) throw new Error(await res.text());
        const data = await res.json();
        onNotice(`Indexed "${data.filename}" (${data.chunks_created} chunks) into ${ingestKb.name}.`);
        setUploadFile(null);
      } else if (ingestMode === 'url') {
        if (!ingestUrl.trim()) return;
        const data = await apiRequest<{ filename: string; chunks_created: number }>(
          `/api/v1/knowledge-bases/${ingestKb.id}/ingest-url`,
          { method: 'POST', body: JSON.stringify({ url: ingestUrl.trim() }) },
          token
        );
        onNotice(`Ingested URL "${data.filename}" (${data.chunks_created} chunks) into ${ingestKb.name}.`);
        setIngestUrl('');
      } else {
        if (!pasteTitle.trim() || !pasteContent.trim()) return;
        const data = await apiRequest<{ filename: string; chunks_created: number }>(
          `/api/v1/knowledge-bases/${ingestKb.id}/text`,
          {
            method: 'POST',
            body: JSON.stringify({ title: pasteTitle.trim(), content: pasteContent.trim() }),
          },
          token
        );
        onNotice(`Indexed "${data.filename}" (${data.chunks_created} chunks) into ${ingestKb.name}.`);
        setPasteTitle('');
        setPasteContent('');
      }
      setIngestKb(null);
      await onRefresh();
    } catch (err) {
      onNotice(err instanceof Error ? err.message : 'Ingestion failed');
    } finally {
      setIngesting(false);
    }
  }

  async function handleDeleteDoc(kb: RagKBItem, doc: RagDocItem) {
    try {
      await apiRequest(`/api/v1/knowledge-bases/${kb.id}/documents/${doc.id}`, { method: 'DELETE' }, token);
      onNotice(`Removed "${doc.filename}" from ${kb.name}.`);
      await onRefresh();
    } catch (err) {
      onNotice(err instanceof Error ? err.message : 'Failed to delete document');
    }
  }

  async function openChunkPreview(kb: RagKBItem, doc: RagDocItem) {
    setPreviewDoc({ kbName: kb.name, doc });
    setLoadingChunks(true);
    try {
      const chunks = await apiRequest<{ id: string; chunk_index: number; page_number: number; content: string }[]>(
        `/api/v1/knowledge-bases/${kb.id}/documents/${doc.id}/chunks`,
        {},
        token
      );
      setPreviewChunks(chunks);
    } finally {
      setLoadingChunks(false);
    }
  }

  async function runSearch(e: FormEvent) {
    e.preventDefault();
    const targetId = searchKbId || kbs[0]?.id;
    if (!targetId || !searchQuery.trim()) return;
    setSearching(true);
    try {
      const hits = await apiRequest<SearchHit[]>(
        `/api/v1/knowledge-bases/${targetId}/search`,
        { method: 'POST', body: JSON.stringify({ query: searchQuery.trim(), top_k: 5 }) },
        token
      );
      setSearchHits(hits);
    } finally {
      setSearching(false);
    }
  }

  return (
    <div style={{ display: 'grid', gap: 16 }}>
      {/* Header */}
      <div className="page-header">
        <div>
          <h2 className="page-title">Role-Scoped RAG Knowledge Studio ({kbs.length})</h2>
          <p className="page-subtitle">
            Organize documents and FAQs by user role (Customer, Driver, Vendor, Doctor, Associate) so AI replies stay strictly role-accurate.
          </p>
        </div>
        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
          <button
            type="button"
            className="btn"
            onClick={async () => {
              try {
                const res = await apiRequest<{ chunks_reindexed: number; embedding_provider: string }>(
                  '/api/v1/knowledge-bases/reindex-all',
                  { method: 'POST', body: JSON.stringify({ embedding_provider: 'auto' }) },
                  token
                );
                onNotice(`Re-indexed ${res.chunks_reindexed} chunk(s) using "${res.embedding_provider}" embeddings.`);
                await onRefresh();
              } catch (err) {
                onNotice(err instanceof Error ? err.message : 'Re-index failed');
              }
            }}
            disabled={kbs.length === 0}
          >
            Upgrade to Live Embeddings
          </button>
          <button
            type="button"
            className="btn"
            onClick={() => {
              setSearchKbId(kbs[0]?.id || '');
              setSearchHits([]);
              setSearchModalOpen(true);
            }}
            disabled={kbs.length === 0}
          >
            Test RAG Search
          </button>
          <button type="button" className="btn btn-primary" onClick={openAddModal}>
            + Add RAG Group
          </button>
        </div>
      </div>

      {globalKbTemplates.length > 0 && (
        <div className="card" style={{ padding: 12, background: '#f8fafc', display: 'grid', gap: 8 }}>
          <div style={{ fontSize: 13, fontWeight: 700 }}>Ready-Made Knowledge Base Templates (For Your Industry)</div>
          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
            {globalKbTemplates.map((tpl) => (
              <div key={tpl.id} style={{ background: '#fff', border: '1px solid #e2e8f0', borderRadius: 8, padding: '8px 12px', display: 'flex', alignItems: 'center', gap: 10 }}>
                <div>
                  <div style={{ fontSize: 12.5, fontWeight: 600 }}>{tpl.name}</div>
                  <div style={{ fontSize: 11, color: '#64748b' }}>{tpl.description}</div>
                </div>
                <button
                  type="button"
                  className="btn btn-primary"
                  style={{ fontSize: 11.5, padding: '4px 10px', whiteSpace: 'nowrap' }}
                  disabled={cloningKbId === tpl.id}
                  onClick={async () => {
                    setCloningKbId(tpl.id);
                    try {
                      await apiRequest(`/api/v1/knowledge-bases/global-templates/${tpl.id}/clone`, { method: 'POST' }, token);
                      onNotice(`Added "${tpl.name}" to your Knowledge Bases!`);
                      await onRefresh();
                    } catch (err) {
                      onNotice(err instanceof Error ? err.message : 'Failed to clone knowledge base');
                    } finally {
                      setCloningKbId(null);
                    }
                  }}
                >
                  {cloningKbId === tpl.id ? 'Copying...' : '+ Copy & Add'}
                </button>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* KPI Strip */}
      <div className="kpi-grid">
        <div className="kpi-card">
          <div className="kpi-label">Knowledge Groups</div>
          <div className="kpi-value">{kbs.length}</div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">Indexed Documents</div>
          <div className="kpi-value">{totalDocs}</div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">Vector + Lexical Chunks</div>
          <div className="kpi-value">{totalChunks}</div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">User Roles Covered</div>
          <div className="kpi-value">{uniqueRolesCount}</div>
        </div>
      </div>

      {/* Filter Bar */}
      <div className="card" style={{ padding: '10px 14px', display: 'flex', gap: 10, flexWrap: 'wrap', alignItems: 'center', justifyContent: 'space-between' }}>
        <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', alignItems: 'center' }}>
          <span style={{ fontSize: 12, fontWeight: 600, color: '#64748b' }}>Filter Role:</span>
          <button
            type="button"
            className={`btn ${roleFilter === 'ALL' ? 'btn-primary' : ''}`}
            style={{ padding: '4px 10px', fontSize: 12 }}
            onClick={() => setRoleFilter('ALL')}
          >
            All ({kbs.length})
          </button>
          {Array.from(new Set(kbs.map((k) => k.audience_role || 'all'))).map((r) => (
            <button
              key={r}
              type="button"
              className={`btn ${roleFilter === r ? 'btn-primary' : ''}`}
              style={{ padding: '4px 10px', fontSize: 12, textTransform: 'capitalize' }}
              onClick={() => setRoleFilter(r)}
            >
              {r}
            </button>
          ))}
        </div>
        <input
          value={searchFilter}
          onChange={(e) => setSearchFilter(e.target.value)}
          placeholder="Filter groups or filenames..."
          style={{ minWidth: 220 }}
        />
      </div>

      {/* Groups Table */}
      <div className="card" style={{ padding: 0, overflow: 'hidden' }}>
        <table className="data-table">
          <thead>
            <tr>
              <th>Knowledge Group</th>
              <th>User Role</th>
              <th>Indexed Documents &amp; Chunks</th>
              <th style={{ textAlign: 'right' }}>Actions</th>
            </tr>
          </thead>
          <tbody>
            {filteredKbs.length === 0 ? (
              <tr>
                <td colSpan={4} style={{ textAlign: 'center', color: '#64748b', padding: 28 }}>
                  No RAG groups match your filter. Click <strong>+ Add RAG Group</strong> to create one.
                </td>
              </tr>
            ) : (
              filteredKbs.map((k) => (
                <tr key={k.id}>
                  <td>
                    <div style={{ fontWeight: 700 }}>{k.name}</div>
                    {k.description && <div style={{ fontSize: 12, color: '#475569' }}>{k.description}</div>}
                    <div style={{ fontSize: 11, color: '#94a3b8' }}>{k.embedding_model}</div>
                  </td>
                  <td>
                    <span className="badge" style={{ textTransform: 'capitalize' }}>
                      {k.audience_role || 'all'}
                    </span>
                  </td>
                  <td>
                    {k.documents && k.documents.length > 0 ? (
                      <div style={{ display: 'grid', gap: 5 }}>
                        {k.documents.map((d) => (
                          <div key={d.id} style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 12 }}>
                            <code>{d.filename}</code>
                            <span style={{ color: '#64748b' }}>({d.chunks} chunks)</span>
                            <button
                              type="button"
                              style={{ padding: '2px 7px', fontSize: 11 }}
                              onClick={() => void openChunkPreview(k, d)}
                            >
                              View Chunks
                            </button>
                            <button
                              type="button"
                              className="btn-danger"
                              style={{ padding: '2px 7px', fontSize: 11 }}
                              onClick={() => void handleDeleteDoc(k, d)}
                              title="Delete document"
                            >
                              ×
                            </button>
                          </div>
                        ))}
                      </div>
                    ) : (
                      <span style={{ fontSize: 12, color: '#94a3b8' }}>No documents yet — click + Upload / Paste</span>
                    )}
                  </td>
                  <td style={{ textAlign: 'right' }}>
                    <div style={{ display: 'inline-flex', gap: 6, flexWrap: 'wrap', justifyContent: 'flex-end' }}>
                      <button
                        type="button"
                        className="btn btn-primary"
                        style={{ padding: '5px 10px', fontSize: 12 }}
                        onClick={() => {
                          setIngestKb(k);
                          setIngestMode('file');
                        }}
                      >
                        + Upload / Paste
                      </button>
                      <button
                        type="button"
                        style={{ padding: '5px 10px', fontSize: 12 }}
                        onClick={() => {
                          setSearchKbId(k.id);
                          setSearchQuery(k.name.split(' ')[0] || 'policy');
                          setSearchHits([]);
                          setSearchModalOpen(true);
                        }}
                      >
                        Test Search
                      </button>
                      <button
                        type="button"
                        style={{ padding: '5px 10px', fontSize: 12 }}
                        onClick={() => openEditModal(k)}
                      >
                        Edit
                      </button>
                      <button
                        type="button"
                        className="btn-danger"
                        style={{ padding: '5px 10px', fontSize: 12 }}
                        onClick={() => setDeleteTarget(k)}
                      >
                        Delete
                      </button>
                    </div>
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>

      {/* Add / Edit RAG Group Modal */}
      <Modal
        title={editingKb ? `Edit RAG Group — ${editingKb.name}` : 'Add Role-Scoped RAG Knowledge Group'}
        open={groupModalOpen}
        onClose={() => setGroupModalOpen(false)}
      >
        <form onSubmit={handleSaveGroup} style={{ display: 'grid', gap: 12 }}>
          <div>
            <label style={{ fontSize: 12, fontWeight: 600 }}>Knowledge Group Name</label>
            <input
              value={gName}
              onChange={(e) => setGName(e.target.value)}
              placeholder="e.g. Driver Payout Policy, Kashmir Packages FAQ"
              required
              style={{ width: '100%' }}
            />
          </div>
          <div>
            <label style={{ fontSize: 12, fontWeight: 600 }}>Target User Role</label>
            <select value={gRole} onChange={(e) => setGRole(e.target.value)} style={{ width: '100%' }}>
              {availableRoles.map((r) => (
                <option key={r} value={r}>
                  {r === 'all' ? 'All Users (Public + Internal)' : `Role: ${r}`}
                </option>
              ))}
            </select>
          </div>
          <div>
            <label style={{ fontSize: 12, fontWeight: 600 }}>Description (Optional)</label>
            <textarea
              rows={2}
              value={gDesc}
              onChange={(e) => setGDesc(e.target.value)}
              placeholder="What questions should this knowledge group answer?"
              style={{ width: '100%' }}
            />
          </div>
          <div style={{ display: 'flex', gap: 8, justifyContent: 'flex-end' }}>
            <button type="button" onClick={() => setGroupModalOpen(false)}>Cancel</button>
            <button type="submit" className="btn-primary" disabled={savingGroup}>
              {savingGroup ? 'Saving...' : editingKb ? 'Save Changes' : 'Create RAG Group'}
            </button>
          </div>
        </form>
      </Modal>

      {/* Delete Confirmation Modal */}
      <Modal
        title="Delete RAG Knowledge Group"
        open={Boolean(deleteTarget)}
        onClose={() => setDeleteTarget(null)}
      >
        {deleteTarget && (
          <div style={{ display: 'grid', gap: 12 }}>
            <p style={{ margin: 0, fontSize: 13 }}>
              Are you sure you want to delete <strong>{deleteTarget.name}</strong> and all of its indexed documents &amp; chunks? This cannot be undone.
            </p>
            <div style={{ display: 'flex', gap: 8, justifyContent: 'flex-end' }}>
              <button type="button" onClick={() => setDeleteTarget(null)}>Cancel</button>
              <button type="button" className="btn-danger" onClick={() => void handleDeleteGroup()} disabled={deleting}>
                {deleting ? 'Deleting...' : 'Confirm Delete'}
              </button>
            </div>
          </div>
        )}
      </Modal>

      {/* Upload File or Paste Text Modal */}
      <Modal
        title={ingestKb ? `Add Knowledge to "${ingestKb.name}"` : 'Add Knowledge'}
        open={Boolean(ingestKb)}
        onClose={() => setIngestKb(null)}
      >
        {ingestKb && (
          <form onSubmit={handleIngestSubmit} style={{ display: 'grid', gap: 12 }}>
            <div style={{ display: 'flex', gap: 8 }}>
              <button
                type="button"
                className={`btn ${ingestMode === 'file' ? 'btn-primary' : ''}`}
                style={{ flex: 1 }}
                onClick={() => setIngestMode('file')}
              >
                Upload File
              </button>
              <button
                type="button"
                className={`btn ${ingestMode === 'paste' ? 'btn-primary' : ''}`}
                style={{ flex: 1 }}
                onClick={() => setIngestMode('paste')}
              >
                Paste Text / FAQ
              </button>
              <button
                type="button"
                className={`btn ${ingestMode === 'url' ? 'btn-primary' : ''}`}
                style={{ flex: 1 }}
                onClick={() => setIngestMode('url')}
              >
                Website URL
              </button>
            </div>

            {ingestMode === 'file' ? (
              <div style={{ display: 'grid', gap: 8, padding: 12, background: '#f8fafc', borderRadius: 8, border: '1px dashed #cbd5e1' }}>
                <label style={{ fontSize: 12, fontWeight: 600 }}>Choose Document</label>
                <input type="file" onChange={(e) => setUploadFile(e.target.files?.[0] || null)} required />
              </div>
            ) : ingestMode === 'url' ? (
              <div style={{ display: 'grid', gap: 8 }}>
                <label style={{ fontSize: 12, fontWeight: 600 }}>Public Website URL (SSRF Protected)</label>
                <input
                  type="url"
                  value={ingestUrl}
                  onChange={(e) => setIngestUrl(e.target.value)}
                  placeholder="https://yourdomain.com/faq"
                  required
                />
              </div>
            ) : (
              <div style={{ display: 'grid', gap: 8 }}>
                <label style={{ fontSize: 12, fontWeight: 600 }}>Document Title</label>
                <input
                  value={pasteTitle}
                  onChange={(e) => setPasteTitle(e.target.value)}
                  placeholder="e.g. Refund & Cancellation FAQ"
                  required
                />
                <label style={{ fontSize: 12, fontWeight: 600 }}>Paste FAQ / Policy / Pricing Text</label>
                <textarea
                  rows={6}
                  value={pasteContent}
                  onChange={(e) => setPasteContent(e.target.value)}
                  placeholder="Paste your pricing, itinerary, SOP, or FAQ text here..."
                  required
                />
              </div>
            )}

            <div style={{ display: 'flex', gap: 8, justifyContent: 'flex-end' }}>
              <button type="button" onClick={() => setIngestKb(null)}>Cancel</button>
              <button type="submit" className="btn-primary" disabled={ingesting}>
                {ingesting ? 'Indexing...' : 'Upload & Index'}
              </button>
            </div>
          </form>
        )}
      </Modal>

      {/* Live RAG Search Modal */}
      <Modal
        title="Test Live RAG Hybrid Search"
        open={searchModalOpen}
        onClose={() => setSearchModalOpen(false)}
      >
        <div style={{ display: 'grid', gap: 12, maxHeight: '75vh', overflowY: 'auto' }}>
          <form onSubmit={runSearch} style={{ display: 'grid', gap: 8 }}>
            <select value={searchKbId} onChange={(e) => setSearchKbId(e.target.value)}>
              {kbs.map((k) => (
                <option key={k.id} value={k.id}>
                  {k.name} ({k.audience_role || 'all'})
                </option>
              ))}
            </select>
            <div style={{ display: 'flex', gap: 8 }}>
              <input
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder="Ask a test question..."
                style={{ flex: 1 }}
                required
              />
              <button type="submit" className="btn-primary" disabled={searching}>
                {searching ? 'Searching...' : 'Search'}
              </button>
            </div>
          </form>

          {searchHits.length > 0 && (
            <div style={{ display: 'grid', gap: 8 }}>
              {searchHits.map((h) => (
                <div key={h.chunk_id} style={{ border: '1px solid #e2e8f0', borderRadius: 8, padding: 10, background: '#f8fafc' }}>
                  <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 11, marginBottom: 4 }}>
                    <code>{h.filename} (chunk #{h.chunk_index})</code>
                    <strong style={{ color: '#4f46e5' }}>Score: {(h.hybrid_score * 100).toFixed(0)}%</strong>
                  </div>
                  <div style={{ fontSize: 12.5, color: '#0f172a', lineHeight: 1.45 }}>{h.content}</div>
                </div>
              ))}
            </div>
          )}
        </div>
      </Modal>

      {/* Chunks Preview Modal */}
      <Modal
        title={previewDoc ? `Indexed Chunks — ${previewDoc.doc.filename}` : 'Indexed Chunks'}
        open={Boolean(previewDoc)}
        onClose={() => setPreviewDoc(null)}
      >
        {loadingChunks ? (
          <div style={{ padding: 16, fontSize: 13, color: '#64748b' }}>Loading chunks...</div>
        ) : (
          <div style={{ display: 'grid', gap: 8, maxHeight: '70vh', overflowY: 'auto' }}>
            {previewChunks.map((c) => (
              <div key={c.id} style={{ border: '1px solid #e2e8f0', borderRadius: 8, padding: 10, background: '#f8fafc' }}>
                <div style={{ fontSize: 11, fontWeight: 700, color: '#64748b', marginBottom: 4 }}>
                  Chunk #{c.chunk_index} (Page {c.page_number})
                </div>
                <div style={{ fontSize: 12.5, color: '#0f172a', whiteSpace: 'pre-wrap' }}>{c.content}</div>
              </div>
            ))}
          </div>
        )}
      </Modal>
    </div>
  );
}
