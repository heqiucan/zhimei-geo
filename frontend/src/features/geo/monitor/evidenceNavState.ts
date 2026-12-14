/**
 * Lightweight A-line cross-page drilldown filter handoff (Overview -> Evidence).
 * Avoids modifying shared App.tsx / geoStore.tsx while preserving full filter context.
 */
export interface EvidenceDrilldownFilter {
  risk_level?: string;
  platform?: string;
  service_line?: string;
  intent?: string;
  q?: string;
  mentioned?: boolean;
  question_id?: string;
  batch_id?: string;
  viewMode?: 'matrix' | 'list';
  label?: string;
}

let pendingFilter: EvidenceDrilldownFilter | null = null;

export function setPendingEvidenceFilter(filter: EvidenceDrilldownFilter): void {
  pendingFilter = { ...filter };
}

export function consumePendingEvidenceFilter(): EvidenceDrilldownFilter | null {
  const current = pendingFilter;
  pendingFilter = null;
  return current;
}
