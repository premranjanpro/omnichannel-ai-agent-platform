import { useCallback, useState } from 'react';
import {
  Background,
  Controls,
  Edge,
  Node,
  addEdge,
  useEdgesState,
  useNodesState,
  Connection,
} from '@xyflow/react';
import { ReactFlow } from '@xyflow/react';
import { apiRequest } from './api';

interface FlowBuilderProps {
  token: string;
  agentId: string;
}

const INITIAL_NODES: Node[] = [
  {
    id: 'n1',
    type: 'input',
    position: { x: 80, y: 80 },
    data: { label: 'Trigger: Inbound Message', nodeType: 'trigger' },
  },
  {
    id: 'n2',
    position: { x: 340, y: 80 },
    data: { label: 'AI / RAG Reply', nodeType: 'ai_reply', prompt: 'Help the user politely.' },
  },
];

const INITIAL_EDGES: Edge[] = [{ id: 'e1-2', source: 'n1', target: 'n2' }];

const BLOCK_PRESETS = [
  { type: 'ai_reply', title: '+ AI / RAG Reply' },
  { type: 'ask_input', title: '+ Ask Input' },
  { type: 'condition', title: '+ Condition' },
  { type: 'call_tool', title: '+ Call API / Plugin' },
  { type: 'approval_action', title: '+ Human Approval / Email' },
];

export default function FlowBuilder({ token, agentId }: FlowBuilderProps) {
  const [flowName, setFlowName] = useState('Customer Support Flow');
  const [nodes, setNodes, onNodesChange] = useNodesState(INITIAL_NODES);
  const [edges, setEdges, onEdgesChange] = useEdgesState(INITIAL_EDGES);
  const [runResult, setRunResult] = useState<string>('');
  const [statusMsg, setStatusMsg] = useState<string>('');

  const onConnect = useCallback(
    (params: Connection) => setEdges((eds) => addEdge(params, eds)),
    [setEdges]
  );

  function addBlock(blockType: string, title: string) {
    const id = `n${nodes.length + 1}_${Date.now().toString().slice(-3)}`;
    const newNode: Node = {
      id,
      position: { x: 120 + (nodes.length % 3) * 230, y: 180 + Math.floor(nodes.length / 3) * 110 },
      data: {
        label: title.replace('+ ', ''),
        nodeType: blockType,
        prompt: blockType === 'ai_reply' ? 'Answer using attached knowledge base.' : undefined,
      },
    };
    setNodes((nds) => [...nds, newNode]);
  }

  async function saveAndRunFlow() {
    if (!agentId) {
      setStatusMsg('Select or create an Agent first.');
      return;
    }
    setStatusMsg('Saving & running flow...');
    try {
      const payloadNodes = nodes.map((n) => ({
        id: n.id,
        type: String(n.data.nodeType || 'ai_reply'),
        data: n.data,
      }));
      const payloadEdges = edges.map((e) => ({
        id: e.id,
        source: e.source,
        target: e.target,
        label: typeof e.label === 'string' ? e.label : undefined,
      }));
      const saved = await apiRequest<{ id: string }>(
        '/api/v1/flows',
        {
          method: 'POST',
          body: JSON.stringify({
            agent_id: agentId,
            name: flowName,
            nodes: payloadNodes,
            edges: payloadEdges,
          }),
        },
        token
      );
      const run = await apiRequest<Record<string, unknown>>(
        `/api/v1/flows/${saved.id}/run`,
        { method: 'POST', body: JSON.stringify({ initial_state: { message: 'Test run' } }) },
        token
      );
      setStatusMsg(`Flow saved & executed (${String(run.status)})`);
      setRunResult(JSON.stringify(run, null, 2));
    } catch (err) {
      setStatusMsg(`Error: ${(err as Error).message}`);
    }
  }

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
      <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'center' }}>
        <input
          value={flowName}
          onChange={(e) => setFlowName(e.target.value)}
          placeholder="Flow name"
          style={{ padding: '7px 10px', borderRadius: 6, border: '1px solid #d1d5db' }}
        />
        {BLOCK_PRESETS.map((b) => (
          <button
            key={b.type}
            onClick={() => addBlock(b.type, b.title)}
            style={{ padding: '7px 10px', borderRadius: 6, border: '1px solid #c7d2fe', background: '#eef2ff', color: '#3730a3', cursor: 'pointer', fontWeight: 600 }}
          >
            {b.title}
          </button>
        ))}
        <button
          onClick={saveAndRunFlow}
          style={{ marginLeft: 'auto', padding: '8px 14px', borderRadius: 6, border: 'none', background: '#4f46e5', color: '#fff', fontWeight: 600, cursor: 'pointer' }}
        >
          Save &amp; Test Run
        </button>
      </div>
      {statusMsg && <div style={{ fontSize: 13, color: '#4f46e5', fontWeight: 600 }}>{statusMsg}</div>}
      <div style={{ height: 420, border: '1px solid #e5e7eb', borderRadius: 10 }}>
        <ReactFlow
          nodes={nodes}
          edges={edges}
          onNodesChange={onNodesChange}
          onEdgesChange={onEdgesChange}
          onConnect={onConnect}
          fitView
        >
          <Background />
          <Controls />
        </ReactFlow>
      </div>
      {runResult && (
        <pre style={{ background: '#f8fafc', padding: 12, borderRadius: 8, border: '1px solid #e2e8f0', fontSize: 12, overflowX: 'auto' }}>
          {runResult}
        </pre>
      )}
    </div>
  );
}
