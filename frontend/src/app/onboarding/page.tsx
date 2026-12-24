"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { apiClient } from "@/services/apiClient";

export default function OnboardingPage() {
  const router = useRouter();
  const [name, setName] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function handleCreate(e: React.FormEvent) {
    e.preventDefault();
    if (!name.trim()) return;
    setBusy(true);
    setError(null);
    try {
      const res = await apiClient.createWorkspace(name.trim());
      apiClient.setWorkspaceId(res.workspace.workspace_id);
      router.replace("/dashboard");
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to create workspace.");
      setBusy(false);
    }
  }

  return (
    <main className="flex min-h-screen items-center justify-center bg-slate-50 p-6 dark:bg-slate-950">
      <div className="card w-full max-w-md p-8">
        <div className="mb-6 flex items-center gap-3">
          <img
            src="/logo.png"
            alt="AdAstra logo"
            className="h-10 w-10 object-contain dark:brightness-0 dark:invert"
          />
          <span className="text-xl font-semibold tracking-tight text-slate-900 dark:text-white">
            AdAstra
          </span>
        </div>

        <h1 className="text-xl font-semibold tracking-tight text-slate-900 dark:text-white">
          Create your workspace
        </h1>
        <p className="mt-1.5 text-sm text-slate-600 dark:text-slate-400">
          Set up an isolated workspace for your team&apos;s campaigns, guardrails, and optimization decisions.
        </p>

        {error && (
          <div
            role="alert"
            className="mt-4 rounded-lg border border-rose-200 bg-rose-50 p-3 text-xs text-rose-700 dark:border-rose-900 dark:bg-rose-950/40 dark:text-rose-200"
          >
            {error}
          </div>
        )}

        <form onSubmit={handleCreate} className="mt-6 space-y-4">
          <div>
            <label htmlFor="ws-name" className="mb-1 block text-xs font-medium text-slate-700 dark:text-slate-300">
              Workspace Name
            </label>
            <input
              id="ws-name"
              type="text"
              required
              minLength={2}
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="Acme Growth Team"
              className="input-field"
            />
          </div>
          <button type="submit" disabled={busy} className="btn-primary w-full py-2.5">
            {busy ? "Creating Workspace..." : "Create Workspace & Continue"}
          </button>
        </form>
      </div>
    </main>
  );
}
