"use client";

import { useEffect, useState } from "react";
import { AuthShell, useAuth } from "@/components/AuthShell";
import {
  EmptyState,
  ErrorState,
  fmtCurrency,
  LoadingState,
  PageHeader,
  SourceBadge,
} from "@/components/ui/States";
import { apiClient } from "@/services/apiClient";

function ExperimentsContent() {
  const { workspaceVersion, hasRole } = useAuth();
  const [comparisons, setComparisons] = useState<Array<Record<string, unknown>>>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [budget, setBudget] = useState("250");
  const [asOf, setAsOf] = useState("2026-03-10");
  const [campaignId, setCampaignId] = useState("camp_a");
  const [evalResult, setEvalResult] = useState<Record<string, unknown> | null>(null);
  const [evalBusy, setEvalBusy] = useState(false);
  const [evalError, setEvalError] = useState<string | null>(null);

  async function load() {
    setLoading(true);
    setError(null);
    try {
      const res = await apiClient.listExperiments();
      setComparisons(res.comparisons ?? []);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to load experiments.");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [workspaceVersion]);

  async function handleEvaluate(e: React.FormEvent) {
    e.preventDefault();
    setEvalBusy(true);
    setEvalError(null);
    try {
      const res = await apiClient.evaluateExperiment({
        campaign_id: campaignId,
        as_of: asOf,
        test_budget_usd: Number(budget),
      });
      setEvalResult(res);
    } catch (err: unknown) {
      setEvalError(err instanceof Error ? err.message : "Feasibility check failed.");
    } finally {
      setEvalBusy(false);
    }
  }

  return (
    <>
      <PageHeader
        title="Experiments"
        subtitle="Completed A/B comparisons and budget/deadline feasibility evaluation."
      />

      <div className="space-y-6">
        <form onSubmit={handleEvaluate} className="card p-5">
          <h2 className="text-sm font-semibold text-slate-900 dark:text-white">
            Evaluate Experiment Feasibility
          </h2>
          <p className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">
            Verify whether proposed test budget and settlement deadline fit available inventory.
          </p>
          <div className="mt-4 grid grid-cols-1 gap-4 sm:grid-cols-4">
            <div>
              <label htmlFor="exp-camp" className="mb-1 block text-xs font-medium text-slate-700 dark:text-slate-300">
                Campaign ID
              </label>
              <input
                id="exp-camp"
                value={campaignId}
                onChange={(e) => setCampaignId(e.target.value)}
                className="input-field"
                required
              />
            </div>
            <div>
              <label htmlFor="exp-budget" className="mb-1 block text-xs font-medium text-slate-700 dark:text-slate-300">
                Test Budget (USD)
              </label>
              <input
                id="exp-budget"
                type="number"
                min={1}
                step="any"
                value={budget}
                onChange={(e) => setBudget(e.target.value)}
                className="input-field tabular-nums"
                required
              />
            </div>
            <div>
              <label htmlFor="exp-asof" className="mb-1 block text-xs font-medium text-slate-700 dark:text-slate-300">
                Cutoff Date
              </label>
              <input
                id="exp-asof"
                type="date"
                value={asOf}
                onChange={(e) => setAsOf(e.target.value)}
                className="input-field"
                required
              />
            </div>
            <div className="flex items-end">
              <button type="submit" disabled={evalBusy || !hasRole("Analyst")} className="btn-primary w-full">
                {evalBusy ? "Checking..." : "Check Feasibility"}
              </button>
            </div>
          </div>
          {evalError && <div className="mt-3"><ErrorState message={evalError} /></div>}
          {evalResult && (
            <div className="mt-4 rounded-lg border border-slate-200 bg-slate-50 p-4 dark:border-slate-800 dark:bg-slate-950/60">
              <div className="flex flex-wrap items-center gap-2">
                <SourceBadge
                  kind={evalResult.feasible ? "success" : "warning"}
                  label={evalResult.feasible ? "Feasible" : "Needs Review"}
                />
                {evalResult.test_budget_usd != null && (
                  <span className="text-xs text-slate-600 dark:text-slate-300">
                    Budget: {fmtCurrency(Number(evalResult.test_budget_usd))}
                  </span>
                )}
              </div>
              <pre className="mt-2 overflow-x-auto text-xs text-slate-700 dark:text-slate-300">
                {JSON.stringify(evalResult, null, 2)}
              </pre>
            </div>
          )}
        </form>

        {loading ? (
          <LoadingState />
        ) : error ? (
          <ErrorState message={error} onRetry={load} />
        ) : comparisons.length === 0 ? (
          <EmptyState
            title="No A/B comparisons recorded"
            description="Completed experiments imported into this workspace will appear here."
          />
        ) : (
          <div className="card overflow-hidden">
            <div className="border-b border-slate-200 px-5 py-3.5 dark:border-slate-800">
              <h2 className="text-sm font-semibold text-slate-900 dark:text-white">
                Recorded Comparisons ({comparisons.length})
              </h2>
            </div>
            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead className="bg-slate-50 text-xs uppercase text-slate-500 dark:bg-slate-800/50 dark:text-slate-400">
                  <tr>
                    <th className="px-5 py-2.5">Comparison ID</th>
                    <th className="px-5 py-2.5">Status</th>
                    <th className="px-5 py-2.5">Varied Element</th>
                    <th className="px-5 py-2.5">Reported At</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                  {comparisons.map((cmp, idx) => (
                    <tr key={String(cmp.comparison_id ?? idx)}>
                      <td className="px-5 py-3 font-mono text-xs">{String(cmp.comparison_id)}</td>
                      <td className="px-5 py-3">
                        <SourceBadge
                          kind={cmp.status === "analyzed" ? "success" : "neutral"}
                          label={String(cmp.status ?? "recorded")}
                        />
                      </td>
                      <td className="px-5 py-3 text-slate-700 dark:text-slate-300">
                        {String(cmp.varied_element ?? cmp.description ?? "—")}
                      </td>
                      <td className="px-5 py-3 text-xs text-slate-500">
                        {String(cmp.reported_at ?? "—").slice(0, 10)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}
      </div>
    </>
  );
}

export default function ExperimentsPage() {
  return (
    <AuthShell>
      <ExperimentsContent />
    </AuthShell>
  );
}
