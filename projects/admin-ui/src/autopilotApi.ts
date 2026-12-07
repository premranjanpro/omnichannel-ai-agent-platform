import { apiRequest } from './api';

export interface CapabilityMatrixItem {
  capability_key: string;
  title: string;
  mode: 'live_api' | 'knowledge_only' | 'owner_manual' | 'unavailable';
  backing: string[];
  missing: string[];
  confidence: number;
}

export interface SetupActionItem {
  id: string;
  key: string;
  type: string;
  title: string;
  why?: string;
  risk: 'safe' | 'review' | 'needs_secret' | 'blocked';
  effect_class?: string;
  reversibility: 'reversible' | 'compensatable' | 'irreversible';
  status: string;
  depends_on: string[];
  diff?: Record<string, unknown>;
}

export interface SetupQuestionItem {
  id: string;
  plan_id?: string;
  key: string;
  kind: 'choice' | 'text' | 'secret' | 'file' | 'confirm';
  text: string;
  options?: string[] | null;
  priority?: number;
}

export interface AutopilotHomeResponse {
  settings: {
    automation_level: 'manual' | 'copilot' | 'autopilot';
    ui_mode: 'simple' | 'advanced';
    autopilot_budget_inr: number;
  };
  latest_plan_id?: string | null;
  active_model?: {
    display_name: string;
    provider: string;
    model_id: string;
    scope: string;
  } | null;
  agents?: Array<{
    id: string;
    name: string;
    slug: string;
    public_slug: string;
    is_public: boolean;
    llm_provider: string;
    llm_model: string;
  }>;
  ai_did: Array<{
    id: string;
    key: string;
    title: string;
    reversibility: string;
    applied_at: string | null;
  }>;
  needs_attention: {
    questions: SetupQuestionItem[];
    incidents: Array<{ id: string; source: string; title: string; severity: string }>;
  };
  capability_summary: {
    live_api: number;
    knowledge_only: number;
    unavailable: number;
  };
}

export interface BlueprintCreateResponse {
  blueprint_id: string;
  version: number;
  blueprint: Record<string, unknown>;
  capability_matrix: CapabilityMatrixItem[];
  plan_id: string;
  plan_version: number;
  actions: SetupActionItem[];
  questions: SetupQuestionItem[];
}

export interface PlanPreviewResponse {
  plan_id: string;
  version: number;
  status: string;
  mode: string;
  revision: number;
  actions: SetupActionItem[];
}

export async function getAutopilotHome(token: string): Promise<AutopilotHomeResponse> {
  return apiRequest<AutopilotHomeResponse>('/api/v1/autopilot/home', {}, token);
}

export async function getCapabilityMatrix(token: string): Promise<CapabilityMatrixItem[]> {
  return apiRequest<CapabilityMatrixItem[]>('/api/v1/autopilot/capabilities', {}, token);
}

export async function createAutopilotBlueprint(
  body: {
    text: string;
    website_text?: string;
    doc_texts?: Array<{ title: string; text: string }>;
    swagger_spec?: Record<string, unknown>;
    swagger_url?: string;
    api_name?: string;
    api_base_url?: string;
    auth_type?: string;
    allow_private_network?: boolean;
  },
  token: string,
): Promise<BlueprintCreateResponse> {
  return apiRequest<BlueprintCreateResponse>(
    '/api/v1/autopilot/blueprint',
    { method: 'POST', body: JSON.stringify(body) },
    token,
  );
}

export async function getPlanPreview(planId: string, token: string): Promise<PlanPreviewResponse> {
  return apiRequest<PlanPreviewResponse>(`/api/v1/autopilot/plans/${planId}`, {}, token);
}

export async function applySetupPlan(
  planId: string,
  body: { action_keys?: string[]; approve_risky?: boolean },
  token: string,
): Promise<{ plan_id: string; status: string; revision: number; actions: Array<{ key: string; status: string }> }> {
  return apiRequest(
    `/api/v1/autopilot/plans/${planId}/apply`,
    { method: 'POST', body: JSON.stringify(body) },
    token,
  );
}

export async function resumeSetupPlan(
  planId: string,
  body: { approve_risky?: boolean },
  token: string,
): Promise<{ plan_id: string; status: string; revision: number; actions: Array<{ key: string; status: string }> }> {
  return apiRequest(
    `/api/v1/autopilot/plans/${planId}/resume`,
    { method: 'POST', body: JSON.stringify(body) },
    token,
  );
}

export async function rollbackSetupPlan(
  planId: string,
  token: string,
): Promise<{ plan_id: string; status: string; undone: string[]; non_reversible: string[] }> {
  return apiRequest(`/api/v1/autopilot/plans/${planId}/rollback`, { method: 'POST' }, token);
}

export async function undoSetupAction(
  actionId: string,
  token: string,
): Promise<{ action_id: string; key: string; status: string }> {
  return apiRequest(`/api/v1/autopilot/actions/${actionId}/undo`, { method: 'POST' }, token);
}

export async function answerSetupQuestion(
  questionId: string,
  answer: unknown,
  token: string,
): Promise<{ id: string; key: string; status: string }> {
  return apiRequest(
    `/api/v1/autopilot/questions/${questionId}/answer`,
    { method: 'POST', body: JSON.stringify({ answer }) },
    token,
  );
}

export async function updateAutopilotSettings(
  body: { automation_level?: 'manual' | 'copilot' | 'autopilot'; ui_mode?: 'simple' | 'advanced'; autopilot_budget_inr?: number },
  token: string,
): Promise<AutopilotHomeResponse['settings']> {
  return apiRequest(
    '/api/v1/autopilot/settings',
    { method: 'PATCH', body: JSON.stringify(body) },
    token,
  );
}

export async function runAutopilotSimulation(
  agentId: string,
  token: string,
): Promise<{ agent_id: string; pass_rate: number; passed: boolean; honesty_failures: number; total_cases: number }> {
  return apiRequest(
    '/api/v1/autopilot/simulations',
    { method: 'POST', body: JSON.stringify({ agent_id: agentId }) },
    token,
  );
}

export async function goLiveAutopilotAgent(
  agentId: string,
  token: string,
): Promise<{ agent_id: string; slug: string; public_slug: string; is_public: boolean; public_chat_path: string }> {
  return apiRequest(`/api/v1/autopilot/agents/${agentId}/go-live`, { method: 'POST' }, token);
}
