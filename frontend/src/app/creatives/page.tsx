"use client";

import { useEffect, useState } from "react";
import { AuthShell, useAuth } from "@/components/AuthShell";
import {
  EmptyState,
  ErrorState,
  LoadingState,
  PageHeader,
  SourceBadge,
} from "@/components/ui/States";
import { apiClient } from "@/services/apiClient";

function CreativesContent() {
  const { workspaceVersion } = useAuth();
  const [observations, setObservations] = useState<Array<Record<string, unknown>>>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  async function load() {
    setLoading(true);
    setError(null);
    try {
      const res = await apiClient.listCreatives();
      setObservations(res.observations ?? []);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to load creative observations.");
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
        title="Creatives"
        subtitle="Creative asset observations, provenance tracking, and media inspection evidence."
      />

      {loading ? (
        <LoadingState />
      ) : error ? (
        <ErrorState message={error} onRetry={load} />
      ) : observations.length === 0 ? (
        <EmptyState
          title="No creative observations recorded"
          description="Creative observations appear here once synthetic demo data or inspected creative assets are loaded in this workspace."
        />
      ) : (
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-3">
          {observations.map((obs, idx) => {
            const source = String(obs.source_type ?? obs.source ?? "fixture_observation");
            const badgeKind =
              source.includes("live") ? "live_ai" : source.includes("fixture") ? "demo" : "deterministic";
            return (
              <div key={String(obs.observation_id ?? idx)} className="card flex flex-col justify-between p-5">
                <div>
                  <div className="flex items-start justify-between gap-2">
                    <span className="truncate font-mono text-xs font-medium text-slate-600 dark:text-slate-300">
                      {String(obs.media_path ?? obs.asset_id ?? obs.ad_variant_id ?? `Asset ${idx + 1}`)}
                    </span>
                    <SourceBadge
                      kind={badgeKind}
                      label={source.replace(/_/g, " ")}
                    />
                  </div>
                  <p className="mt-3 text-sm text-slate-700 dark:text-slate-200">
                    {String(obs.observation ?? obs.summary ?? "No observation text.")}
                  </p>
                </div>
                <div className="mt-4 flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 pt-3 text-xs text-slate-500 dark:border-slate-800 dark:text-slate-400">
                  <span>{String(obs.model_used ?? obs.provider ?? "Local Fixture")}</span>
                  {obs.created_at ? (
                    <span>{String(obs.created_at).slice(0, 10)}</span>
                  ) : null}
                </div>
              </div>
            );
          })}
        </div>
      )}
    </>
  );
}

export default function CreativesPage() {
  return (
    <AuthShell>
      <CreativesContent />
    </AuthShell>
  );
}
