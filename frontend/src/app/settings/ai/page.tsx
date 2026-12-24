"use client";

import { useEffect, useState } from "react";
import { AuthShell, useAuth } from "@/components/AuthShell";
import { SettingsTabs } from "@/components/SettingsTabs";
import {
  ErrorState,
  fmtCurrency,
  fmtNumber,
  LoadingState,
  MetricCard,
  PageHeader,
  SourceBadge,
} from "@/components/ui/States";
import { apiClient } from "@/services/apiClient";

function AiUsageContent() {
  const { workspaceVersion } = useAuth();
  const [usage, setUsage] = useState<Record<string, unknown> | null>(null);
  const [quotas, setQuotas] = useState<Record<string, unknown> | null>(null);
  const [health, setHealth] = useState<Array<Record<string, unknown>>>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  async function load() {
    setLoading(true);
    setError(null);
    try {
      const [uRes, qRes, hRes] = await Promise.all([
        apiClient.getAiUsage(),
        apiClient.getAiQuotas(),
        apiClient.getAiProviderHealth(),
      ]);
      setUsage(uRes);
      setQuotas(qRes);
      setHealth(hRes.providers ?? []);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to load AI governance metrics.");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [workspaceVersion]);

  return (
    <>
      <PageHeader
        title="Settings"
        subtitle="Manage mandatory safety guardrails, data imports, AI governance, and workspace access."
      />
      <SettingsTabs />

      {loading ? (
        <LoadingState />
      ) : error ? (
        <ErrorState message={error} onRetry={load} />
      ) : (
        <div className="space-y-6">
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <MetricCard
              label="API Calls Used"
              value={fmtNumber(Number(usage?.used_calls ?? 0))}
              sublabel={`Remaining: ${fmtNumber(Number(usage?.remaining_calls ?? 0))} of ${fmtNumber(Number(quotas?.max_api_calls ?? 0))}`}
            />
            <MetricCard
              label="Tokens Used"
              value={fmtNumber(Number(usage?.used_tokens ?? 0))}
              sublabel={`Remaining: ${fmtNumber(Number(usage?.remaining_tokens ?? 0))}`}
              tone="indigo"
            />
            <MetricCard
              label="Actual Spend"
              value={fmtCurrency(Number(usage?.used_cost_usd ?? 0))}
              sublabel={`Remaining: ${fmtCurrency(Number(usage?.remaining_cost_usd ?? 0))}`}
              tone="emerald"
            />
            <MetricCard
              label="Unknown Liability"
              value={fmtCurrency(Number(usage?.unknown_cost_liability_usd ?? 0))}
              sublabel={`Active reserved: ${fmtNumber(Number(usage?.reserved_calls ?? 0))} calls`}
              tone={Number(usage?.unknown_cost_liability_usd ?? 0) > 0 ? "amber" : "default"}
            />
          </div>

          <div className="card overflow-hidden">
            <div className="border-b border-slate-200 px-5 py-3.5 dark:border-slate-800">
              <h2 className="text-sm font-semibold text-slate-900 dark:text-white">
                Provider Health & Circuit Breakers
              </h2>
            </div>
            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead className="bg-slate-50 text-xs uppercase text-slate-500 dark:bg-slate-800/50 dark:text-slate-400">
                  <tr>
                    <th className="px-5 py-2.5">Provider</th>
                    <th className="px-5 py-2.5">Circuit State</th>
                    <th className="px-5 py-2.5">Failures</th>
                    <th className="px-5 py-2.5">Updated</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                  {health.length === 0 ? (
                    <tr>
                      <td colSpan={4} className="px-5 py-6 text-center text-xs text-slate-500">
                        All providers are currently idle (no failures recorded).
                      </td>
                    </tr>
                  ) : (
                    health.map((p, i) => {
                      const st = String(p.state ?? "closed");
                      return (
                        <tr key={String(p.provider_id ?? i)}>
                          <td className="px-5 py-3 font-medium">{String(p.provider_id)}</td>
                          <td className="px-5 py-3">
                            <SourceBadge
                              kind={st === "closed" ? "success" : st === "half_open" ? "warning" : "danger"}
                              label={st.replace(/_/g, " ")}
                            />
                          </td>
                          <td className="px-5 py-3 tabular-nums">{String(p.failure_count ?? 0)}</td>
                          <td className="px-5 py-3 text-xs text-slate-500">
                            {String(p.updated_at ?? "—").slice(0, 19).replace("T", " ")}
                          </td>
                        </tr>
                      );
                    })
                  )}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}
    </>
  );
}

export default function SettingsAiPage() {
  return (
    <AuthShell>
      <AiUsageContent />
    </AuthShell>
  );
}
