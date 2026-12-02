export interface OrgSummary {
  id: string;
  name: string;
  industry: string;
  plan_tier: string;
  max_seats: number;
  active_seats: number;
  monthly_probe_quota: number;
  monthly_probe_used: number;
  monthly_token_quota: number;
  monthly_token_used: number;
}

export interface UserProfile {
  user_id: string;
  email: string;
  full_name: string;
  role: 'org_admin' | 'operator' | 'compliance_reviewer' | 'viewer';
  allowed_project_ids?: string[];
}

export interface AuthSession {
  user: UserProfile;
  organization: OrgSummary;
}

export interface GeoProject {
  id: string;
  org_id: string;
  name: string;
  city: string;
  clinic_name: string;
  brand_name: string;
  brand_aliases: string[];
  doctor_names: string[];
  official_domains: string[];
  competitors: string[];
  domain_pack_id: string;
  status: string;
  created_at: string;
  updated_at: string;
}

export interface MemberItem {
  membership_id: string;
  user_id: string;
  email: string;
  full_name: string;
  role: string;
  is_active: boolean;
  allowed_project_ids: string[];
}
