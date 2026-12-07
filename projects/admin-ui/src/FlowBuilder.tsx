import { useCallback, useEffect, useMemo, useState } from 'react';
import {
  Background,
  BackgroundVariant,
  Controls,
  Edge,
  Handle,
  MarkerType,
  MiniMap,
  Node,
  NodeProps,
  Position,
  ReactFlow,
  addEdge,
  useEdgesState,
  useNodesState,
  Connection,
} from '@xyflow/react';
import '@xyflow/react/dist/style.css';
import { apiRequest } from './api';

export type FlowNodeType =
  | 'trigger'
  | 'ai_reply'
  | 'ask_input'
  | 'condition'
  | 'call_tool'
  | 'approval_action'
  | 'end';

interface FlowRecord {
  id: string;
  agent_id: string;
  name: string;
  description: string;
  audience_role?: string;
  nodes: { id: string; type?: string; position?: { x: number; y: number }; data?: Record<string, unknown> }[];
  edges: { id: string; source: string; target: string; sourceHandle?: string; label?: string }[];
  version: number;
}

interface ToolOption {
  id: string;
  name: string;
  method?: string;
  endpoint?: string;
  audience_role?: string;
}

interface FlowBuilderProps {
  token: string;
  agentId: string;
}

interface GlobalFlowTemplateItem {
  id: string;
  name: string;
  description: string;
  industry: string;
}

const NODE_META: Record<
  FlowNodeType,
  { label: string; short: string; color: string; bg: string; border: string; badge: string }
> = {
  trigger: {
    label: 'Trigger',
    short: 'TRG',
    color: '#047857',
    bg: '#ecfdf5',
    border: '#6ee7b7',
    badge: '#d1fae5',
  },
  ai_reply: {
    label: 'AI / RAG Reply',
    short: 'AI',
    color: '#4338ca',
    bg: '#eef2ff',
    border: '#a5b4fc',
    badge: '#e0e7ff',
  },
  ask_input: {
    label: 'Ask Input',
    short: 'ASK',
    color: '#0369a1',
    bg: '#f0f9ff',
    border: '#7dd3fc',
    badge: '#e0f2fe',
  },
  condition: {
    label: 'Condition Branch',
    short: 'IF',
    color: '#b45309',
    bg: '#fffbeb',
    border: '#fcd34d',
    badge: '#fef3c7',
  },
  call_tool: {
    label: 'Call API / Tool',
    short: 'API',
    color: '#6d28d9',
    bg: '#f5f3ff',
    border: '#c4b5fd',
    badge: '#ede9fe',
  },
  approval_action: {
    label: 'Action / Approval',
    short: 'ACT',
    color: '#be123c',
    bg: '#fff1f2',
    border: '#fda4af',
    badge: '#ffe4e6',
  },
  end: {
    label: 'End / Handoff',
    short: 'END',
    color: '#334155',
    bg: '#f8fafc',
    border: '#cbd5e1',
    badge: '#e2e8f0',
  },
};

function getNodeMeta(nodeType: unknown) {
  const key = String(nodeType || 'ai_reply') as FlowNodeType;
  return NODE_META[key] || NODE_META.ai_reply;
}

function summarizeNodeData(data: Record<string, unknown>): string {
  const nt = String(data.nodeType || 'ai_reply');
  if (nt === 'trigger') return `Event: ${String(data.triggerEvent || 'inbound_message')}`;
  if (nt === 'ai_reply') return String(data.prompt || 'Reply using AI & RAG knowledge base');
  if (nt === 'ask_input') return `Save to {{${String(data.varKey || 'user_input')}}}: ${String(data.prompt || 'Ask question')}`;
  if (nt === 'condition') return `If: ${String(data.conditionExpr || 'intent == "book"')}`;
  if (nt === 'call_tool') return `Tool: ${String(data.toolName || 'select_api_tool')}`;
  if (nt === 'approval_action') return `Action: ${String(data.actionType || 'human_approval')}`;
  return String(data.outcome || 'Complete flow');
}

function StudioNodeTile({ data, selected }: NodeProps) {
  const d = (data || {}) as Record<string, unknown>;
  const nt = String(d.nodeType || 'ai_reply') as FlowNodeType;
  const meta = getNodeMeta(nt);
  const executed = Boolean(d._executed);

  return (
    <div
      style={{
        width: 245,
        background: '#ffffff',
        borderRadius: 12,
        border: executed
          ? '2px solid #16a34a'
          : selected
            ? `2px solid ${meta.color}`
            : `1.5px solid ${meta.border}`,
        boxShadow: selected
          ? `0 8px 20px -4px ${meta.color}33`
          : executed
            ? '0 6px 18px rgba(22,163,74,0.22)'
            : '0 2px 8px rgba(15,23,42,0.06)',
        overflow: 'hidden',
        fontFamily: 'inherit',
      }}
    >
      {nt !== 'trigger' && (
        <Handle type="target" position={Position.Left} style={{ width: 10, height: 10, background: meta.color, border: '2px solid #fff' }} />
      )}

      <div
        style={{
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          padding: '6px 10px',
          background: meta.bg,
          borderBottom: `1px solid ${meta.border}`,
        }}
      >
        <span style={{ fontSize: 10, fontWeight: 800, letterSpacing: '0.04em', color: meta.color }}>
          {meta.short} • {meta.label.toUpperCase()}
        </span>
        {executed && (
          <span style={{ fontSize: 10, fontWeight: 700, color: '#15803d', background: '#dcfce7', padding: '1px 6px', borderRadius: 999 }}>
            RAN
          </span>
        )}
      </div>

      <div style={{ padding: '9px 11px' }}>
        <div style={{ fontWeight: 700, fontSize: 13, color: '#0f172a', marginBottom: 4 }}>
          {String(d.label || meta.label)}
        </div>
        <div
          style={{
            fontSize: 11.5,
            color: '#475569',
            lineHeight: 1.35,
            display: '-webkit-box',
            WebkitLineClamp: 2,
            WebkitBoxOrient: 'vertical',
            overflow: 'hidden',
          }}
        >
          {summarizeNodeData(d)}
        </div>
      </div>

      {nt === 'condition' ? (
        <>
          <Handle
            type="source"
            id="true"
            position={Position.Right}
            style={{ top: '36%', width: 10, height: 10, background: '#16a34a', border: '2px solid #fff' }}
          />
          <div style={{ position: 'absolute', right: 14, top: '26%', fontSize: 9, fontWeight: 700, color: '#15803d' }}>TRUE</div>
          <Handle
            type="source"
            id="false"
            position={Position.Right}
            style={{ top: '74%', width: 10, height: 10, background: '#dc2626', border: '2px solid #fff' }}
          />
          <div style={{ position: 'absolute', right: 14, top: '64%', fontSize: 9, fontWeight: 700, color: '#b91c1c' }}>FALSE</div>
        </>
      ) : nt !== 'end' ? (
        <Handle type="source" position={Position.Right} style={{ width: 10, height: 10, background: meta.color, border: '2px solid #fff' }} />
      ) : null}
    </div>
  );
}

const NODE_TYPES = { studioNode: StudioNodeTile };

const FLOW_TEMPLATES: Record<
  string,
  { name: string; role: string; nodes: Node[]; edges: Edge[] }
> = {
  lead_qualifier: {
    name: 'Lead Qualifier & Email Follow-Up',
    role: 'customer',
    nodes: [
      { id: 'n1', type: 'studioNode', position: { x: 40, y: 120 }, data: { label: 'Inbound Lead Message', nodeType: 'trigger', triggerEvent: 'inbound_message' } },
      { id: 'n2', type: 'studioNode', position: { x: 330, y: 120 }, data: { label: 'Capture Budget & Need', nodeType: 'ask_input', varKey: 'budget', prompt: 'What is your target budget and timeline?' } },
      { id: 'n3', type: 'studioNode', position: { x: 620, y: 120 }, data: { label: 'Check Hot Lead', nodeType: 'condition', conditionExpr: 'score == "hot" or budget >= 25000' } },
      { id: 'n4', type: 'studioNode', position: { x: 930, y: 40 }, data: { label: 'Email Quotation & Notify', nodeType: 'approval_action', actionType: 'send_email' } },
      { id: 'n5', type: 'studioNode', position: { x: 930, y: 210 }, data: { label: 'Nurture via AI / RAG', nodeType: 'ai_reply', prompt: 'Share helpful brochure details from RAG and keep warm.', useRag: true } },
    ],
    edges: [
      { id: 'e1-2', source: 'n1', target: 'n2', markerEnd: { type: MarkerType.ArrowClosed } },
      { id: 'e2-3', source: 'n2', target: 'n3', markerEnd: { type: MarkerType.ArrowClosed } },
      { id: 'e3-4', source: 'n3', sourceHandle: 'true', target: 'n4', label: 'True', markerEnd: { type: MarkerType.ArrowClosed } },
      { id: 'e3-5', source: 'n3', sourceHandle: 'false', target: 'n5', label: 'False', markerEnd: { type: MarkerType.ArrowClosed } },
    ],
  },
  booking_payment: {
    name: 'Booking + Business API + Payment Link',
    role: 'customer',
    nodes: [
      { id: 'n1', type: 'studioNode', position: { x: 40, y: 120 }, data: { label: 'Customer Booking Intent', nodeType: 'trigger', triggerEvent: 'inbound_message' } },
      { id: 'n2', type: 'studioNode', position: { x: 330, y: 120 }, data: { label: 'Answer Pricing from RAG', nodeType: 'ai_reply', prompt: 'Quote accurate package/service pricing using attached RAG KB.', useRag: true } },
      { id: 'n3', type: 'studioNode', position: { x: 620, y: 120 }, data: { label: 'Execute Booking API', nodeType: 'call_tool', toolName: 'create_booking' } },
      { id: 'n4', type: 'studioNode', position: { x: 910, y: 120 }, data: { label: 'Send Payment Link', nodeType: 'approval_action', actionType: 'create_payment_link' } },
    ],
    edges: [
      { id: 'e1-2', source: 'n1', target: 'n2', markerEnd: { type: MarkerType.ArrowClosed } },
      { id: 'e2-3', source: 'n2', target: 'n3', markerEnd: { type: MarkerType.ArrowClosed } },
      { id: 'e3-4', source: 'n3', target: 'n4', markerEnd: { type: MarkerType.ArrowClosed } },
    ],
  },
  rag_handoff: {
    name: 'RAG Support & Human Escalation',
    role: 'all',
    nodes: [
      { id: 'n1', type: 'studioNode', position: { x: 40, y: 120 }, data: { label: 'Support Query', nodeType: 'trigger', triggerEvent: 'inbound_message' } },
      { id: 'n2', type: 'studioNode', position: { x: 330, y: 120 }, data: { label: 'AI Knowledge Resolution', nodeType: 'ai_reply', prompt: 'Resolve query using role-scoped RAG documents.', useRag: true } },
      { id: 'n3', type: 'studioNode', position: { x: 620, y: 120 }, data: { label: 'Needs Human Agent?', nodeType: 'condition', conditionExpr: 'confidence < 0.7 or escalated == true' } },
      { id: 'n4', type: 'studioNode', position: { x: 930, y: 40 }, data: { label: 'Escalate to Live Inbox', nodeType: 'approval_action', actionType: 'human_approval' } },
      { id: 'n5', type: 'studioNode', position: { x: 930, y: 210 }, data: { label: 'Mark Resolved', nodeType: 'end', outcome: 'resolved_by_ai' } },
    ],
    edges: [
      { id: 'e1-2', source: 'n1', target: 'n2', markerEnd: { type: MarkerType.ArrowClosed } },
      { id: 'e2-3', source: 'n2', target: 'n3', markerEnd: { type: MarkerType.ArrowClosed } },
      { id: 'e3-4', source: 'n3', sourceHandle: 'true', target: 'n4', label: 'Escalate', markerEnd: { type: MarkerType.ArrowClosed } },
      { id: 'e3-5', source: 'n3', sourceHandle: 'false', target: 'n5', label: 'Resolved', markerEnd: { type: MarkerType.ArrowClosed } },
    ],
  },
};

function autoArrangeNodes(nodes: Node[], edges: Edge[]): Node[] {
  const depthMap = new Map<string, number>();
  const triggers = nodes.filter((n) => String(n.data?.nodeType) === 'trigger');
  const queue: string[] = triggers.length > 0 ? triggers.map((t) => t.id) : nodes.slice(0, 1).map((n) => n.id);
  queue.forEach((id) => depthMap.set(id, 0));

  let head = 0;
  while (head < queue.length) {
    const cur = queue[head++];
    const d = depthMap.get(cur) ?? 0;
    for (const e of edges) {
      if (e.source === cur && !depthMap.has(e.target)) {
        depthMap.set(e.target, d + 1);
        queue.push(e.target);
      }
    }
  }

  const colBuckets = new Map<number, Node[]>();
  nodes.forEach((n, idx) => {
    const col = depthMap.get(n.id) ?? idx;
    const arr = colBuckets.get(col) || [];
    arr.push(n);
    colBuckets.set(col, arr);
  });

  return nodes.map((n) => {
    const col = depthMap.get(n.id) ?? 0;
    const bucket = colBuckets.get(col) || [n];
    const row = bucket.findIndex((b) => b.id === n.id);
    return {
      ...n,
      position: { x: 40 + col * 295, y: 40 + row * 155 },
    };
  });
}

export default function FlowBuilder({ token, agentId }: FlowBuilderProps) {
  const [flows, setFlows] = useState<FlowRecord[]>([]);
  const [globalFlowTemplates, setGlobalFlowTemplates] = useState<GlobalFlowTemplateItem[]>([]);
  const [cloningFlowId, setCloningFlowId] = useState<string | null>(null);

  useEffect(() => {
    void apiRequest<GlobalFlowTemplateItem[]>('/api/v1/flows/global-templates', {}, token)
      .then((rows) => setGlobalFlowTemplates(rows))
      .catch(() => setGlobalFlowTemplates([]));
  }, [token]);
  const [tools, setTools] = useState<ToolOption[]>([]);
  const [activeFlowId, setActiveFlowId] = useState<string>('');
  const [flowName, setFlowName] = useState('Customer Support & Booking Flow');
  const [audienceRole, setAudienceRole] = useState('all');
  const [viewMode, setViewMode] = useState<'canvas' | 'list'>(() => {
    return localStorage.getItem('agentos_flow_view') === 'list' ? 'list' : 'canvas';
  });

  const [nodes, setNodes, onNodesChange] = useNodesState<Node>(FLOW_TEMPLATES.booking_payment.nodes);
  const [edges, setEdges, onEdgesChange] = useEdgesState<Edge>(FLOW_TEMPLATES.booking_payment.edges);
  const [selectedNodeId, setSelectedNodeId] = useState<string | null>(null);
  const [statusMsg, setStatusMsg] = useState<string>('');

  // Simulator state
  const [showSim, setShowSim] = useState(false);
  const [simMessage, setSimMessage] = useState('Hi, I want pricing and booking details.');
  const [simRole, setSimRole] = useState('customer');
  const [simTrace, setSimTrace] = useState<{ node_id?: string; type?: string; output?: unknown }[]>([]);
  const [simState, setSimState] = useState<Record<string, unknown> | null>(null);

  const loadFlowsAndTools = useCallback(async () => {
    if (!token) return;
    try {
      const [flowList, toolList] = await Promise.all([
        apiRequest<FlowRecord[]>('/api/v1/flows', {}, token),
        apiRequest<ToolOption[]>('/api/v1/tools', {}, token).catch(() => []),
      ]);
      setFlows(flowList);
      setTools(toolList);
      if (flowList.length > 0 && !activeFlowId) {
        hydrateFromRecord(flowList[0]);
      }
    } catch {
      // keep starter graph
    }
  }, [token]);

  useEffect(() => {
    void loadFlowsAndTools();
  }, [loadFlowsAndTools]);

  function hydrateFromRecord(f: FlowRecord) {
    setActiveFlowId(f.id);
    setFlowName(f.name);
    setAudienceRole(f.audience_role || 'all');
    const rawNodes: Node[] = (f.nodes || []).map((n, idx) => ({
      id: n.id,
      type: 'studioNode',
      position: n.position || { x: 40 + (idx % 4) * 290, y: 60 + Math.floor(idx / 4) * 150 },
      data: {
        ...(n.data || {}),
        nodeType: n.type || n.data?.nodeType || 'ai_reply',
        label: String(n.data?.label || n.id),
      },
    }));
    const rawEdges: Edge[] = (f.edges || []).map((e) => ({
      id: e.id,
      source: e.source,
      target: e.target,
      sourceHandle: e.sourceHandle,
      label: e.label,
      markerEnd: { type: MarkerType.ArrowClosed },
    }));
    setNodes(autoArrangeNodes(rawNodes, rawEdges));
    setEdges(rawEdges);
    setSelectedNodeId(null);
    setSimTrace([]);
  }

  const onConnect = useCallback(
    (params: Connection) => {
      const label = params.sourceHandle === 'true' ? 'True' : params.sourceHandle === 'false' ? 'False' : undefined;
      setEdges((eds) =>
        addEdge({ ...params, label, markerEnd: { type: MarkerType.ArrowClosed } }, eds)
      );
    },
    [setEdges]
  );

  function switchView(next: 'canvas' | 'list') {
    setViewMode(next);
    localStorage.setItem('agentos_flow_view', next);
  }

  function addBlock(blockType: FlowNodeType) {
    const meta = NODE_META[blockType];
    const id = `n${Date.now().toString().slice(-4)}`;
    const newNode: Node = {
      id,
      type: 'studioNode',
      position: { x: 100 + (nodes.length % 4) * 280, y: 80 + Math.floor(nodes.length / 4) * 150 },
      data: {
        label: meta.label,
        nodeType: blockType,
        prompt: blockType === 'ai_reply' ? 'Answer concisely using role-scoped RAG KB.' : undefined,
        useRag: blockType === 'ai_reply',
        varKey: blockType === 'ask_input' ? 'user_detail' : undefined,
        conditionExpr: blockType === 'condition' ? 'intent == "book"' : undefined,
        toolName: blockType === 'call_tool' ? tools[0]?.name || '' : undefined,
        actionType: blockType === 'approval_action' ? 'send_email' : undefined,
        triggerEvent: blockType === 'trigger' ? 'inbound_message' : undefined,
      },
    };
    setNodes((nds) => [...nds, newNode]);
    setSelectedNodeId(id);
  }

  function updateNodeData(nodeId: string, patch: Record<string, unknown>) {
    setNodes((nds) =>
      nds.map((n) => (n.id === nodeId ? { ...n, data: { ...(n.data || {}), ...patch } } : n))
    );
  }

  function deleteNode(nodeId: string) {
    setNodes((nds) => nds.filter((n) => n.id !== nodeId));
    setEdges((eds) => eds.filter((e) => e.source !== nodeId && e.target !== nodeId));
    if (selectedNodeId === nodeId) setSelectedNodeId(null);
  }

  function applyTemplate(tplKey: string) {
    const tpl = FLOW_TEMPLATES[tplKey];
    if (!tpl) return;
    setActiveFlowId('');
    setFlowName(tpl.name);
    setAudienceRole(tpl.role);
    setNodes(tpl.nodes);
    setEdges(tpl.edges);
    setSelectedNodeId(null);
    setSimTrace([]);
    setStatusMsg(`Loaded template: ${tpl.name}`);
  }

  const validationIssues = useMemo(() => {
    const issues: { nodeId?: string; message: string }[] = [];
    const triggers = nodes.filter((n) => String(n.data?.nodeType) === 'trigger');
    if (triggers.length === 0) {
      issues.push({ message: 'Add at least one Trigger node to start the flow.' });
    }
    const connectedIds = new Set<string>();
    edges.forEach((e) => {
      connectedIds.add(e.source);
      connectedIds.add(e.target);
    });
    nodes.forEach((n) => {
      const nt = String(n.data?.nodeType || 'ai_reply');
      const label = String(n.data?.label || n.id);
      if (nodes.length > 1 && !connectedIds.has(n.id)) {
        issues.push({ nodeId: n.id, message: `"${label}" is disconnected from the graph.` });
      }
      if (nt === 'ai_reply' && !String(n.data?.prompt || '').trim()) {
        issues.push({ nodeId: n.id, message: `"${label}" needs an AI prompt.` });
      }
      if (nt === 'call_tool' && !String(n.data?.toolName || '').trim()) {
        issues.push({ nodeId: n.id, message: `"${label}" needs an API / Plugin tool selected.` });
      }
      if (nt === 'condition') {
        const outCount = edges.filter((e) => e.source === n.id).length;
        if (outCount < 2) {
          issues.push({ nodeId: n.id, message: `"${label}" should connect both True and False branches.` });
        }
      }
    });
    return issues;
  }, [nodes, edges]);

  async function saveFlow(runAfter = false) {
    if (!agentId) {
      setStatusMsg('Select or create an Agent first.');
      return;
    }
    setStatusMsg(runAfter ? 'Saving & simulating flow...' : 'Saving flow...');
    const payloadNodes = nodes.map((n) => ({
      id: n.id,
      type: String(n.data?.nodeType || 'ai_reply'),
      position: n.position,
      data: n.data,
    }));
    const payloadEdges = edges.map((e) => ({
      id: e.id,
      source: e.source,
      target: e.target,
      sourceHandle: e.sourceHandle,
      label: typeof e.label === 'string' ? e.label : undefined,
    }));

    try {
      let saved: FlowRecord;
      if (activeFlowId) {
        saved = await apiRequest<FlowRecord>(
          `/api/v1/flows/${activeFlowId}`,
          {
            method: 'PUT',
            body: JSON.stringify({
              name: flowName,
              audience_role: audienceRole,
              nodes: payloadNodes,
              edges: payloadEdges,
            }),
          },
          token
        );
      } else {
        saved = await apiRequest<FlowRecord>(
          '/api/v1/flows',
          {
            method: 'POST',
            body: JSON.stringify({
              agent_id: agentId,
              name: flowName,
              audience_role: audienceRole,
              nodes: payloadNodes,
              edges: payloadEdges,
            }),
          },
          token
        );
      }
      setActiveFlowId(saved.id);
      setFlows((prev) => [saved, ...prev.filter((f) => f.id !== saved.id)]);

      if (runAfter) {
        const run = await apiRequest<{
          status: string;
          state: Record<string, unknown>;
          steps_trace: { node_id?: string; type?: string; output?: unknown }[];
        }>(
          `/api/v1/flows/${saved.id}/run`,
          {
            method: 'POST',
            body: JSON.stringify({ initial_state: { message: simMessage, audience_role: simRole } }),
          },
          token
        );
        const trace = Array.isArray(run.steps_trace) ? run.steps_trace : [];
        const executedIds = new Set(trace.map((s) => String(s.node_id || '')));
        setNodes((nds) =>
          nds.map((n) => ({
            ...n,
            data: { ...(n.data || {}), _executed: executedIds.has(n.id) },
          }))
        );
        setSimTrace(trace);
        setSimState(run.state || {});
        setStatusMsg(`Saved v${saved.version} & executed (${run.status}) • ${trace.length} steps traced`);
      } else {
        setStatusMsg(`Saved "${saved.name}" (v${saved.version})`);
      }
    } catch (err) {
      setStatusMsg(`Error: ${(err as Error).message}`);
    }
  }

  async function handleDeleteFlow() {
    if (!activeFlowId) return;
    try {
      await apiRequest(`/api/v1/flows/${activeFlowId}`, { method: 'DELETE' }, token);
      const remaining = flows.filter((f) => f.id !== activeFlowId);
      setFlows(remaining);
      if (remaining.length > 0) {
        hydrateFromRecord(remaining[0]);
      } else {
        applyTemplate('booking_payment');
      }
      setStatusMsg('Deleted flow.');
    } catch (err) {
      setStatusMsg(`Error: ${(err as Error).message}`);
    }
  }

  const selectedNode = nodes.find((n) => n.id === selectedNodeId) || null;

  return (
    <div style={{ display: 'grid', gap: 12 }}>
      {globalFlowTemplates.length > 0 && (
        <div className="card" style={{ padding: 12, background: '#f8fafc', display: 'grid', gap: 8 }}>
          <div style={{ fontSize: 13, fontWeight: 700 }}>Ready-Made Flow Templates (For Your Industry)</div>
          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
            {globalFlowTemplates.map((tpl) => (
              <div key={tpl.id} style={{ background: '#fff', border: '1px solid #e2e8f0', borderRadius: 8, padding: '8px 12px', display: 'flex', alignItems: 'center', gap: 10 }}>
                <div>
                  <div style={{ fontSize: 12.5, fontWeight: 600 }}>{tpl.name}</div>
                  <div style={{ fontSize: 11, color: '#64748b' }}>{tpl.description}</div>
                </div>
                <button
                  type="button"
                  className="btn btn-primary"
                  style={{ fontSize: 11.5, padding: '4px 10px', whiteSpace: 'nowrap' }}
                  disabled={cloningFlowId === tpl.id}
                  onClick={async () => {
                    setCloningFlowId(tpl.id);
                    try {
                      const q = agentId ? `?agent_id=${agentId}` : '';
                      const created = await apiRequest<FlowRecord>(`/api/v1/flows/global-templates/${tpl.id}/clone${q}`, { method: 'POST' }, token);
                      setFlows((prev) => [created, ...prev]);
                    } finally {
                      setCloningFlowId(null);
                    }
                  }}
                >
                  {cloningFlowId === tpl.id ? 'Copying...' : '+ Copy & Add'}
                </button>
              </div>
            ))}
          </div>
        </div>
      )}
      {/* Top Studio Header Bar */}
      <div
        className="card"
        style={{
          padding: '12px 16px',
          display: 'flex',
          gap: 10,
          flexWrap: 'wrap',
          alignItems: 'center',
          justifyContent: 'space-between',
        }}
      >
        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'center' }}>
          <select
            value={activeFlowId}
            onChange={(e) => {
              const found = flows.find((f) => f.id === e.target.value);
              if (found) hydrateFromRecord(found);
            }}
            style={{ minWidth: 210, fontWeight: 600 }}
          >
            <option value="">-- New Unsaved Flow --</option>
            {flows.map((f) => (
              <option key={f.id} value={f.id}>
                {f.name} ({f.audience_role || 'all'} • v{f.version})
              </option>
            ))}
          </select>

          <input
            value={flowName}
            onChange={(e) => setFlowName(e.target.value)}
            placeholder="Flow Name"
            style={{ minWidth: 210 }}
          />

          <select value={audienceRole} onChange={(e) => setAudienceRole(e.target.value)}>
            <option value="all">Role: All Users</option>
            <option value="customer">Role: customer</option>
            <option value="driver">Role: driver</option>
            <option value="vendor">Role: vendor</option>
            <option value="patient">Role: patient</option>
            <option value="doctor">Role: doctor</option>
            <option value="technician">Role: technician</option>
            <option value="travel_agent">Role: travel_agent</option>
          </select>

          <select
            value=""
            onChange={(e) => {
              if (e.target.value) applyTemplate(e.target.value);
            }}
          >
            <option value="">+ Load AI Template...</option>
            <option value="lead_qualifier">Lead Qualifier &amp; Email Follow-Up</option>
            <option value="booking_payment">Booking + Business API + Payment Link</option>
            <option value="rag_handoff">RAG Support &amp; Human Escalation</option>
          </select>
        </div>

        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'center' }}>
          <div style={{ display: 'inline-flex', background: '#f1f5f9', padding: 3, borderRadius: 8, border: '1px solid #e2e8f0' }}>
            <button
              type="button"
              onClick={() => switchView('canvas')}
              style={{
                padding: '5px 12px',
                border: 'none',
                borderRadius: 6,
                background: viewMode === 'canvas' ? '#ffffff' : 'transparent',
                fontWeight: viewMode === 'canvas' ? 700 : 500,
                boxShadow: viewMode === 'canvas' ? '0 1px 3px rgba(0,0,0,0.08)' : 'none',
              }}
            >
              Canvas
            </button>
            <button
              type="button"
              onClick={() => switchView('list')}
              style={{
                padding: '5px 12px',
                border: 'none',
                borderRadius: 6,
                background: viewMode === 'list' ? '#ffffff' : 'transparent',
                fontWeight: viewMode === 'list' ? 700 : 500,
                boxShadow: viewMode === 'list' ? '0 1px 3px rgba(0,0,0,0.08)' : 'none',
              }}
            >
              List View
            </button>
          </div>

          <button type="button" onClick={() => setNodes((nds) => autoArrangeNodes(nds, edges))}>
            Auto-Layout
          </button>
          <button type="button" onClick={() => setShowSim((s) => !s)}>
            {showSim ? 'Hide Simulator' : 'Test Simulator'}
          </button>
          <button type="button" className="btn-primary" onClick={() => void saveFlow(false)}>
            Save Flow
          </button>
          {activeFlowId && (
            <button type="button" className="btn-danger" onClick={() => void handleDeleteFlow()}>
              Delete
            </button>
          )}
        </div>
      </div>

      {/* Node Palette + Color Legend */}
      <div
        className="card"
        style={{
          padding: '10px 14px',
          display: 'flex',
          gap: 8,
          flexWrap: 'wrap',
          alignItems: 'center',
          justifyContent: 'space-between',
        }}
      >
        <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', alignItems: 'center' }}>
          <span style={{ fontSize: 12, fontWeight: 700, color: '#475569', marginRight: 4 }}>Add Node:</span>
          {(Object.keys(NODE_META) as FlowNodeType[]).map((nt) => {
            const m = NODE_META[nt];
            return (
              <button
                key={nt}
                type="button"
                onClick={() => addBlock(nt)}
                style={{
                  background: m.bg,
                  color: m.color,
                  border: `1px solid ${m.border}`,
                  fontWeight: 600,
                  fontSize: 12,
                  padding: '5px 10px',
                }}
              >
                + {m.label}
              </button>
            );
          })}
        </div>
        {statusMsg && <span style={{ fontSize: 12, fontWeight: 600, color: '#4f46e5' }}>{statusMsg}</span>}
      </div>

      {/* Interactive Simulator Bar */}
      {showSim && (
        <div className="card" style={{ padding: 14, background: '#f8fafc', display: 'grid', gap: 10 }}>
          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'center' }}>
            <strong style={{ fontSize: 13 }}>Live Flow Test Simulator:</strong>
            <input
              value={simMessage}
              onChange={(e) => setSimMessage(e.target.value)}
              placeholder="Sample user message..."
              style={{ flex: 1, minWidth: 220 }}
            />
            <select value={simRole} onChange={(e) => setSimRole(e.target.value)}>
              <option value="customer">customer</option>
              <option value="driver">driver</option>
              <option value="vendor">vendor</option>
              <option value="patient">patient</option>
              <option value="doctor">doctor</option>
            </select>
            <button type="button" className="btn-primary" onClick={() => void saveFlow(true)}>
              Run &amp; Highlight Path
            </button>
          </div>
          {simTrace.length > 0 && (
            <div style={{ display: 'grid', gap: 6 }}>
              <div style={{ fontSize: 12, fontWeight: 700, color: '#0f172a' }}>
                Execution Trace ({simTrace.length} steps)
              </div>
              <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
                {simTrace.map((step, i) => (
                  <div
                    key={`${step.node_id}-${i}`}
                    style={{
                      background: '#fff',
                      border: '1px solid #bbf7d0',
                      borderRadius: 8,
                      padding: '6px 10px',
                      fontSize: 12,
                    }}
                  >
                    <strong>{i + 1}. {step.node_id}</strong> ({step.type})
                  </div>
                ))}
              </div>
              {simState && (
                <pre style={{ margin: 0, background: '#0f172a', color: '#e2e8f0', padding: 10, borderRadius: 8, fontSize: 11, overflowX: 'auto' }}>
                  {JSON.stringify(simState, null, 2)}
                </pre>
              )}
            </div>
          )}
        </div>
      )}

      {/* Main Stage: Canvas/List + Right-Side Node Inspector */}
      <div style={{ display: 'grid', gridTemplateColumns: selectedNode && viewMode === 'canvas' ? '1fr 330px' : '1fr', gap: 12 }}>
        {viewMode === 'canvas' ? (
          <div style={{ height: 500, border: '1px solid #e2e8f0', borderRadius: 12, overflow: 'hidden', background: '#ffffff' }}>
            <ReactFlow
              nodes={nodes}
              edges={edges}
              nodeTypes={NODE_TYPES}
              onNodesChange={onNodesChange}
              onEdgesChange={onEdgesChange}
              onConnect={onConnect}
              onNodeClick={(_e, node) => setSelectedNodeId(node.id)}
              onPaneClick={() => setSelectedNodeId(null)}
              fitView
            >
              <MiniMap zoomable pannable style={{ height: 95, width: 140 }} />
              <Controls />
              <Background variant={BackgroundVariant.Dots} gap={18} size={1} color="#cbd5e1" />
            </ReactFlow>
          </div>
        ) : (
          <div className="card" style={{ display: 'grid', gap: 10 }}>
            <div style={{ fontWeight: 700, fontSize: 14 }}>Linear Step-by-Step Flow Editor ({nodes.length} nodes)</div>
            {nodes.map((n, idx) => {
              const d = (n.data || {}) as Record<string, unknown>;
              const meta = getNodeMeta(d.nodeType);
              return (
                <div
                  key={n.id}
                  style={{
                    border: `1.5px solid ${meta.border}`,
                    borderRadius: 10,
                    padding: 12,
                    background: '#fff',
                    display: 'grid',
                    gap: 8,
                  }}
                >
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                    <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
                      <span style={{ fontSize: 11, fontWeight: 700, background: meta.badge, color: meta.color, padding: '2px 8px', borderRadius: 999 }}>
                        {idx + 1}. {meta.label}
                      </span>
                      <input
                        value={String(d.label || '')}
                        onChange={(e) => updateNodeData(n.id, { label: e.target.value })}
                        style={{ fontWeight: 600 }}
                      />
                    </div>
                    <button type="button" className="btn-danger" onClick={() => deleteNode(n.id)}>
                      Delete
                    </button>
                  </div>
                  <div style={{ fontSize: 12, color: '#475569' }}>{summarizeNodeData(d)}</div>
                </div>
              );
            })}
          </div>
        )}

        {/* Right-Hand Node Inspector */}
        {selectedNode && viewMode === 'canvas' && (
          <div className="card" style={{ display: 'grid', gap: 10, alignContent: 'start' }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
              <strong style={{ fontSize: 14 }}>Node Inspector</strong>
              <button type="button" onClick={() => setSelectedNodeId(null)} style={{ padding: '3px 8px', fontSize: 12 }}>
                Close
              </button>
            </div>

            <label style={{ fontSize: 12, fontWeight: 600 }}>Node Label</label>
            <input
              value={String(selectedNode.data?.label || '')}
              onChange={(e) => updateNodeData(selectedNode.id, { label: e.target.value })}
            />

            <label style={{ fontSize: 12, fontWeight: 600 }}>Node Type</label>
            <select
              value={String(selectedNode.data?.nodeType || 'ai_reply')}
              onChange={(e) => updateNodeData(selectedNode.id, { nodeType: e.target.value })}
            >
              {(Object.keys(NODE_META) as FlowNodeType[]).map((nt) => (
                <option key={nt} value={nt}>{NODE_META[nt].label}</option>
              ))}
            </select>

            {String(selectedNode.data?.nodeType) === 'trigger' && (
              <>
                <label style={{ fontSize: 12, fontWeight: 600 }}>Trigger Event</label>
                <select
                  value={String(selectedNode.data?.triggerEvent || 'inbound_message')}
                  onChange={(e) => updateNodeData(selectedNode.id, { triggerEvent: e.target.value })}
                >
                  <option value="inbound_message">Inbound Customer Message</option>
                  <option value="lead_created">New Lead Captured</option>
                  <option value="webhook_event">External Webhook Event</option>
                </select>
              </>
            )}

            {(String(selectedNode.data?.nodeType) === 'ai_reply' ||
              String(selectedNode.data?.nodeType) === 'ask_input') && (
              <>
                <label style={{ fontSize: 12, fontWeight: 600 }}>
                  {String(selectedNode.data?.nodeType) === 'ask_input' ? 'Question to Ask User' : 'AI / RAG System Prompt'}
                </label>
                <textarea
                  rows={3}
                  value={String(selectedNode.data?.prompt || '')}
                  onChange={(e) => updateNodeData(selectedNode.id, { prompt: e.target.value })}
                />
              </>
            )}

            {String(selectedNode.data?.nodeType) === 'ai_reply' && (
              <label style={{ display: 'flex', gap: 8, alignItems: 'center', fontSize: 12 }}>
                <input
                  type="checkbox"
                  checked={selectedNode.data?.useRag !== false}
                  onChange={(e) => updateNodeData(selectedNode.id, { useRag: e.target.checked })}
                />
                Query Role-Scoped RAG Knowledge Base
              </label>
            )}

            {String(selectedNode.data?.nodeType) === 'ask_input' && (
              <>
                <label style={{ fontSize: 12, fontWeight: 600 }}>Save Answer to Variable</label>
                <input
                  value={String(selectedNode.data?.varKey || '')}
                  onChange={(e) => updateNodeData(selectedNode.id, { varKey: e.target.value })}
                  placeholder="e.g. budget, pickup_city"
                />
              </>
            )}

            {String(selectedNode.data?.nodeType) === 'condition' && (
              <>
                <label style={{ fontSize: 12, fontWeight: 600 }}>State Variable (e.g. amount, step_1_out.status)</label>
                <input
                  value={String(selectedNode.data?.variable || '')}
                  onChange={(e) => {
                    const v = e.target.value;
                    const op = String(selectedNode.data?.operator || 'equals');
                    const val = String(selectedNode.data?.value ?? '');
                    updateNodeData(selectedNode.id, { variable: v, conditionExpr: `${v} ${op} ${val}` });
                  }}
                  placeholder="e.g. step_1_out.fare or intent"
                />
                <label style={{ fontSize: 12, fontWeight: 600 }}>Operator</label>
                <select
                  value={String(selectedNode.data?.operator || 'equals')}
                  onChange={(e) => {
                    const op = e.target.value;
                    const v = String(selectedNode.data?.variable || '');
                    const val = String(selectedNode.data?.value ?? '');
                    updateNodeData(selectedNode.id, { operator: op, conditionExpr: `${v} ${op} ${val}` });
                  }}
                >
                  <option value="equals">equals (==)</option>
                  <option value="neq">not equals (!=)</option>
                  <option value="contains">contains</option>
                  <option value="gt">greater than (&gt;)</option>
                  <option value="gte">greater or equal (&gt;=)</option>
                  <option value="lt">less than (&lt;)</option>
                  <option value="lte">less or equal (&lt;=)</option>
                  <option value="in">in comma-list</option>
                  <option value="not_empty">is not empty</option>
                </select>
                <label style={{ fontSize: 12, fontWeight: 600 }}>Expected Value</label>
                <input
                  value={String(selectedNode.data?.value ?? '')}
                  onChange={(e) => {
                    const val = e.target.value;
                    const v = String(selectedNode.data?.variable || '');
                    const op = String(selectedNode.data?.operator || 'equals');
                    updateNodeData(selectedNode.id, { value: val, conditionExpr: `${v} ${op} ${val}` });
                  }}
                  placeholder="e.g. 25000 or book"
                />
              </>
            )}

            {String(selectedNode.data?.nodeType) === 'call_tool' && (
              <>
                <label style={{ fontSize: 12, fontWeight: 600 }}>Connected Business API / Plugin</label>
                <select
                  value={String(selectedNode.data?.toolName || '')}
                  onChange={(e) => updateNodeData(selectedNode.id, { toolName: e.target.value })}
                >
                  <option value="">-- Select Connected Tool --</option>
                  {tools.map((t) => (
                    <option key={t.id} value={t.name}>
                      {t.name} ({t.audience_role || 'all'})
                    </option>
                  ))}
                </select>
              </>
            )}

            {String(selectedNode.data?.nodeType) === 'approval_action' && (
              <>
                <label style={{ fontSize: 12, fontWeight: 600 }}>Action Type</label>
                <select
                  value={String(selectedNode.data?.actionType || 'send_email')}
                  onChange={(e) => updateNodeData(selectedNode.id, { actionType: e.target.value })}
                >
                  <option value="send_email">Send Email / Quotation</option>
                  <option value="send_whatsapp">Send WhatsApp Follow-Up</option>
                  <option value="create_payment_link">Generate Payment Link</option>
                  <option value="human_approval">Request Human Approval</option>
                </select>
              </>
            )}

            <div style={{ display: 'flex', gap: 8, marginTop: 6 }}>
              <button type="button" className="btn-danger" style={{ flex: 1 }} onClick={() => deleteNode(selectedNode.id)}>
                Delete Node
              </button>
            </div>
          </div>
        )}
      </div>

      {/* Live Validation Bar */}
      <div
        className="card"
        style={{
          padding: '10px 14px',
          background: validationIssues.length === 0 ? '#f0fdf4' : '#fffbeb',
          borderColor: validationIssues.length === 0 ? '#bbf7d0' : '#fde68a',
          display: 'flex',
          gap: 10,
          flexWrap: 'wrap',
          alignItems: 'center',
        }}
      >
        <strong style={{ fontSize: 12, color: validationIssues.length === 0 ? '#15803d' : '#b45309' }}>
          {validationIssues.length === 0
            ? '✓ Flow Validated — Ready to Save & Run'
            : `⚠ ${validationIssues.length} Validation Check(s):`}
        </strong>
        {validationIssues.map((iss, idx) => (
          <button
            key={idx}
            type="button"
            onClick={() => {
              if (iss.nodeId) setSelectedNodeId(iss.nodeId);
            }}
            style={{
              fontSize: 11.5,
              padding: '3px 9px',
              background: '#ffffff',
              border: '1px solid #fcd34d',
              color: '#92400e',
            }}
          >
            {iss.message}
          </button>
        ))}
      </div>
    </div>
  );
}
