import type { AuthSession, GeoProject, MemberItem } from './types';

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
  kbSummary: (projectId: string) =>
    request<{ implementation_status: string; items: unknown[] }>(
      `/api/v1/kb/projects/${projectId}/sources`
    ),
  monitorSummary: (projectId: string) =>
    request<{
      implementation_status: string;
      question_count: number;
      batch_count: number;
      supported_capture_modes: string[];
    }>(`/api/v1/geo/projects/${projectId}/monitor/summary`),
  workflowStatus: (projectId: string) =>
    request<{
      implementation_status: string;
      task_count: number;
      draft_count: number;
    }>(`/api/v1/geo/projects/${projectId}/workflow/status`),
  reportSummary: (projectId: string) =>
    request<{
      implementation_status: string;
      mention_rate: number | null;
      citation_rate: number | null;
      p0_misstatement_count: number;
      note: string;
    }>(`/api/v1/geo/projects/${projectId}/reports/summary`),
};
