import type {
  AuthSession,
  GeoBatchItem,
  GeoBatchRetryResponse,
  GeoObservationItem,
  GeoProject,
  GeoQuestionItem,
  GeoScheduleCreatePayload,
  GeoScheduleItem,
  GeoScheduleRunResponse,
  GeoScheduleUpdatePayload,
  KnowledgeListResponse,
  KnowledgeSourceItem,
  KnowledgeVersionItem,
  MachineReadableExportResponse,
  MemberItem,
  MonitorSummaryResponse,
  QuestionImportFileResponse,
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
  const isFormData = typeof FormData !== 'undefined' && init.body instanceof FormData;
  if (!headers.has('Content-Type') && init.body && !isFormData) {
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
      if (typeof body?.detail === 'string') {
        detail = body.detail;
      } else if (Array.isArray(body?.detail)) {
        detail = body.detail
          .map((item: { msg?: string; loc?: unknown[] }) =>
            item?.msg ? String(item.msg) : JSON.stringify(item)
          )
          .slice(0, 3)
          .join('；');
      } else if (body?.detail) {
        detail = JSON.stringify(body.detail);
      }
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
  health: () =>
    request<{ service: string; status: string; stage: string; share_preview?: boolean }>(
      '/api/health'
    ),
  shareGuestLogin: () =>
    request<AuthSession & { access_token: string }>('/api/v1/auth/share-guest', {
      method: 'POST',
    }),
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
  importQuestionsFile: (
    projectId: string,
    params: {
      file?: File | null;
      rawText?: string;
      rewriteToGeo?: boolean;
      dryRun?: boolean;
      serviceLines?: string[];
    }
  ) => {
    const form = new FormData();
    if (params.file) form.append('file', params.file);
    if (params.rawText) form.append('raw_text', params.rawText);
    form.append('rewrite_to_geo', String(Boolean(params.rewriteToGeo)));
    form.append('dry_run', String(Boolean(params.dryRun)));
    if (params.serviceLines && params.serviceLines.length > 0) {
      form.append('service_lines', params.serviceLines.join(','));
    }
    return request<QuestionImportFileResponse>(
      `/api/v1/geo/projects/${projectId}/monitor/questions/import-file`,
      {
        method: 'POST',
        body: form,
      }
    );
  },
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
  getBatch: (projectId: string, batchId: string) =>
    request<GeoBatchItem>(`/api/v1/geo/projects/${projectId}/monitor/batches/${batchId}`),
  runOnlineBatch: (projectId: string, payload: { platforms: string[]; question_ids?: string[] }) =>
    request<{ batch: GeoBatchItem; observations: GeoObservationItem[] }>(
      `/api/v1/geo/projects/${projectId}/monitor/batches/online`,
      { method: 'POST', body: JSON.stringify(payload) }
    ),
  runOnlineBatchAsync: (
    projectId: string,
    payload: { platforms: string[]; question_ids?: string[] }
  ) =>
    request<GeoBatchItem>(`/api/v1/geo/projects/${projectId}/monitor/batches/online/async`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  cancelBatch: (projectId: string, batchId: string) =>
    request<GeoBatchItem>(
      `/api/v1/geo/projects/${projectId}/monitor/batches/${batchId}/cancel`,
      { method: 'POST' }
    ),
  retryBatchFailed: (projectId: string, batchId: string) =>
    request<GeoBatchRetryResponse>(
      `/api/v1/geo/projects/${projectId}/monitor/batches/${batchId}/retry-failed`,
      { method: 'POST' }
    ),
  listSchedules: (projectId: string) =>
    request<GeoScheduleItem[]>(`/api/v1/geo/projects/${projectId}/monitor/schedules`),
  createSchedule: (projectId: string, payload: GeoScheduleCreatePayload) =>
    request<GeoScheduleItem>(`/api/v1/geo/projects/${projectId}/monitor/schedules`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  updateSchedule: (projectId: string, scheduleId: string, payload: GeoScheduleUpdatePayload) =>
    request<GeoScheduleItem>(
      `/api/v1/geo/projects/${projectId}/monitor/schedules/${scheduleId}`,
      { method: 'PATCH', body: JSON.stringify(payload) }
    ),
  deleteSchedule: (projectId: string, scheduleId: string) =>
    request<{ id: string; is_archived: boolean }>(
      `/api/v1/geo/projects/${projectId}/monitor/schedules/${scheduleId}`,
      { method: 'DELETE' }
    ),
  runScheduleNow: (projectId: string, scheduleId: string) =>
    request<GeoScheduleRunResponse>(
      `/api/v1/geo/projects/${projectId}/monitor/schedules/${scheduleId}/run-now`,
      { method: 'POST' }
    ),
  listScheduleBatches: (projectId: string, scheduleId: string, limit = 20) =>
    request<GeoBatchItem[]>(
      `/api/v1/geo/projects/${projectId}/monitor/schedules/${scheduleId}/batches?limit=${limit}`
    ),
  listObservations: (
    projectId: string,
    params?: {
      batch_id?: string;
      platform?: string;
      capture_mode?: string;
      risk_level?: string;
      status?: string;
      mentioned?: boolean;
    }
  ) => {
    const qs = new URLSearchParams();
    if (params?.batch_id) qs.set('batch_id', params.batch_id);
    if (params?.platform) qs.set('platform', params.platform);
    if (params?.capture_mode) qs.set('capture_mode', params.capture_mode);
    if (params?.risk_level) qs.set('risk_level', params.risk_level);
    if (params?.status) qs.set('status', params.status);
    if (typeof params?.mentioned === 'boolean') qs.set('mentioned', String(params.mentioned));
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
