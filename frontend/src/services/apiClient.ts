import type {
  AuthMeResponse,
  Campaign,
  DashboardSummaryResponse,
  ErrorResponse,
  GuardrailConfig,
  HealthResponse,
  ImportHistoryResponse,
  OptimizationDecision,
  OptimizeRequest,
  OptimizeResponse,
  ProviderCatalogResponse,
  ReadinessResponse,
  ReportSummaryResponse,
  SystemCapabilitiesResponse,
  WorkspaceRole,
  WorkspaceWithRole,
} from "@/types/api";

export class ApiClientError extends Error {
  status: number;
  payload?: ErrorResponse;

  constructor(status: number, message: string, payload?: ErrorResponse) {
    super(message);
    this.status = status;
    this.payload = payload;
  }
}

export interface ApiClientConfig {
  baseUrl?: string;
  headers?: Record<string, string>;
}

export class AdAstraApiClient {
  private readonly baseUrl: string;
  private readonly defaultHeaders: Record<string, string>;
  private activeWorkspaceId: string | null = null;

  constructor(config: ApiClientConfig = {}) {
    this.baseUrl = (
      config.baseUrl ??
      process.env.NEXT_PUBLIC_API_BASE_URL ??
      "http://localhost:8000"
    ).replace(/\/+$/, "");
    this.defaultHeaders = {
      "Content-Type": "application/json",
      ...(config.headers ?? {}),
    };
  }

  setWorkspaceId(workspaceId: string | null): void {
    this.activeWorkspaceId = workspaceId;
  }

  private getCsrfToken(): string | null {
    if (typeof document === "undefined") return null;
    const match = document.cookie.match(/(?:^|;\s*)adastra_csrf=([^;]+)/);
    return match ? decodeURIComponent(match[1]) : null;
  }

  private async request<T>(path: string, init?: RequestInit): Promise<T> {
    const wsHeader: Record<string, string> = this.activeWorkspaceId
      ? { "X-Workspace-Id": this.activeWorkspaceId }
      : {};
    const method = (init?.method ?? "GET").toUpperCase();
    const csrf =
      method !== "GET" && method !== "HEAD" ? this.getCsrfToken() : null;
    const csrfHeader: Record<string, string> = csrf
      ? { "X-CSRF-Token": csrf }
      : {};
    const res = await fetch(`${this.baseUrl}${path}`, {
      ...init,
      credentials: "include",
      headers: {
        ...this.defaultHeaders,
        ...wsHeader,
        ...csrfHeader,
        ...(init?.headers ?? {}),
      },
    });
    if (!res.ok) {
      let payload: ErrorResponse | undefined;
      try {
        payload = (await res.json()) as ErrorResponse;
      } catch {
        // ignore non-json error body
      }
      throw new ApiClientError(
        res.status,
        payload?.message ?? `Request failed with status ${res.status}`,
        payload
      );
    }
    return (await res.json()) as T;
  }

  getAuthMe(): Promise<AuthMeResponse> {
    return this.request<AuthMeResponse>("/api/v1/auth/me");
  }

  initiateLogin(signup = false): Promise<{ authorization_url: string; state: string }> {
    return this.request<{ authorization_url: string; state: string }>(
      `/api/v1/auth/login?signup=${signup ? "true" : "false"}`
    );
  }

  completeOidcCallback(code: string, state: string): Promise<AuthMeResponse> {
    const qs = new URLSearchParams({ code, state });
    return this.request<AuthMeResponse>(`/api/v1/auth/callback?${qs.toString()}`);
  }

  logout(): Promise<{ logged_out: boolean; logout_url: string }> {
    return this.request<{ logged_out: boolean; logout_url: string }>("/api/v1/auth/logout", {
      method: "POST",
    });
  }

  listWorkspaces(): Promise<WorkspaceWithRole[]> {
    return this.request<WorkspaceWithRole[]>("/api/v1/workspaces");
  }

  createWorkspace(name: string): Promise<WorkspaceWithRole> {
    return this.request<WorkspaceWithRole>("/api/v1/workspaces", {
      method: "POST",
      body: JSON.stringify({ name }),
    });
  }

  switchWorkspace(workspaceId: string): Promise<WorkspaceWithRole> {
    return this.request<WorkspaceWithRole>(`/api/v1/workspaces/${workspaceId}/switch`, {
      method: "POST",
    });
  }

  createInvitation(
    workspaceId: string,
    email: string,
    role: WorkspaceRole = "Analyst"
  ): Promise<{ invitation: Record<string, unknown>; invite_token: string }> {
    return this.request(`/api/v1/workspaces/${workspaceId}/invitations`, {
      method: "POST",
      body: JSON.stringify({ email, role }),
    });
  }

  getAiUsage(): Promise<Record<string, unknown>> {
    return this.request<Record<string, unknown>>("/api/v1/ai/usage");
  }

  getAiQuotas(): Promise<Record<string, unknown>> {
    return this.request<Record<string, unknown>>("/api/v1/ai/quotas");
  }

  getAiProviderHealth(): Promise<{ providers: Array<Record<string, unknown>> }> {
    return this.request<{ providers: Array<Record<string, unknown>> }>(
      "/api/v1/ai/providers/health"
    );
  }

  getHealth(): Promise<HealthResponse> {
    return this.request<HealthResponse>("/health");
  }

  getReady(): Promise<ReadinessResponse> {
    return this.request<ReadinessResponse>("/ready");
  }

  getCapabilities(): Promise<SystemCapabilitiesResponse> {
    return this.request<SystemCapabilitiesResponse>("/api/v1/system/capabilities");
  }

  listProviders(): Promise<ProviderCatalogResponse> {
    return this.request<ProviderCatalogResponse>("/api/v1/system/providers");
  }

  getDashboardSummary(params?: {
    start_date?: string;
    end_date?: string;
    as_of?: string;
  }): Promise<DashboardSummaryResponse> {
    const qs = new URLSearchParams();
    if (params?.start_date) qs.set("start_date", params.start_date);
    if (params?.end_date) qs.set("end_date", params.end_date);
    if (params?.as_of) qs.set("as_of", params.as_of);
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return this.request<DashboardSummaryResponse>(`/api/v1/dashboard/summary${suffix}`);
  }

  listGuardrails(): Promise<{ guardrails: GuardrailConfig[] }> {
    return this.request<{ guardrails: GuardrailConfig[] }>("/api/v1/guardrails");
  }

  updateGuardrail(
    guardrailId: string,
    payload: { enabled?: boolean; parameters?: Record<string, unknown> }
  ): Promise<GuardrailConfig> {
    return this.request<GuardrailConfig>(`/api/v1/guardrails/${guardrailId}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    });
  }

  getReports(limit = 50): Promise<ReportSummaryResponse> {
    return this.request<ReportSummaryResponse>(`/api/v1/reports?limit=${limit}`);
  }

  getReportExportUrl(
    reportType: "performance" | "optimization" | "experiment" | "audit",
    format: "csv" | "pdf" = "csv"
  ): string {
    return `${this.baseUrl}/api/v1/reports/${reportType}/export?format=${format}`;
  }

  listImportHistory(limit = 50): Promise<ImportHistoryResponse> {
    return this.request<ImportHistoryResponse>(`/api/v1/data-sources/imports?limit=${limit}`);
  }

  getImportTemplate(): Promise<string> {
    return this.requestText("/api/v1/data-sources/template");
  }

  importDataSourceCsv(payload: {
    csv_text: string;
    dataset_type: string;
    dry_run?: boolean;
  }): Promise<Record<string, unknown>> {
    return this.request<Record<string, unknown>>("/api/v1/data-sources/import", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  }

  private async requestText(path: string): Promise<string> {
    const wsHeader: Record<string, string> = this.activeWorkspaceId
      ? { "X-Workspace-Id": this.activeWorkspaceId }
      : {};
    const res = await fetch(`${this.baseUrl}${path}`, {
      credentials: "include",
      headers: { ...wsHeader },
    });
    if (!res.ok) {
      throw new ApiClientError(res.status, `Request failed with status ${res.status}`);
    }
    return res.text();
  }

  listCampaigns(): Promise<{ campaigns: Campaign[]; total: number }> {
    return this.request<{ campaigns: Campaign[]; total: number }>("/api/v1/campaigns");
  }

  getCampaignScopes(campaignId: string): Promise<Array<Record<string, unknown>>> {
    return this.request<Array<Record<string, unknown>>>(
      `/api/v1/campaigns/${campaignId}/scopes`
    );
  }

  getCampaignAds(campaignId: string): Promise<Array<Record<string, unknown>>> {
    return this.request<Array<Record<string, unknown>>>(
      `/api/v1/campaigns/${campaignId}/ads`
    );
  }

  listCreatives(): Promise<{
    observations: Array<Record<string, unknown>>;
    total: number;
  }> {
    return this.request<{ observations: Array<Record<string, unknown>>; total: number }>(
      "/api/v1/creatives"
    );
  }

  listExperiments(): Promise<{
    comparisons: Array<Record<string, unknown>>;
    total: number;
  }> {
    return this.request<{ comparisons: Array<Record<string, unknown>>; total: number }>(
      "/api/v1/experiments"
    );
  }

  evaluateExperiment(payload: Record<string, unknown>): Promise<Record<string, unknown>> {
    return this.request<Record<string, unknown>>("/api/v1/experiments/evaluate", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  }

  listAudit(limit = 50): Promise<Record<string, unknown>> {
    return this.request<Record<string, unknown>>(`/api/v1/audit?limit=${limit}`);
  }

  listWorkspaceMembers(workspaceId: string): Promise<Array<Record<string, unknown>>> {
    return this.request<Array<Record<string, unknown>>>(
      `/api/v1/workspaces/${workspaceId}/members`
    );
  }

  updateMemberRole(
    workspaceId: string,
    targetUserId: string,
    role: WorkspaceRole
  ): Promise<Record<string, unknown>> {
    return this.request<Record<string, unknown>>(
      `/api/v1/workspaces/${workspaceId}/members/${targetUserId}`,
      {
        method: "PATCH",
        body: JSON.stringify({ role }),
      }
    );
  }

  updateAiQuotas(payload: Record<string, unknown>): Promise<Record<string, unknown>> {
    return this.request<Record<string, unknown>>("/api/v1/ai/quotas", {
      method: "PATCH",
      body: JSON.stringify(payload),
    });
  }

  runOptimization(payload: OptimizeRequest): Promise<OptimizeResponse> {
    return this.request<OptimizeResponse>("/api/v1/optimizer/run", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  }

  listDecisions(limit = 50): Promise<{ decisions: OptimizationDecision[]; total: number }> {
    return this.request<{ decisions: OptimizationDecision[]; total: number }>(
      `/api/v1/optimizer/decisions?limit=${limit}`
    );
  }
}

export const apiClient = new AdAstraApiClient();
