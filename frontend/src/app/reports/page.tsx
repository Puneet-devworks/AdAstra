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
import type { ReportSummaryResponse } from "@/types/api";

function ReportsContent() {
  const { workspaceVersion } = useAuth();
  const [data, setData] = useState<ReportSummaryResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  async function load() {
    setLoading(true);
    setError(null);
    try {
      const res = await apiClient.getReports(50);
      setData(res);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to load reports.");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [workspaceVersion]);

  const reportTypes: Array<{
    type: "performance" | "optimization" | "experiment" | "audit";
    title: string;
    desc: string;
  }> = [
    { type: "performance", title: "Performance Report", desc: "Campaign spend, outcomes, and efficiency trends." },
    { type: "optimization", title: "Optimization Decisions", desc: "Allocations, unallocated budgets, and validation results." },
    { type: "experiment", title: "Experiment Report", desc: "A/B comparisons, constraints, and feasibility records." },
    { type: "audit", title: "AI & Governance Audit", desc: "Inference ledger, quotas, and provenance records." },
  ];

  return (
    <>
      <PageHeader
        title="Reports"
        subtitle="Decision history, audit records, and downloadable CSV/PDF exports."
      />

      {loading ? (
        <LoadingState />
      ) : error ? (
        <ErrorState message={error} onRetry={load} />
      ) : (
        <div className="space-y-6">
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
            {reportTypes.map((r) => (
              <div key={r.type} className="card flex flex-col justify-between p-5">
                <div>
                  <h2 className="text-sm font-semibold text-slate-900 dark:text-white">{r.title}</h2>
                  <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">{r.desc}</p>
                </div>
                <div className="mt-4 flex gap-2">
                  <a
                    href={apiClient.getReportExportUrl(r.type, "csv")}
                    className="btn-secondary flex-1 py-1.5 text-xs"
                  >
                    CSV
                  </a>
                  <a
                    href={apiClient.getReportExportUrl(r.type, "pdf")}
                    className="btn-primary flex-1 py-1.5 text-xs"
                  >
                    PDF
                  </a>
                </div>
              </div>
            ))}
          </div>

          {!data || data.decisions.length === 0 ? (
            <EmptyState
              title="No optimization decisions yet"
              description="Run an optimization to populate decision history and exportable reports."
            />
          ) : (
            <div className="card overflow-hidden">
              <div className="border-b border-slate-200 px-5 py-3.5 dark:border-slate-800">
                <h2 className="text-sm font-semibold text-slate-900 dark:text-white">
                  Recent Decision History ({data.decisions.length})
                </h2>
              </div>
              <div className="overflow-x-auto">
                <table className="w-full text-left text-sm">
                  <thead className="bg-slate-50 text-xs uppercase text-slate-500 dark:bg-slate-800/50 dark:text-slate-400">
                    <tr>
                      <th className="px-5 py-2.5">Decision ID</th>
                      <th className="px-5 py-2.5">Campaign</th>
                      <th className="px-5 py-2.5">Mode</th>
                      <th className="px-5 py-2.5 text-right">Budget</th>
                      <th className="px-5 py-2.5">Validation</th>
                      <th className="px-5 py-2.5">Date</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                    {data.decisions.map((d) => (
                      <tr key={d.decision_id}>
                        <td className="px-5 py-3 font-mono text-xs">{d.decision_id}</td>
                        <td className="px-5 py-3">{d.campaign_id}</td>
                        <td className="px-5 py-3">
                          <SourceBadge
                            kind={d.execution_mode === "live_ai" ? "live_ai" : "deterministic"}
                          />
                        </td>
                        <td className="px-5 py-3 text-right tabular-nums">{fmtCurrency(d.budget_usd)}</td>
                        <td className="px-5 py-3">
                          <SourceBadge
                            kind={d.validation_passed ? "success" : "danger"}
                            label={d.validation_passed ? "Passed" : "Rejected"}
                          />
                        </td>
                        <td className="px-5 py-3 text-xs text-slate-500">{d.created_at.slice(0, 10)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </div>
      )}
    </>
  );
}

export default function ReportsPage() {
  return (
    <AuthShell>
      <ReportsContent />
    </AuthShell>
  );
}
