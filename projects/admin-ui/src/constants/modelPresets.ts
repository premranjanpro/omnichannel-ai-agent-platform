export interface ModelProviderPreset {
  baseUrl: string;
  models: string[];
  label: string;
}

export const MODEL_PROVIDER_PRESETS: Record<string, ModelProviderPreset> = {
  groq: {
    label: 'Groq Cloud (Ultra-Fast)',
    baseUrl: 'https://api.groq.com/openai/v1',
    models: ['llama-3.3-70b-versatile', 'llama-3.1-8b-instant', 'mixtral-8x7b-32768', 'gemma2-9b-it', 'deepseek-r1-distill-llama-70b'],
  },
  openai: {
    label: 'OpenAI',
    baseUrl: 'https://api.openai.com/v1',
    models: ['gpt-4o', 'gpt-4o-mini', 'o3-mini', 'gpt-4.1'],
  },
  gemini: {
    label: 'Google Gemini',
    baseUrl: 'https://generativelanguage.googleapis.com/v1beta/openai',
    models: ['gemini-2.5-flash', 'gemini-2.5-pro', 'gemini-2.0-flash'],
  },
  anthropic: {
    label: 'Anthropic Claude',
    baseUrl: 'https://api.anthropic.com/v1',
    models: ['claude-3-7-sonnet-latest', 'claude-3-5-haiku-latest'],
  },
  openrouter: {
    label: 'OpenRouter',
    baseUrl: 'https://openrouter.ai/api/v1',
    models: ['openai/gpt-4o', 'anthropic/claude-3.7-sonnet', 'meta-llama/llama-3.3-70b-instruct'],
  },
  ollama: {
    label: 'Local Ollama',
    baseUrl: 'http://localhost:11434/v1',
    models: ['qwen2.5:14b', 'llama3.1:8b', 'mistral'],
  },
  vllm: {
    label: 'Local vLLM',
    baseUrl: 'http://localhost:8001/v1',
    models: ['meta-llama/Meta-Llama-3.1-8B-Instruct'],
  },
  mock: {
    label: 'Mock (Offline)',
    baseUrl: '',
    models: ['mock-gpt-4o'],
  },
};

