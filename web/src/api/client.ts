export type ReadmissionGroupBy = "condition" | "age_band" | "year";

export interface OverviewResponse {
  total_patients: number;
  deceased_patients: number;
  total_encounters: number;
  inpatient_encounters: number;
  eligible_discharges: number;
  readmissions_30d: number;
  transfers: number;
  readmit_rate_pct: number;
  total_observations: number;
  chronic_prevalence: {
    diabetes: number;
    hypertension: number;
    ckd: number;
    copd: number;
  };
}

export interface ReadmissionItem {
  group: string;
  eligible_discharges: number;
  readmissions_30d: number;
  readmit_rate_pct: number;
}

export interface ReadmissionsResponse {
  group_by: ReadmissionGroupBy;
  items: ReadmissionItem[];
}

export interface HbA1cBucket {
  bucket: string;
  patient_count: number;
}

export interface BpCohortItem {
  cohort: string;
  with_bp: number;
  controlled: number;
  pct_controlled: number;
}

export interface ChronicCareResponse {
  diabetes_total: number;
  diabetes_with_hba1c_12m: number;
  diabetes_hba1c_gt_8: number;
  pct_hba1c_gt_8: number;
  bp_cohort_total: number;
  bp_controlled_count: number;
  pct_bp_controlled: number;
  avg_hba1c_diabetes: number | null;
  avg_bmi: number | null;
  avg_egfr: number | null;
  hba1c_distribution: HbA1cBucket[];
  bp_by_cohort: BpCohortItem[];
}

export interface ResourceQualityItem {
  resource_type: string;
  read: number;
  valid: number;
  quarantined: number;
}

export interface NoisyRuleItem {
  resource_type: string;
  rule: string;
  rows_checked: number;
  rows_failed: number;
  pct_failed: number;
}

export interface QualityTotals {
  read: number;
  valid: number;
  quarantined: number;
}

export interface DataQualityResponse {
  clean_totals: QualityTotals;
  clean_by_resource: ResourceQualityItem[];
  noisy_totals: QualityTotals | null;
  noisy_rules: NoisyRuleItem[];
}

const API_BASE = (import.meta.env.VITE_API_URL as string | undefined)?.replace(/\/$/, "");

export function isLiveApiMode(): boolean {
  return Boolean(API_BASE);
}

async function fetchJson<T>(apiPath: string, staticPath: string): Promise<T> {
  const url = API_BASE ? `${API_BASE}${apiPath}` : staticPath;
  const res = await fetch(url);
  if (!res.ok) {
    let detail = `HTTP ${res.status}`;
    try {
      const body = (await res.json()) as { detail?: string };
      if (body.detail) detail = body.detail;
    } catch {
      // ignore non-JSON error body
    }
    throw new Error(`Failed to load ${url}: ${detail}`);
  }
  return (await res.json()) as T;
}

export const apiClient = {
  getOverview: (): Promise<OverviewResponse> =>
    fetchJson<OverviewResponse>("/api/overview", "./data/overview.json"),

  getReadmissions: (groupBy: ReadmissionGroupBy): Promise<ReadmissionsResponse> =>
    fetchJson<ReadmissionsResponse>(
      `/api/readmissions?group_by=${encodeURIComponent(groupBy)}`,
      `./data/readmissions_${groupBy}.json`
    ),

  getChronicCare: (): Promise<ChronicCareResponse> =>
    fetchJson<ChronicCareResponse>("/api/chronic-care", "./data/chronic_care.json"),

  getDataQuality: (): Promise<DataQualityResponse> =>
    fetchJson<DataQualityResponse>("/api/data-quality", "./data/data_quality.json"),
};
