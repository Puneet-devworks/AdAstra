import type {
  Campaign,
  DashboardSummaryResponse,
  ErrorResponse,
  HealthResponse,
  OptimizationDecision,
  OptimizeRequest,
  OptimizeResponse,
  ReadinessResponse,
  SystemCapabilitiesResponse,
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

  private async request<T>(path: string, init?: RequestInit): Promise<T> {
    const res = await fetch(`${this.baseUrl}${path}`, {
      ...init,
      headers: {
        ...this.defaultHeaders,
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

  getHealth(): Promise<HealthResponse> {
    return this.request<HealthResponse>("/health");
  }

  getReady(): Promise<ReadinessResponse> {
    return this.request<ReadinessResponse>("/ready");
  }

  getCapabilities(): Promise<SystemCapabilitiesResponse> {
    return this.request<SystemCapabilitiesResponse>("/api/v1/system/capabilities");
  }

  getDashboardSummary(): Promise<DashboardSummaryResponse> {
    return this.request<DashboardSummaryResponse>("/api/v1/dashboard/summary");
  }

  listCampaigns(): Promise<{ campaigns: Campaign[]; total: number }> {
    return this.request<{ campaigns: Campaign[]; total: number }>("/api/v1/campaigns");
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
