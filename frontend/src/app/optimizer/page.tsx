"use client";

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
  PermissionDeniedState,
  SourceBadge,
  SuccessBanner,
} from "@/components/ui/States";
import { apiClient } from "@/services/apiClient";
import type {
  Campaign,
  ObjectiveType,
  OptimizeResponse,
  SystemCapabilitiesResponse,
} from "@/types/api";

function OptimizerContent() {
  const { workspaceVersion, hasRole, role } = useAuth();
  const [campaigns, setCampaigns] = useState<Campaign[]>([]);
  const [caps, setCaps] = useState<SystemCapabilitiesResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [campaignId, setCampaignId] = useState("");
  const [budget, setBudget] = useState("400");
  const [objective, setObjective] = useState<ObjectiveType>("max_confirmed_outcomes");
  const [asOf, setAsOf] = useState("2026-03-10");
  const [question, setQuestion] = useState("Allocate remaining campaign budget while respecting all guardrails.");
  const [outcomeValue, setOutcomeValue] = useState("");
  const [incentiveCost, setIncentiveCost] = useState("0");
  const [secondaryLimit, setSecondaryLimit] = useState("2.0");
  const [useLiveAi, setUseLiveAi] = useState(false);
  const [showAdvanced, setShowAdvanced] = useState(false);

  const [running, setRunning] = useState(false);
  const [runError, setRunError] = useState<string | null>(null);
  const [result, setResult] = useState<OptimizeResponse | null>(null);

  const canRun = hasRole("Analyst");

  async function init() {
    setLoading(true);
    setError(null);
    try {
      const [cRes, capRes] = await Promise.all([
        apiClient.listCampaigns(),
        apiClient.getCapabilities(),
      ]);
      setCampaigns(cRes.campaigns);
      setCaps(capRes);
      if (cRes.campaigns.length > 0) {
        setCampaignId(cRes.campaigns[0].campaign_id);
        setObjective(cRes.campaigns[0].objective);
      }
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to initialize optimizer.");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    setResult(null);
    init();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [workspaceVersion]);

  async function handleRun(e: React.FormEvent) {
    e.preventDefault();
    if (!campaignId) return;
    setRunning(true);
    setRunError(null);
    try {
      const res = await apiClient.runOptimization({
        campaign_id: campaignId,
        budget_usd: Number(budget),
        objective,
        as_of: asOf,
        question,
        secondary_limit_pct: Number(secondaryLimit),
        outcome_value_usd: outcomeValue ? Number(outcomeValue) : null,
        incentive_cost_usd: Number(incentiveCost || 0),
        use_live_ai: useLiveAi && Boolean(caps?.live_ai_available),
      });
      setResult(res);
    } catch (err: unknown) {
      setRunError(err instanceof Error ? err.message : "Optimization request failed.");
    } finally {
      setRunning(false);
    }
  }

  const dec = result?.decision;

  return (
    <>
      <PageHeader
        title="Optimizer"
        subtitle="Constraint-safe budget allocation with deterministic baseline math and optional governed AI."
        badge={
          <SourceBadge
            kind={caps?.live_ai_available ? "live_ai" : "deterministic"}
            label={caps?.live_ai_available ? "Live AI Ready" : "Deterministic Only"}
          />
        }
      />

      {loading ? (
        <LoadingState />
      ) : error ? (
        <ErrorState message={error} onRetry={init} />
      ) : campaigns.length === 0 ? (
        <EmptyState
          title="No campaigns available to optimize"
          description="Import campaign data first under Settings → Data Sources."
        />
      ) : (
        <div className="space-y-6">
          {!canRun && (
            <PermissionDeniedState requiredRole="Analyst" currentRole={role} />
          )}

          <form onSubmit={handleRun} className="card p-6">
            <div className="grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-4">
              <div>
                <label htmlFor="opt-campaign" className="mb-1 block text-xs font-medium text-slate-700 dark:text-slate-300">
                  Campaign
                </label>
                <select
                  id="opt-campaign"
                  value={campaignId}
                  onChange={(e) => setCampaignId(e.target.value)}
                  className="input-field"
                >
                  {campaigns.map((c) => (
                    <option key={c.campaign_id} value={c.campaign_id}>
                      {c.title}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label htmlFor="opt-budget" className="mb-1 block text-xs font-medium text-slate-700 dark:text-slate-300">
                  Budget (USD)
                </label>
                <input
                  id="opt-budget"
                  type="number"
                  min={1}
                  step="any"
                  required
                  value={budget}
                  onChange={(e) => setBudget(e.target.value)}
                  className="input-field tabular-nums"
                />
              </div>
              <div>
                <label htmlFor="opt-objective" className="mb-1 block text-xs font-medium text-slate-700 dark:text-slate-300">
                  Objective
                </label>
                <select
                  id="opt-objective"
                  value={objective}
                  onChange={(e) => setObjective(e.target.value as ObjectiveType)}
                  className="input-field"
                >
                  <option value="max_confirmed_outcomes">Max Confirmed Outcomes</option>
                  <option value="cost_per_outcome">Lowest Cost / Outcome</option>
                  <option value="net_value">Max Net Economic Value</option>
                </select>
              </div>
              <div>
                <label htmlFor="opt-as-of" className="mb-1 block text-xs font-medium text-slate-700 dark:text-slate-300">
                  Evidence Cutoff Date
                </label>
                <input
                  id="opt-as-of"
                  type="date"
                  required
                  value={asOf}
                  onChange={(e) => setAsOf(e.target.value)}
                  className="input-field"
                />
              </div>
            </div>

            <div className="mt-4">
              <label htmlFor="opt-question" className="mb-1 block text-xs font-medium text-slate-700 dark:text-slate-300">
                Optimization Brief
              </label>
              <textarea
                id="opt-question"
                rows={2}
                required
                value={question}
                onChange={(e) => setQuestion(e.target.value)}
                className="input-field"
              />
            </div>

            {/* Progressive disclosure */}
            <div className="mt-4">
              <button
                type="button"
                onClick={() => setShowAdvanced((s) => !s)}
                className="text-xs font-medium text-indigo-600 hover:underline dark:text-indigo-400"
              >
                {showAdvanced ? "Hide advanced options ▲" : "Show advanced options ▼"}
              </button>
              {showAdvanced && (
                <div className="mt-3 grid grid-cols-1 gap-4 rounded-lg border border-slate-200 bg-slate-50 p-4 dark:border-slate-800 dark:bg-slate-950/60 sm:grid-cols-3">
                  <div>
                    <label htmlFor="opt-sec-limit" className="mb-1 block text-xs font-medium text-slate-700 dark:text-slate-300">
                      Secondary Metric Limit (%)
                    </label>
                    <input
                      id="opt-sec-limit"
                      type="number"
                      step="0.1"
                      value={secondaryLimit}
                      onChange={(e) => setSecondaryLimit(e.target.value)}
                      className="input-field tabular-nums"
                    />
                  </div>
                  <div>
                    <label htmlFor="opt-outcome-val" className="mb-1 block text-xs font-medium text-slate-700 dark:text-slate-300">
                      Outcome Value (USD, optional)
                    </label>
                    <input
                      id="opt-outcome-val"
                      type="number"
                      step="any"
                      placeholder="Auto"
                      value={outcomeValue}
                      onChange={(e) => setOutcomeValue(e.target.value)}
                      className="input-field tabular-nums"
                    />
                  </div>
                  <div>
                    <label htmlFor="opt-incentive" className="mb-1 block text-xs font-medium text-slate-700 dark:text-slate-300">
                      Incentive Cost (USD)
                    </label>
                    <input
                      id="opt-incentive"
                      type="number"
                      step="any"
                      value={incentiveCost}
                      onChange={(e) => setIncentiveCost(e.target.value)}
                      className="input-field tabular-nums"
                    />
                  </div>
                  <div className="sm:col-span-3">
                    <label className="flex items-center gap-2 text-xs text-slate-700 dark:text-slate-300">
                      <input
                        type="checkbox"
                        checked={useLiveAi}
                        disabled={!caps?.live_ai_available}
                        onChange={(e) => setUseLiveAi(e.target.checked)}
                        className="rounded border-slate-300 text-indigo-600"
                      />
                      <span>
                        Use governed Live AI inference{" "}
                        {!caps?.live_ai_available && (
                          <span className="text-slate-500">
                            (Disabled on server — deterministic engine is always available)
                          </span>
                        )}
                      </span>
                    </label>
                  </div>
                </div>
              )}
            </div>

            {runError && (
              <div className="mt-4">
                <ErrorState title="Optimization failed" message={runError} />
              </div>
            )}

            <div className="mt-5 flex justify-end">
              <button type="submit" disabled={running || !canRun} className="btn-primary">
                {running ? "Optimizing..." : "Run Optimization"}
              </button>
            </div>
          </form>

          {result && dec && (
            <div className="space-y-5">
              <SuccessBanner
                message={`Decision ${dec.decision_id} completed (${result.cache_hit ? "cache hit" : "freshly computed"}).`}
              />

              <div className="flex flex-wrap items-center gap-2">
                <SourceBadge
                  kind={result.execution_mode === "live_ai" ? "live_ai" : "deterministic"}
                />
                {result.cache_hit && <SourceBadge kind="cache" />}
                <SourceBadge
                  kind={dec.validation_passed ? "success" : "danger"}
                  label={dec.validation_passed ? "Validation Passed" : "Rejected"}
                />
                <span className="text-xs text-slate-500 dark:text-slate-400">
                  Provider: <code>{dec.provider_used}</code>
                </span>
              </div>

              <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
                <MetricCard label="Total Budget" value={fmtCurrency(dec.budget_usd)} />
                <MetricCard
                  label="Allocated"
                  value={fmtCurrency(dec.budget_usd - dec.unallocated_budget_usd)}
                  tone="indigo"
                />
                <MetricCard
                  label="Unallocated"
                  value={fmtCurrency(dec.unallocated_budget_usd)}
                  tone={dec.unallocated_budget_usd > 0 ? "amber" : "default"}
                />
                <MetricCard
                  label="Projected Outcomes"
                  value={fmtNumber(dec.projected_outcomes)}
                  sublabel={
                    dec.projected_net_value_usd != null
                      ? `Net value: ${fmtCurrency(dec.projected_net_value_usd)}`
                      : undefined
                  }
                  tone="emerald"
                />
              </div>

              <div className="card overflow-hidden">
                <div className="border-b border-slate-200 px-5 py-3.5 dark:border-slate-800">
                  <h3 className="text-sm font-semibold text-slate-900 dark:text-white">
                    Recommended Allocations ({dec.allocations.length})
                  </h3>
                </div>
                <div className="overflow-x-auto">
                  <table className="w-full text-left text-sm">
                    <thead className="bg-slate-50 text-xs uppercase text-slate-500 dark:bg-slate-800/50 dark:text-slate-400">
                      <tr>
                        <th className="px-5 py-2.5">Ad Variant</th>
                        <th className="px-5 py-2.5">Scope</th>
                        <th className="px-5 py-2.5 text-right">Allocation (USD)</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                      {dec.allocations.length === 0 ? (
                        <tr>
                          <td colSpan={3} className="px-5 py-6 text-center text-xs text-slate-500">
                            No eligible placements funded; budget retained as unallocated.
                          </td>
                        </tr>
                      ) : (
                        dec.allocations.map((a, idx) => (
                          <tr key={idx}>
                            <td className="px-5 py-3 font-mono text-xs">{a.ad_variant_id}</td>
                            <td className="px-5 py-3 font-mono text-xs">{a.scope?.scope_id ?? "—"}</td>
                            <td className="px-5 py-3 text-right font-semibold tabular-nums">
                              {fmtCurrency(a.allocation_usd)}
                            </td>
                          </tr>
                        ))
                      )}
                    </tbody>
                  </table>
                </div>
              </div>

              <div className="card p-5">
                <h3 className="text-sm font-semibold text-slate-900 dark:text-white">Rationale</h3>
                <p className="mt-2 whitespace-pre-wrap text-sm text-slate-600 dark:text-slate-300">
                  {dec.rationale}
                </p>
                {dec.rejected_candidates && dec.rejected_candidates.length > 0 && (
                  <details className="mt-4">
                    <summary className="cursor-pointer text-xs font-medium text-slate-600 hover:text-slate-900 dark:text-slate-400 dark:hover:text-white">
                      View rejected candidates ({dec.rejected_candidates.length})
                    </summary>
                    <pre className="mt-2 overflow-x-auto rounded-lg bg-slate-50 p-3 text-xs text-slate-700 dark:bg-slate-950 dark:text-slate-300">
                      {JSON.stringify(dec.rejected_candidates, null, 2)}
                    </pre>
                  </details>
                )}
              </div>
            </div>
          )}
        </div>
      )}
    </>
  );
}

export default function OptimizerPage() {
  return (
    <AuthShell>
      <OptimizerContent />
    </AuthShell>
  );
}
