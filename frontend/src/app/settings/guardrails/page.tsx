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
import type { GuardrailConfig } from "@/types/api";

function GuardrailsContent() {
  const { workspaceVersion, hasRole, role } = useAuth();
  const [guardrails, setGuardrails] = useState<GuardrailConfig[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);

  const canEdit = hasRole("Admin");

  async function load() {
    setLoading(true);
    setError(null);
    try {
      const res = await apiClient.listGuardrails();
      setGuardrails(res.guardrails ?? []);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to load guardrails.");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [workspaceVersion]);

  async function toggleGuardrail(g: GuardrailConfig) {
    if (g.locked || !canEdit) return;
    setBusyId(g.guardrail_id);
    setError(null);
    setSuccess(null);
    try {
      const updated = await apiClient.updateGuardrail(g.guardrail_id, {
        enabled: !g.enabled,
      });
      setGuardrails((prev) =>
        prev.map((item) => (item.guardrail_id === g.guardrail_id ? updated : item))
      );
      setSuccess(`Guardrail "${g.name}" ${updated.enabled ? "enabled" : "disabled"}.`);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to update guardrail.");
    } finally {
      setBusyId(null);
    }
  }

  return (
    <>
      <PageHeader
        title="Settings"
        subtitle="Manage mandatory safety guardrails, data imports, AI governance, and workspace access."
      />
      <SettingsTabs />

      {!canEdit && <div className="mb-4"><PermissionDeniedState requiredRole="Admin" currentRole={role} /></div>}
      {success && <SuccessBanner message={success} onDismiss={() => setSuccess(null)} />}

      {loading ? (
        <LoadingState />
      ) : error ? (
        <ErrorState message={error} onRetry={load} />
      ) : guardrails.length === 0 ? (
        <EmptyState
          title="No guardrails configured"
          description="Mandatory guardrails initialize automatically for each workspace."
        />
      ) : (
        <div className="space-y-3">
          {guardrails.map((g) => (
            <div key={g.guardrail_id} className="card flex flex-col gap-3 p-5 sm:flex-row sm:items-center sm:justify-between">
              <div>
                <div className="flex flex-wrap items-center gap-2">
                  <h3 className="text-sm font-semibold text-slate-900 dark:text-white">
                    {g.name}
                  </h3>
                  {g.locked ? (
                    <SourceBadge kind="warning" label="Mandatory · Locked" />
                  ) : (
                    <SourceBadge
                      kind={g.enabled ? "success" : "neutral"}
                      label={g.enabled ? "Enabled" : "Disabled"}
                    />
                  )}
                </div>
                <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">{g.description}</p>
              </div>
              <button
                type="button"
                disabled={g.locked || !canEdit || busyId === g.guardrail_id}
                onClick={() => toggleGuardrail(g)}
                className="btn-secondary shrink-0 text-xs"
              >
                {g.locked ? "Locked" : g.enabled ? "Disable" : "Enable"}
              </button>
            </div>
          ))}
        </div>
      )}
    </>
  );
}

export default function SettingsGuardrailsPage() {
  return (
    <AuthShell>
      <GuardrailsContent />
    </AuthShell>
  );
}
