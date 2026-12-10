import type {
  AgentsOverview,
  AnalysisRunSummary,
  AuthSession,
  ComplianceScanResult,
  DisambiguationRulesPayload,
  DisambiguationRulesResponse,
  EstimateCostResponse,
  EvidenceMatrixResponse,
  GatewayOverview,
  GroundingPreview,
  GeoBatchItem,
  GeoBatchRetryResponse,
  GeoObservationItem,
  GeoProject,
  GeoQuestionItem,
  GeoQuestionRowItem,
  GeoScheduleCreatePayload,
  GeoScheduleItem,
  GeoScheduleRunResponse,
  GeoScheduleUpdatePayload,
  IntakeCommitResponse,
  IntakePreviewResponse,
  KnowledgeExpiryCheckResponse,
  KnowledgeImportFileResponse,
  KnowledgeListResponse,
  KnowledgeMisstatementResponse,
  KnowledgeSourceItem,
  KnowledgeVersionItem,
  MachineReadableExportResponse,
  MemberItem,
  MonitorOverviewResponse,
  MonitorSummaryResponse,
  ObservationAnalysisItem,
  ObservationsPagedResponse,
  PublicationRefItem,
  PublishCampaignComparisonResponse,
  PublishCampaignCreatePayload,
  PublishCampaignItem,
  PublishCampaignReprobeResponse,
  QuestionActivePoolType,
  QuestionClusterDetailResponse,
  QuestionFacetsResponse,
  QuestionHistoryResponse,
  QuestionImportFileResponse,
  QuestionPagedResponse,
  QuestionPoolType,
  QuestionQueryType,
  ReanalyzeRequest,
  ReanalyzeResponse,
  ReportSummaryResponse,
  ScheduleDashboardResponse,
  SiteAuditItem,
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
    request<{
      service: string;
      status: string;
      stage: string;
      share_preview?: boolean;
      dev_auto_login?: boolean;
      db_mode?: string;
      db_fallback_reason?: string | null;
    }>('/api/health'),
  shareGuestLogin: () =>
    request<AuthSession & { access_token: string }>('/api/v1/auth/share-guest', {
      method: 'POST',
    }),
  devAutoLogin: () =>
    request<AuthSession & { access_token: string }>('/api/v1/auth/dev-session', {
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
    params?: { category?: string; status?: string; expiry_status?: string; q?: string }
  ) => {
    const qs = new URLSearchParams();
    if (params?.category) qs.set('category', params.category);
    if (params?.status) qs.set('status', params.status);
    if (params?.expiry_status) qs.set('expiry_status', params.expiry_status);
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
  importKnowledgeFile: (
    projectId: string,
    params: {
      file?: File | null;
      rawText?: string;
      dryRun: boolean;
      selectedIndices?: number[];
    }
  ) => {
    const form = new FormData();
    if (params.file) form.append('file', params.file);
    if (params.rawText) form.append('raw_text', params.rawText);
    form.append('dry_run', String(params.dryRun));
    if (params.selectedIndices && params.selectedIndices.length > 0) {
      form.append('selected_indices', params.selectedIndices.join(','));
    }
    return request<KnowledgeImportFileResponse>(
      `/api/v1/kb/projects/${projectId}/sources/import-file`,
      { method: 'POST', body: form }
    );
  },
  listKnowledgeMisstatements: (projectId: string, sourceId: string, limit = 50) =>
    request<KnowledgeMisstatementResponse>(
      `/api/v1/kb/projects/${projectId}/sources/${sourceId}/misstatements?limit=${limit}`
    ),
  runKnowledgeExpiryCheck: (projectId: string, force = false) =>
    request<KnowledgeExpiryCheckResponse>(
      `/api/v1/kb/projects/${projectId}/expiry-check?force=${force ? 'true' : 'false'}`,
      { method: 'POST' }
    ),
  monitorSummary: (projectId: string) =>
    request<MonitorSummaryResponse>(`/api/v1/geo/projects/${projectId}/monitor/summary`),
  getMonitorOverview: (
    projectId: string,
    params?: {
      days?: 7 | 30 | 90;
      service_line?: string;
      intent?: string;
      platform?: string;
      pool?: string;
      analysis_version?: string;
      reanalyze_run_id?: string;
    }
  ) => {
    const qs = new URLSearchParams();
    if (params?.days) qs.set('days', String(params.days));
    if (params?.service_line) qs.set('service_line', params.service_line);
    if (params?.intent) qs.set('intent', params.intent);
    if (params?.platform) qs.set('platform', params.platform);
    if (params?.pool) qs.set('pool', params.pool);
    if (params?.analysis_version) qs.set('analysis_version', params.analysis_version);
    if (params?.reanalyze_run_id) qs.set('reanalyze_run_id', params.reanalyze_run_id);
    const suffix = qs.toString() ? `?${qs.toString()}` : '';
    return request<MonitorOverviewResponse>(
      `/api/v1/geo/projects/${projectId}/monitor/overview${suffix}`
    );
  },
  getDisambiguationRules: (projectId: string) =>
    request<DisambiguationRulesResponse>(
      `/api/v1/geo/projects/${projectId}/monitor/disambiguation-rules`
    ),
  updateDisambiguationRules: (projectId: string, payload: DisambiguationRulesPayload) =>
    request<DisambiguationRulesResponse>(
      `/api/v1/geo/projects/${projectId}/monitor/disambiguation-rules`,
      { method: 'PUT', body: JSON.stringify(payload) }
    ),
  reanalyzeObservations: (projectId: string, payload: ReanalyzeRequest) =>
    request<ReanalyzeResponse>(`/api/v1/geo/projects/${projectId}/monitor/reanalyze`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  listAnalysisRuns: (projectId: string, limit = 20) =>
    request<AnalysisRunSummary[]>(
      `/api/v1/geo/projects/${projectId}/monitor/analyses/runs?limit=${limit}`
    ),
  listObservationAnalyses: (
    projectId: string,
    params?: {
      reanalyze_run_id?: string;
      analysis_version?: string;
      mention_status?: string;
      human_review_status?: string;
      risk_level?: string;
      limit?: number;
    }
  ) => {
    const qs = new URLSearchParams();
    if (params?.reanalyze_run_id) qs.set('reanalyze_run_id', params.reanalyze_run_id);
    if (params?.analysis_version) qs.set('analysis_version', params.analysis_version);
    if (params?.mention_status) qs.set('mention_status', params.mention_status);
    if (params?.human_review_status) qs.set('human_review_status', params.human_review_status);
    if (params?.risk_level) qs.set('risk_level', params.risk_level);
    if (params?.limit) qs.set('limit', String(params.limit));
    const suffix = qs.toString() ? `?${qs.toString()}` : '';
    return request<ObservationAnalysisItem[]>(
      `/api/v1/geo/projects/${projectId}/monitor/analyses${suffix}`
    );
  },
  reviewObservationAnalysis: (
    projectId: string,
    analysisId: string,
    payload: {
      decision: 'confirmed_match' | 'confirmed_false_positive' | 'confirmed_p0' | 'dismissed_p0';
      note?: string;
    }
  ) =>
    request<ObservationAnalysisItem>(
      `/api/v1/geo/projects/${projectId}/monitor/analyses/${analysisId}/review`,
      { method: 'PATCH', body: JSON.stringify(payload) }
    ),
  listPublishLoopPublications: (projectId: string) =>
    request<PublicationRefItem[]>(
      `/api/v1/geo/projects/${projectId}/monitor/publish-loops/publications`
    ),
  listPublishLoops: (projectId: string) =>
    request<PublishCampaignItem[]>(`/api/v1/geo/projects/${projectId}/monitor/publish-loops`),
  createPublishLoop: (projectId: string, payload: PublishCampaignCreatePayload) =>
    request<PublishCampaignItem>(`/api/v1/geo/projects/${projectId}/monitor/publish-loops`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  auditPublishLoop: (projectId: string, loopId: string) =>
    request<SiteAuditItem>(
      `/api/v1/geo/projects/${projectId}/monitor/publish-loops/${loopId}/audit`,
      { method: 'POST' }
    ),
  reprobePublishLoop: (projectId: string, loopId: string) =>
    request<PublishCampaignReprobeResponse>(
      `/api/v1/geo/projects/${projectId}/monitor/publish-loops/${loopId}/reprobe`,
      { method: 'POST' }
    ),
  getPublishLoopComparison: (projectId: string, loopId: string, reprobeBatchId?: string) => {
    const suffix = reprobeBatchId
      ? `?reprobe_batch_id=${encodeURIComponent(reprobeBatchId)}`
      : '';
    return request<PublishCampaignComparisonResponse>(
      `/api/v1/geo/projects/${projectId}/monitor/publish-loops/${loopId}/comparison${suffix}`
    );
  },
  listQuestions: (projectId: string) =>
    request<GeoQuestionItem[]>(`/api/v1/geo/projects/${projectId}/monitor/questions`),
  getQuestionFacets: (projectId: string) =>
    request<QuestionFacetsResponse>(`/api/v1/geo/projects/${projectId}/monitor/questions/facets`),
  listQuestionsPaged: (
    projectId: string,
    params?: {
      pool?: string;
      service_line?: string;
      intent?: string;
      query_type?: string;
      source_batch?: string;
      priority?: string;
      health_filter?: string;
      obs_status?: string;
      q?: string;
      only_canonical?: boolean;
      recent_days?: number;
      sort?: string;
      page?: number;
      page_size?: number;
    }
  ) => {
    const qs = new URLSearchParams();
    if (params?.pool) qs.set('pool', params.pool);
    if (params?.service_line) qs.set('service_line', params.service_line);
    if (params?.intent) qs.set('intent', params.intent);
    if (params?.query_type) qs.set('query_type', params.query_type);
    if (params?.source_batch) qs.set('source_batch', params.source_batch);
    if (params?.priority) qs.set('priority', params.priority);
    if (params?.health_filter) qs.set('health_filter', params.health_filter);
    if (params?.obs_status) qs.set('obs_status', params.obs_status);
    if (params?.q) qs.set('q', params.q);
    if (typeof params?.only_canonical === 'boolean') {
      qs.set('only_canonical', String(params.only_canonical));
    }
    if (params?.recent_days) qs.set('recent_days', String(params.recent_days));
    if (params?.sort) qs.set('sort', params.sort);
    if (params?.page) qs.set('page', String(params.page));
    if (params?.page_size) qs.set('page_size', String(params.page_size));
    const suffix = qs.toString() ? `?${qs.toString()}` : '';
    return request<QuestionPagedResponse>(
      `/api/v1/geo/projects/${projectId}/monitor/questions/paged${suffix}`
    );
  },
  getQuestionDetail: (projectId: string, questionId: string) =>
    request<QuestionClusterDetailResponse>(
      `/api/v1/geo/projects/${projectId}/monitor/questions/${questionId}`
    ),
  updateQuestion: (
    projectId: string,
    questionId: string,
    payload: {
      text?: string;
      city?: string;
      service_line?: string;
      intent?: string;
      priority?: 'high' | 'medium' | 'low';
      pool?: QuestionPoolType;
      query_type?: QuestionQueryType;
      source_batch?: string;
    }
  ) =>
    request<GeoQuestionRowItem>(
      `/api/v1/geo/projects/${projectId}/monitor/questions/${questionId}`,
      { method: 'PATCH', body: JSON.stringify(payload) }
    ),
  forkQuestion: (
    projectId: string,
    questionId: string,
    payload: {
      text: string;
      service_line?: string;
      intent?: string;
      priority?: 'high' | 'medium' | 'low';
      pool?: QuestionActivePoolType;
      source_batch?: string;
      archive_original?: boolean;
    }
  ) =>
    request<GeoQuestionRowItem>(
      `/api/v1/geo/projects/${projectId}/monitor/questions/${questionId}/fork`,
      { method: 'POST', body: JSON.stringify(payload) }
    ),
  detachClusterVariant: (projectId: string, questionId: string) =>
    request<GeoQuestionRowItem>(
      `/api/v1/geo/projects/${projectId}/monitor/questions/${questionId}/detach-variant`,
      { method: 'POST' }
    ),
  batchActionQuestions: (
    projectId: string,
    payload: {
      question_ids?: string[];
      action:
        | 'move_pool'
        | 'update_category'
        | 'merge_cluster'
        | 'archive'
        | 'restore'
        | 'auto_cluster_duplicates';
      pool?: QuestionActivePoolType;
      service_line?: string;
      intent?: string;
      query_type?: QuestionQueryType;
      source_batch?: string;
      priority?: 'high' | 'medium' | 'low';
      canonical_question_id?: string;
      cluster_name?: string;
    }
  ) =>
    request<{ affected_count: number; action: string; cluster_id?: string | null; message: string }>(
      `/api/v1/geo/projects/${projectId}/monitor/questions/batch-action`,
      { method: 'POST', body: JSON.stringify(payload) }
    ),
  previewQuestionIntake: (
    projectId: string,
    params: {
      file?: File | null;
      rawText?: string;
      sourceType?: 'manual' | 'csv' | 'fanout';
      rewriteToGeo?: boolean;
      serviceLine?: string;
      intent?: string;
    }
  ) => {
    const form = new FormData();
    if (params.file) form.append('file', params.file);
    if (params.rawText) form.append('raw_text', params.rawText);
    form.append('source_type', params.sourceType || 'manual');
    form.append('rewrite_to_geo', String(Boolean(params.rewriteToGeo)));
    if (params.serviceLine) form.append('service_line', params.serviceLine);
    if (params.intent) form.append('intent', params.intent);
    return request<IntakePreviewResponse>(
      `/api/v1/geo/projects/${projectId}/monitor/questions/intake-preview`,
      { method: 'POST', body: form }
    );
  },
  commitQuestionIntake: (
    projectId: string,
    payload: {
      source_type: 'manual' | 'csv' | 'fanout';
      target_pool: QuestionActivePoolType;
      source_batch: string;
      items: {
        text: string;
        origin_text?: string;
        city?: string;
        service_line?: string;
        intent?: string;
        priority?: 'high' | 'medium' | 'low';
        query_type?: QuestionQueryType;
        action: 'create' | 'attach_variant';
        attach_to_question_id?: string | null;
      }[];
    }
  ) =>
    request<IntakeCommitResponse>(
      `/api/v1/geo/projects/${projectId}/monitor/questions/intake-commit`,
      { method: 'POST', body: JSON.stringify(payload) }
    ),
  estimateProbeCost: (
    projectId: string,
    payload: {
      platforms: string[];
      question_ids?: string[];
      pool?: string;
      service_line?: string;
      intent?: string;
      source_batch?: string;
      query_type?: string;
      only_canonical?: boolean;
      q?: string;
      recent_days?: number;
    }
  ) =>
    request<EstimateCostResponse>(`/api/v1/geo/projects/${projectId}/monitor/estimate-cost`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  listQuestionObservations: (projectId: string, questionId: string, limit = 80) =>
    request<GeoObservationItem[]>(
      `/api/v1/geo/projects/${projectId}/monitor/questions/${questionId}/observations?limit=${limit}`
    ),
  getQuestionHistory: (projectId: string, questionId: string, limitBatches = 30) =>
    request<QuestionHistoryResponse>(
      `/api/v1/geo/projects/${projectId}/monitor/questions/${questionId}/history?limit_batches=${limitBatches}`
    ),
  listObservationsPaged: (
    projectId: string,
    params?: {
      batch_id?: string;
      platform?: string;
      capture_mode?: string;
      risk_level?: string;
      status?: string;
      mentioned?: boolean;
      question_id?: string;
      service_line?: string;
      intent?: string;
      q?: string;
      exclude_failed?: boolean;
      page?: number;
      page_size?: number;
    }
  ) => {
    const qs = new URLSearchParams();
    if (params?.batch_id) qs.set('batch_id', params.batch_id);
    if (params?.platform) qs.set('platform', params.platform);
    if (params?.capture_mode) qs.set('capture_mode', params.capture_mode);
    if (params?.risk_level) qs.set('risk_level', params.risk_level);
    if (params?.status) qs.set('status', params.status);
    if (typeof params?.mentioned === 'boolean') qs.set('mentioned', String(params.mentioned));
    if (params?.question_id) qs.set('question_id', params.question_id);
    if (params?.service_line) qs.set('service_line', params.service_line);
    if (params?.intent) qs.set('intent', params.intent);
    if (params?.q) qs.set('q', params.q);
    if (typeof params?.exclude_failed === 'boolean') {
      qs.set('exclude_failed', String(params.exclude_failed));
    }
    if (params?.page) qs.set('page', String(params.page));
    if (params?.page_size) qs.set('page_size', String(params.page_size));
    const suffix = qs.toString() ? `?${qs.toString()}` : '';
    return request<ObservationsPagedResponse>(
      `/api/v1/geo/projects/${projectId}/monitor/observations/paged${suffix}`
    );
  },
  listEvidenceMatrix: (
    projectId: string,
    params?: {
      batch_id?: string;
      platform?: string;
      capture_mode?: string;
      risk_level?: string;
      status?: string;
      question_id?: string;
      service_line?: string;
      intent?: string;
      q?: string;
      include_only_failed_questions?: boolean;
      page?: number;
      page_size?: number;
    }
  ) => {
    const qs = new URLSearchParams();
    if (params?.batch_id) qs.set('batch_id', params.batch_id);
    if (params?.platform) qs.set('platform', params.platform);
    if (params?.capture_mode) qs.set('capture_mode', params.capture_mode);
    if (params?.risk_level) qs.set('risk_level', params.risk_level);
    if (params?.status) qs.set('status', params.status);
    if (params?.question_id) qs.set('question_id', params.question_id);
    if (params?.service_line) qs.set('service_line', params.service_line);
    if (params?.intent) qs.set('intent', params.intent);
    if (params?.q) qs.set('q', params.q);
    if (typeof params?.include_only_failed_questions === 'boolean') {
      qs.set('include_only_failed_questions', String(params.include_only_failed_questions));
    }
    if (params?.page) qs.set('page', String(params.page));
    if (params?.page_size) qs.set('page_size', String(params.page_size));
    const suffix = qs.toString() ? `?${qs.toString()}` : '';
    return request<EvidenceMatrixResponse>(
      `/api/v1/geo/projects/${projectId}/monitor/observations/matrix${suffix}`
    );
  },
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
  getScheduleDashboard: (projectId: string) =>
    request<ScheduleDashboardResponse>(
      `/api/v1/geo/projects/${projectId}/monitor/schedules/dashboard`
    ),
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
  workflowAgents: (projectId: string) =>
    request<AgentsOverview>(`/api/v1/geo/projects/${projectId}/workflow/agents`),
  gatewayOverview: (projectId: string) =>
    request<GatewayOverview>(`/api/v1/geo/projects/${projectId}/workflow/gateway`),
  groundingPreview: (projectId: string) =>
    request<GroundingPreview>(`/api/v1/geo/projects/${projectId}/workflow/agents/grounding/preview`),
  complianceTryScan: (projectId: string, text: string) =>
    request<ComplianceScanResult>(`/api/v1/geo/projects/${projectId}/workflow/agents/compliance/scan`, {
      method: 'POST',
      body: JSON.stringify({ text }),
    }),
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
