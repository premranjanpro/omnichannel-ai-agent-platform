import { apiRequest } from './api';

export interface CapabilityGraphResponse {
  connection_id: string;
  capabilities: Record<string, Array<{ name: string; http_method: string; path: string }>>;
  capability_counts: Record<string, number>;
  dependencies: Array<{ source_tool: string; target_tool: string; field_mappings: Record<string, string> }>;
  recommended_tool_names: string[];
}

export interface PlaygroundVerifyResponse {
  agent_id: string;
  ready_to_publish: boolean;
  total_cases: number;
  passed_cases: number;
  results: Array<{
    case: number;
    prompt: string;
    reply: string;
    tools_called: Array<{ tool_name?: string; status?: string }>;
    rag_citations: Array<{ filename: string; page_number: number }>;
    rag_confidence: number;
    low_confidence: boolean;
    passed: boolean;
  }>;
}

export interface OnboardingPipelineResponse {
  status: string;
  agent_id: string;
  knowledge_base_id: string;
  published: boolean;
  bound_tools: string[];
  capability_counts: Record<string, number>;
  verification_reply: string;
  steps: Array<{ step: string; status: string; [k: string]: unknown }>;
}

export function fetchConnectionCapabilities(connectionId: string, token: string): Promise<CapabilityGraphResponse> {
  return apiRequest<CapabilityGraphResponse>(`/api/v1/tools/connections/${connectionId}/capabilities`, {}, token);
}

export function applyConnectionOpenApi(
  connectionId: string,
  payload: { spec_url?: string; spec_raw?: string },
  token: string
): Promise<Record<string, unknown>> {
  return apiRequest<Record<string, unknown>>(
    `/api/v1/tools/connections/${connectionId}/apply-openapi`,
    { method: 'POST', body: JSON.stringify(payload) },
    token
  );
}

export function runAgentPlaygroundVerify(
  agentId: string,
  prompts: string[],
  token: string
): Promise<PlaygroundVerifyResponse> {
  return apiRequest<PlaygroundVerifyResponse>(
    `/api/v1/agents/${agentId}/playground-verify`,
    { method: 'POST', body: JSON.stringify({ prompts }) },
    token
  );
}

export function runTenantOnboardingPipeline(
  payload: { template_key: string; rag_text?: string; test_prompt?: string; auto_publish?: boolean },
  token: string
): Promise<OnboardingPipelineResponse> {
  return apiRequest<OnboardingPipelineResponse>(
    '/api/v1/tenants/me/onboarding-pipeline',
    { method: 'POST', body: JSON.stringify(payload) },
    token
  );
}
