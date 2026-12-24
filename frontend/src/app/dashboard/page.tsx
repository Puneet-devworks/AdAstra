"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { AuthShell, useAuth } from "@/components/AuthShell";
import {
  EmptyState,
  ErrorState,
  fmtCurrency,
  fmtNumber,
  LoadingState,
  MetricCard,
  PageHeader,
  SourceBadge,
} from "@/components/ui/States";
import { apiClient } from "@/services/apiClient";
import type { DashboardSummaryResponse, SystemCapabilitiesResponse } from "@/types/api";

function DashboardContent() {
  const { workspaceVersion, auth } = useAuth();
  const [summary, setSummary] = useState<DashboardSummaryResponse | null>(null);
  const [caps, setCaps] = useState<SystemCapabilitiesResponse | null>(null);
  const [asOf, setAsOf] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const activeWs = auth?.workspaces.find((w) => w.workspace.workspace_id === auth.active_workspace_id);

  async function load(cutoff?: string) {
    setLoading(true);
    setError(null);
    try {
      const [sumRes, capRes] = await Promise.all([
        apiClient.getDashboardSummary(cutoff ? { as_of: cutoff } : undefined),
        apiClient.getCapabilities(),
      ]);
      setSummary(sumRes);
      setCaps(capRes);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to load dashboard metrics.");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    load(asOf || undefined);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [workspaceVersion]);

  const trends = summary?.performance_trends ?? [];
  const maxSpend = Math.max(
    1,
    ...trends.map((t) => Number(t.spend_usd ?? t.total_spend_usd ?? 0))
  );

  return (
    <>
      <PageHeader
        title="Overview"
        subtitle="Workspace performance metrics, spend efficiency, and optimization readiness."
        badge={
          <div className="flex flex-wrap gap-1.5">
            {activeWs?.workspace.is_demo && <SourceBadge kind="demo" />}
            <SourceBadge
              kind={caps?.live_ai_available ? "live_ai" : "deterministic"}
              label={caps?.live_ai_available ? "Live AI Available" : "Deterministic Mode"}
            />
          </div>
        }
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <label htmlFor="overview-as-of" className="sr-only">
              Cutoff date
            </label>
            <input
              id="overview-as-of"
              type="date"
              value={asOf}
              onChange={(e) => {
                setAsOf(e.target.value);
                load(e.target.value || undefined);
              }}
              className="input-field w-auto py-1.5 text-xs"
              aria-label="Filter by cutoff date"
            />
            <Link href="/optimizer" className="btn-primary text-xs">
              Run Optimizer
            </Link>
          </div>
        }
      />

      {loading ? (
        <LoadingState />
      ) : error ? (
        <ErrorState message={error} onRetry={() => load(asOf || undefined)} />
      ) : !summary ? (
        <EmptyState
          title="No workspace metrics yet"
          description="Import campaign data or run your first optimization to populate Overview."
          action={
            <Link href="/settings/data-sources" className="btn-primary text-xs">
              Go to Data Sources
            </Link>
          }
        />
      ) : (
        <div className="space-y-6">
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <MetricCard
              label="Historical Spend"
              value={fmtCurrency(summary.total_historical_spend_usd)}
              sublabel={`${summary.total_campaigns} campaigns · ${summary.total_scopes} scopes`}
            />
            <MetricCard
              label="Confirmed Outcomes"
              value={fmtNumber(summary.total_confirmed_outcomes)}
              sublabel={`${summary.total_ads} active ad variants`}
              tone="emerald"
            />
            <MetricCard
              label="Avg Cost / Outcome"
              value={fmtCurrency(summary.avg_cost_per_outcome_usd)}
              sublabel="Cutoff-adjusted efficiency"
              tone="indigo"
            />
            <MetricCard
              label="Decisions Recorded"
              value={summary.total_decisions}
              sublabel="Validated optimization runs"
            />
          </div>

          <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
            <div className="card p-5 lg:col-span-2">
              <div className="mb-4 flex items-center justify-between">
                <div>
                  <h2 className="text-sm font-semibold text-slate-900 dark:text-white">
                    Performance Trend
                  </h2>
                  <p className="text-xs text-slate-500 dark:text-slate-400">
                    Historical spend across cutoff-valid reporting periods
                  </p>
                </div>
                <Link href="/reports" className="text-xs font-medium text-indigo-600 hover:underline dark:text-indigo-400">
                  Export Reports →
                </Link>
              </div>
              {trends.length === 0 ? (
                <div className="flex h-44 items-center justify-center rounded-lg border border-dashed border-slate-200 text-sm text-slate-500 dark:border-slate-800 dark:text-slate-400">
                  No time-series records available for this workspace yet.
                </div>
              ) : (
                <div className="flex h-48 items-end gap-2 pt-4">
                  {trends.slice(-14).map((t, idx) => {
                    const spend = Number(t.spend_usd ?? t.total_spend_usd ?? 0);
                    const pct = Math.max(4, Math.round((spend / maxSpend) * 100));
                    const label = String(t.date ?? t.period ?? t.day ?? `P${idx + 1}`);
                    return (
                      <div key={idx} className="group flex flex-1 flex-col items-center gap-1.5">
                        <div className="relative flex w-full flex-1 items-end">
                          <div
                            title={`${label}: ${fmtCurrency(spend)}`}
                            className="w-full rounded-t-md bg-indigo-500/85 transition group-hover:bg-indigo-600 dark:bg-indigo-500/75"
                            style={{ height: `${pct}%` }}
                          />
                        </div>
                        <span className="max-w-full truncate text-[10px] text-slate-500 dark:text-slate-400">
                          {label.slice(-5)}
                        </span>
                      </div>
                    );
                  })}
                </div>
              )}
            </div>

            <div className="card p-5">
              <h2 className="text-sm font-semibold text-slate-900 dark:text-white">
                Workspace Quick Actions
              </h2>
              <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
                Common workflows for this workspace
              </p>
              <div className="mt-4 space-y-2">
                <Link href="/campaigns" className="btn-secondary w-full justify-between text-xs">
                  <span>Review Campaigns & Scopes</span>
                  <span>→</span>
                </Link>
                <Link href="/optimizer" className="btn-secondary w-full justify-between text-xs">
                  <span>Optimize Budget Allocation</span>
                  <span>→</span>
                </Link>
                <Link href="/experiments" className="btn-secondary w-full justify-between text-xs">
                  <span>Check A/B Feasibility</span>
                  <span>→</span>
                </Link>
                <Link href="/settings/data-sources" className="btn-secondary w-full justify-between text-xs">
                  <span>Import CSV Evidence</span>
                  <span>→</span>
                </Link>
                <Link href="/settings/ai" className="btn-secondary w-full justify-between text-xs">
                  <span>View AI Quotas & Health</span>
                  <span>→</span>
                </Link>
              </div>
              {summary.scenario_coverage && summary.scenario_coverage.length > 0 && (
                <div className="mt-5 border-t border-slate-100 pt-4 dark:border-slate-800">
                  <p className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                    Active Scenario Coverage
                  </p>
                  <div className="mt-2 flex flex-wrap gap-1.5">
                    {summary.scenario_coverage.map((sc) => (
                      <SourceBadge key={sc} kind="neutral" label={sc.replace(/_/g, " ")} />
                    ))}
                  </div>
                </div>
              )}
            </div>
          </div>
        </div>
      )}
    </>
  );
}

export default function DashboardPage() {
  return (
    <AuthShell>
      <DashboardContent />
    </AuthShell>
  );
}
