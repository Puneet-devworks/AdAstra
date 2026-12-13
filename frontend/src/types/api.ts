export type ObjectiveType =
  | "cost_per_outcome"
  | "max_confirmed_outcomes"
  | "net_value";

export type ExecutionModeType = "deterministic" | "live_ai";
export type CreativeSourceType =
  | "deterministic"
  | "fixture_observation"
  | "live_gemini";

export interface ErrorResponse {
  error: string;
  message: string;
  details?: unknown;
}

export interface HealthResponse {
  status: "ok" | "degraded";
  app: string;
  version: string;
  environment: string;
  execution_mode: string;
}

export interface ReadinessResponse {
  ready: boolean;
  storage_backend: string;
  storage_ok: boolean;
  ai_provider: string;
  ai_configured: boolean;
}

export interface SystemCapabilitiesResponse {
  execution_mode: "demo" | "live";
  storage_backend: "local" | "postgres";
  deterministic_available: boolean;
  live_ai_available: boolean;
  ai_provider: string;
  gemini_model: string;
  objectives_supported: ObjectiveType[];
  max_upload_bytes: number;
  features: Record<string, boolean>;
}

export interface Campaign {
  campaign_id: string;
  title: string;
  objective: ObjectiveType;
  success_event: string;
  secondary_metric: string;
  secondary_operator: "<=" | ">=";
  secondary_limit_pct: number;
  brief_content: string;
  status: string;
}

export interface DashboardSummaryResponse {
  total_campaigns: number;
  total_ads: number;
  total_scopes: number;
  total_decisions: number;
  total_historical_spend_usd: number;
  total_confirmed_outcomes: number;
  avg_cost_per_outcome_usd: number | null;
  performance_trends: Array<Record<string, unknown>>;
  scenario_coverage: string[];
}

export interface OptimizeRequest {
  case_id?: string | null;
  campaign_id: string;
  question: string;
  budget_usd: number;
  objective: ObjectiveType;
  as_of: string;
  success_event?: string;
  secondary_metric?: string;
  secondary_operator?: "<=" | ">=";
  secondary_limit_pct?: number;
  outcome_value_usd?: number | null;
  incentive_cost_usd?: number;
  use_live_ai?: boolean;
}

export interface AllocationItem {
  ad_variant_id: string;
  scope: { scope_id: string };
  allocation_usd: number;
}

export interface OptimizationDecision {
  decision_id: string;
  case_id: string;
  campaign_id: string;
  request_fingerprint: string;
  execution_mode: ExecutionModeType;
  source_type: CreativeSourceType;
  objective: ObjectiveType;
  budget_usd: number;
  allocations: AllocationItem[];
  unallocated_budget_usd: number;
  decision_metrics: Record<string, unknown>;
  creative_recommendations: Array<Record<string, unknown>>;
  comparisons: Array<Record<string, unknown>>;
  evidence_refs: Array<{ source_id: string; detail: string }>;
  rationale: string;
  validation_passed: boolean;
  validation_errors: string[];
  created_at: string;
}

export interface OptimizeResponse {
  decision: OptimizationDecision;
  cache_hit: boolean;
  execution_mode: ExecutionModeType;
  source_type: CreativeSourceType;
}
