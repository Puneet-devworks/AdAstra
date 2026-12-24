"use client";

import { useEffect, useState } from "react";
import { AuthShell, useAuth } from "@/components/AuthShell";
import { SettingsTabs } from "@/components/SettingsTabs";
import {
  EmptyState,
  ErrorState,
  LoadingState,
  PageHeader,
  PermissionDeniedState,
  SourceBadge,
  SuccessBanner,
} from "@/components/ui/States";
import { apiClient } from "@/services/apiClient";

function DataSourcesContent() {
  const { workspaceVersion, hasRole, role } = useAuth();
  const [imports, setImports] = useState<Array<Record<string, unknown>>>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [datasetType, setDatasetType] = useState("campaigns");
  const [csvText, setCsvText] = useState("");
  const [busy, setBusy] = useState(false);
  const [success, setSuccess] = useState<string | null>(null);
  const [importError, setImportError] = useState<string | null>(null);

  const canImport = hasRole("Analyst");

  async function load() {
    setLoading(true);
    setError(null);
    try {
      const res = await apiClient.listImportHistory(50);
      setImports(res.imports ?? []);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to load import history.");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [workspaceVersion]);

  async function handleDownloadTemplate() {
    try {
      const text = await apiClient.getImportTemplate();
      const blob = new Blob([text], { type: "text/csv;charset=utf-8" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = "adastra_template.csv";
      a.click();
      URL.revokeObjectURL(url);
    } catch (err: unknown) {
      setImportError(err instanceof Error ? err.message : "Failed to download CSV template.");
    }
  }

  async function handleSubmit(dryRun: boolean) {
    if (!csvText.trim()) return;
    setBusy(true);
    setImportError(null);
    setSuccess(null);
    try {
      const res = await apiClient.importDataSourceCsv({
        dataset_type: datasetType,
        csv_text: csvText,
        dry_run: dryRun,
      });
      setSuccess(
        dryRun
          ? `Validation succeeded: ${JSON.stringify(res.rows_validated ?? res.status ?? "OK")}`
          : "CSV data imported successfully into workspace."
      );
      if (!dryRun) {
        setCsvText("");
        load();
      }
    } catch (err: unknown) {
      setImportError(err instanceof Error ? err.message : "CSV import failed.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <PageHeader
        title="Settings"
        subtitle="Manage mandatory safety guardrails, data imports, AI governance, and workspace access."
      />
      <SettingsTabs />

      <div className="space-y-6">
        {!canImport && <PermissionDeniedState requiredRole="Analyst" currentRole={role} />}
        {success && <SuccessBanner message={success} onDismiss={() => setSuccess(null)} />}

        <div className="card p-5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 className="text-sm font-semibold text-slate-900 dark:text-white">
                Import CSV Evidence
              </h2>
              <p className="text-xs text-slate-500 dark:text-slate-400">
                Validate and persist campaign, delivery, outcome, or secondary metric CSV rows.
              </p>
            </div>
            <button type="button" onClick={handleDownloadTemplate} className="btn-secondary text-xs">
              Download CSV Template
            </button>
          </div>

          <div className="mt-4 grid grid-cols-1 gap-4 sm:grid-cols-3">
            <div>
              <label htmlFor="ds-type" className="mb-1 block text-xs font-medium text-slate-700 dark:text-slate-300">
                Dataset Type
              </label>
              <select
                id="ds-type"
                value={datasetType}
                onChange={(e) => setDatasetType(e.target.value)}
                className="input-field"
              >
                <option value="campaigns">Campaigns</option>
                <option value="scopes">Delivery Scopes</option>
                <option value="ads">Ad Variants</option>
                <option value="outcome_reports">Outcome Reports</option>
                <option value="secondary_reports">Secondary Metric Reports</option>
              </select>
            </div>
          </div>

          <div className="mt-4">
            <label htmlFor="ds-csv" className="mb-1 block text-xs font-medium text-slate-700 dark:text-slate-300">
              CSV Content
            </label>
            <textarea
              id="ds-csv"
              rows={5}
              value={csvText}
              onChange={(e) => setCsvText(e.target.value)}
              placeholder="Paste CSV rows with header line..."
              className="input-field font-mono text-xs"
            />
          </div>

          {importError && <div className="mt-3"><ErrorState message={importError} /></div>}

          <div className="mt-4 flex flex-wrap justify-end gap-2">
            <button
              type="button"
              disabled={busy || !canImport || !csvText.trim()}
              onClick={() => handleSubmit(true)}
              className="btn-secondary text-xs"
            >
              Validate Preview
            </button>
            <button
              type="button"
              disabled={busy || !canImport || !csvText.trim()}
              onClick={() => handleSubmit(false)}
              className="btn-primary text-xs"
            >
              {busy ? "Importing..." : "Import CSV"}
            </button>
          </div>
        </div>

        {loading ? (
          <LoadingState />
        ) : error ? (
          <ErrorState message={error} onRetry={load} />
        ) : imports.length === 0 ? (
          <EmptyState
            title="No import history yet"
            description="Completed CSV imports will appear here for auditing."
          />
        ) : (
          <div className="card overflow-hidden">
            <div className="border-b border-slate-200 px-5 py-3.5 dark:border-slate-800">
              <h2 className="text-sm font-semibold text-slate-900 dark:text-white">
                Import History ({imports.length})
              </h2>
            </div>
            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead className="bg-slate-50 text-xs uppercase text-slate-500 dark:bg-slate-800/50 dark:text-slate-400">
                  <tr>
                    <th className="px-5 py-2.5">Import ID</th>
                    <th className="px-5 py-2.5">Type</th>
                    <th className="px-5 py-2.5">Rows</th>
                    <th className="px-5 py-2.5">Status</th>
                    <th className="px-5 py-2.5">Date</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                  {imports.map((imp, i) => (
                    <tr key={String(imp.import_id ?? i)}>
                      <td className="px-5 py-3 font-mono text-xs">{String(imp.import_id ?? "—")}</td>
                      <td className="px-5 py-3">{String(imp.dataset_type ?? imp.kind ?? "csv")}</td>
                      <td className="px-5 py-3 tabular-nums">{String(imp.row_count ?? imp.rows_imported ?? "—")}</td>
                      <td className="px-5 py-3">
                        <SourceBadge
                          kind={imp.status === "failed" ? "danger" : "success"}
                          label={String(imp.status ?? "imported")}
                        />
                      </td>
                      <td className="px-5 py-3 text-xs text-slate-500">
                        {String(imp.created_at ?? "—").slice(0, 10)}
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

export default function SettingsDataSourcesPage() {
  return (
    <AuthShell>
      <DataSourcesContent />
    </AuthShell>
  );
}
