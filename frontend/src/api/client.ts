import type {
  AuthSession,
  GeoBatchItem,
  GeoObservationItem,
  GeoProject,
  GeoQuestionItem,
  KnowledgeListResponse,
  KnowledgeSourceItem,
  KnowledgeVersionItem,
  MachineReadableExportResponse,
  MemberItem,
  MonitorSummaryResponse,
  ReportSummaryResponse,
  WorkflowDraftItem,
  WorkflowStatusResponse,
  WorkflowTaskItem,
} from './types';

const TOKEN_KEY = 'zhimei_geo_access_token';

export function getStoredToken(): string | null {
  return sessionStorage.getItem(TOKEN_KEY);
}

export function setStoredToken(token: string | null): void {
  if (token) {
    sessionStorage.setItem(TOKEN_KEY, token);
  } else {
    sessionStorage.removeItem(TOKEN_KEY);
  }
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const token = getStoredToken();
  const headers = new Headers(init.headers);
  if (!headers.has('Content-Type') && init.body) {
    headers.set('Content-Type', 'application/json');
  }
  if (token) {
    headers.set('Authorization', `Bearer ${token}`);
  }
  const response = await fetch(path, { ...init, headers });
  if (!response.ok) {
    let detail = `请求失败 (${response.status})`;
    try {
      const body = await response.json();
      if (body?.detail) detail = String(body.detail);
    } catch {
      // Keep status fallback
    }
    if (response.status === 401) {
      setStoredToken(null);
    }
    throw new Error(detail);
  }
  return (await response.json()) as T;
}

export const api = {
  health: () => request<{ service: string; status: string; stage: string }>('/api/health'),
  login: (email: string, password: string) =>
    request<AuthSession & { access_token: string }>('/api/v1/auth/login', {
      method: 'POST',
      body: JSON.stringify({ email, password }),
    }),
  me: () => request<AuthSession>('/api/v1/auth/me'),
  listMembers: () => request<MemberItem[]>('/api/v1/auth/members'),
  createMember: (payload: {
    email: string;
    full_name: string;
    password: string;
    role: string;
  }) =>
    request<MemberItem>('/api/v1/auth/members', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  updateMemberStatus: (membershipId: string, isActive: boolean) =>
    request<{ membership_id: string; is_active: boolean }>(
      `/api/v1/auth/members/${membershipId}/status`,
      {
        method: 'PATCH',
        body: JSON.stringify({ is_active: isActive }),
      }
    ),
  listProjects: () => request<GeoProject[]>('/api/v1/geo/projects'),
  createProject: (payload: {
    name: string;
    city: string;
    clinic_name: string;
    brand_name: string;
    brand_aliases: string[];
    doctor_names: string[];
    official_domains: string[];
    competitors: string[];
  }) =>
    request<GeoProject>('/api/v1/geo/projects', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  updateProject: (
    projectId: string,
    payload: {
      name?: string;
      city?: string;
      clinic_name?: string;
      brand_name?: string;
      brand_aliases?: string[];
      doctor_names?: string[];
      official_domains?: string[];
      competitors?: string[];
    }
  ) =>
    request<GeoProject>(`/api/v1/geo/projects/${projectId}`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    }),
  listKnowledgeSources: (
    projectId: string,
    params?: { category?: string; status?: string; q?: string }
  ) => {
    const qs = new URLSearchParams();
    if (params?.category) qs.set('category', params.category);
    if (params?.status) qs.set('status', params.status);
    if (params?.q) qs.set('q', params.q);
    const suffix = qs.toString() ? `?${qs.toString()}` : '';
    return request<KnowledgeListResponse>(`/api/v1/kb/projects/${projectId}/sources${suffix}`);
  },
  createKnowledgeSource: (
    projectId: string,
    payload: {
      title: string;
      category: string;
      content_text: string;
      approval_number?: string;
      expires_at?: string | null;
    }
  ) =>
    request<KnowledgeSourceItem>(`/api/v1/kb/projects/${projectId}/sources`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  createKnowledgeVersion: (
    projectId: string,
    sourceId: string,
    payload: {
      title?: string;
      category?: string;
      content_text: string;
      approval_number?: string;
      expires_at?: string | null;
    }
  ) =>
    request<KnowledgeSourceItem>(
      `/api/v1/kb/projects/${projectId}/sources/${sourceId}/versions`,
      {
        method: 'POST',
        body: JSON.stringify(payload),
      }
    ),
  listKnowledgeVersions: (projectId: string, sourceId: string) =>
    request<KnowledgeVersionItem[]>(
      `/api/v1/kb/projects/${projectId}/sources/${sourceId}/versions`
    ),
  approveKnowledgeSource: (projectId: string, sourceId: string) =>
    request<KnowledgeSourceItem>(
      `/api/v1/kb/projects/${projectId}/sources/${sourceId}/approve`,
      { method: 'POST' }
    ),
  revokeKnowledgeSource: (projectId: string, sourceId: string) =>
    request<KnowledgeSourceItem>(
      `/api/v1/kb/projects/${projectId}/sources/${sourceId}/revoke`,
      { method: 'POST' }
    ),
  archiveKnowledgeSource: (projectId: string, sourceId: string) =>
    request<{ id: string; is_archived: boolean }>(
      `/api/v1/kb/projects/${projectId}/sources/${sourceId}`,
      { method: 'DELETE' }
    ),
  exportKnowledgeMachineReadable: (projectId: string) =>
    request<MachineReadableExportResponse>(
      `/api/v1/kb/projects/${projectId}/exports/machine-readable`
    ),
  monitorSummary: (projectId: string) =>
    request<MonitorSummaryResponse>(`/api/v1/geo/projects/${projectId}/monitor/summary`),
  listQuestions: (projectId: string) =>
    request<GeoQuestionItem[]>(`/api/v1/geo/projects/${projectId}/monitor/questions`),
  createQuestions: (
    projectId: string,
    items: {
      text: string;
      city?: string;
      service_line?: string;
      intent?: string;
      priority?: 'high' | 'medium' | 'low';
      source_type?: 'manual' | 'csv' | 'fanout';
    }[]
  ) =>
    request<GeoQuestionItem[]>(`/api/v1/geo/projects/${projectId}/monitor/questions`, {
      method: 'POST',
      body: JSON.stringify({ items }),
    }),
  fanoutPreview: (projectId: string, payload: { topic: string; city?: string }) =>
    request<
      {
        text: string;
        city: string;
        service_line: string;
        intent: string;
        priority: 'high' | 'medium' | 'low';
        source_type: 'fanout';
      }[]
    >(`/api/v1/geo/projects/${projectId}/monitor/fanout-preview`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  listBatches: (projectId: string) =>
    request<GeoBatchItem[]>(`/api/v1/geo/projects/${projectId}/monitor/batches`),
  runOnlineBatch: (projectId: string, payload: { platforms: string[]; question_ids?: string[] }) =>
    request<{ batch: GeoBatchItem; observations: GeoObservationItem[] }>(
      `/api/v1/geo/projects/${projectId}/monitor/batches/online`,
      { method: 'POST', body: JSON.stringify(payload) }
    ),
  listObservations: (
    projectId: string,
    params?: {
      batch_id?: string;
      platform?: string;
      capture_mode?: string;
      risk_level?: string;
      status?: string;
    }
  ) => {
    const qs = new URLSearchParams();
    if (params?.batch_id) qs.set('batch_id', params.batch_id);
    if (params?.platform) qs.set('platform', params.platform);
    if (params?.capture_mode) qs.set('capture_mode', params.capture_mode);
    if (params?.risk_level) qs.set('risk_level', params.risk_level);
    if (params?.status) qs.set('status', params.status);
    const suffix = qs.toString() ? `?${qs.toString()}` : '';
    return request<GeoObservationItem[]>(
      `/api/v1/geo/projects/${projectId}/monitor/observations${suffix}`
    );
  },
  importManualObservation: (
    projectId: string,
    payload: {
      question_id: string;
      platform: string;
      answer_text: string;
      citation_urls: string[];
    }
  ) =>
    request<GeoObservationItem>(
      `/api/v1/geo/projects/${projectId}/monitor/observations/manual`,
      { method: 'POST', body: JSON.stringify(payload) }
    ),
  retryObservation: (projectId: string, observationId: string) =>
    request<GeoObservationItem>(
      `/api/v1/geo/projects/${projectId}/monitor/observations/${observationId}/retry`,
      { method: 'POST' }
    ),
  workflowStatus: (projectId: string) =>
    request<WorkflowStatusResponse>(`/api/v1/geo/projects/${projectId}/workflow/status`),
  listWorkflowTasks: (projectId: string) =>
    request<WorkflowTaskItem[]>(`/api/v1/geo/projects/${projectId}/workflow/tasks`),
  createWorkflowTask: (
    projectId: string,
    payload: { question_id: string; template_type?: string; channel?: string }
  ) =>
    request<WorkflowTaskItem>(`/api/v1/geo/projects/${projectId}/workflow/tasks`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  runWorkflowTask: (
    projectId: string,
    taskId: string,
    payload: { template_type: string; channel: string }
  ) =>
    request<{ task: WorkflowTaskItem; draft: WorkflowDraftItem }>(
      `/api/v1/geo/projects/${projectId}/workflow/tasks/${taskId}/run`,
      { method: 'POST', body: JSON.stringify(payload) }
    ),
  listWorkflowDrafts: (projectId: string) =>
    request<WorkflowDraftItem[]>(`/api/v1/geo/projects/${projectId}/workflow/drafts`),
  createDraftRevision: (
    projectId: string,
    draftId: string,
    payload: { body_md: string; title?: string; channel?: string }
  ) =>
    request<WorkflowDraftItem>(
      `/api/v1/geo/projects/${projectId}/workflow/drafts/${draftId}/revisions`,
      { method: 'POST', body: JSON.stringify(payload) }
    ),
  approveWorkflowDraft: (projectId: string, draftId: string) =>
    request<WorkflowDraftItem>(
      `/api/v1/geo/projects/${projectId}/workflow/drafts/${draftId}/approve`,
      { method: 'POST' }
    ),
  recordDraftPublication: (
    projectId: string,
    draftId: string,
    payload: { channel: string; published_url: string }
  ) =>
    request<WorkflowDraftItem>(
      `/api/v1/geo/projects/${projectId}/workflow/drafts/${draftId}/publications`,
      { method: 'POST', body: JSON.stringify(payload) }
    ),
  reportSummary: (projectId: string, captureMode?: string) => {
    const suffix = captureMode ? `?capture_mode=${encodeURIComponent(captureMode)}` : '';
    return request<ReportSummaryResponse>(
      `/api/v1/geo/projects/${projectId}/reports/summary${suffix}`
    );
  },
  exportReportMarkdown: (projectId: string, captureMode?: string) => {
    const suffix = captureMode ? `?capture_mode=${encodeURIComponent(captureMode)}` : '';
    return request<{ filename: string; content_md: string }>(
      `/api/v1/geo/projects/${projectId}/reports/export/markdown${suffix}`
    );
  },
};
