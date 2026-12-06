import axios from 'axios';

export interface HealthStatus {
  status: string;
  version: string;
  providers: number;
  models: number;
  tasks_total: number;
}

export interface SystemOverview {
  providers: number;
  models: number;
  tasks: { total: number; completed: number; failed: number; running: number };
  memory_entries: number;
  circuit_breakers: Record<string, string>;
}

export interface ProviderInfo {
  id: string;
  name: string;
  kind: string;
  base_url: string;
  api_key_masked: string;
  enabled: boolean;
  models: number;
}

export interface ModelInfo {
  id: string;
  provider_id: string;
  model_name: string;
  display_name: string;
  capabilities: string[];
  availability: string;
  is_local: boolean;
  params_billions: number | null;
  cost_input_per_1k: number | null;
  cost_output_per_1k: number | null;
}

export interface TaskInfo {
  id: string;
  title: string;
  status: string;
  capability: string;
  created_at: string;
  updated_at: string;
  output: string | null;
  error: string | null;
}

export interface MemoryEntry {
  id: string;
  content: string;
  tags: string[];
  created_at: string;
  expires_at: string | null;
}

export interface SettingsInfo {
  home: string;
  db_path: string;
  log_level: string;
  api_host: string;
  api_port: number;
  default_mode: string;
  max_concurrent_subtasks: number;
  memory_encryption: boolean;
  allow_command_execution: boolean;
}

const api = axios.create({
  baseURL: '/api/v1',
  headers: {
    'Content-Type': 'application/json',
  },
});

export const nexusApi = {
  health: () => api.get<HealthStatus>('/health'),
  systemOverview: () => api.get<SystemOverview>('/system/overview'),
  systemInfo: () => api.get('/system/info'),
  systemMetrics: () => api.get('/system/metrics'),
  listProviders: () => api.get<ProviderInfo[]>('/providers'),
  addProvider: (data: { name: string; kind: string; base_url: string; api_key?: string }) =>
    api.post('/providers', data),
  removeProvider: (id: string) => api.delete(`/providers/${id}`),
  testProvider: (id: string) => api.post(`/providers/${id}/test`),
  discoverModels: (providerId: string) => api.post(`/providers/${providerId}/discover`),
  listModels: () => api.get<ModelInfo[]>('/models'),
  createTask: (data: { title: string; goal: string; capability?: string; mode?: string }) =>
    api.post<TaskInfo>('/tasks', data),
  getTask: (id: string) => api.get<TaskInfo>(`/tasks/${id}`),
  listTasks: () => api.get<TaskInfo[]>('/tasks'),
  cancelTask: (id: string) => api.post(`/tasks/${id}/cancel`),
  listMemory: () => api.get<MemoryEntry[]>('/memory'),
  addMemory: (content: string, tags?: string[]) => api.post('/memory', { content, tags }),
  searchMemory: (query: string) => api.get<MemoryEntry[]>(`/memory/search?q=${encodeURIComponent(query)}`),
  deleteMemory: (id: string) => api.delete(`/memory/${id}`),
  getSettings: () => api.get<SettingsInfo>('/system/settings'),
  listTools: () => api.get('/system/tools'),
  listPlugins: () => api.get('/system/plugins'),
  listAudit: () => api.get('/system/audit'),
};

export default nexusApi;