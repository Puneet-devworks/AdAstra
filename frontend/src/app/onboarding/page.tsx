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
    <main className="flex min-h-screen items-center justify-center bg-slate-50 p-6 font-sans">
      <div className="w-full max-w-md rounded-lg border border-slate-200 bg-white p-8 shadow-sm">
        <h1 className="text-2xl font-semibold tracking-tight text-slate-900">
          Create Your Workspace
        </h1>
        <p className="mt-2 text-sm text-slate-600">
          Set up an isolated AdAstra workspace for your team&apos;s campaigns, guardrails, and optimizations.
        </p>

        {error && (
          <div className="mt-4 rounded border border-red-200 bg-red-50 p-3 text-xs text-red-700">
            {error}
          </div>
        )}

        <form onSubmit={handleCreate} className="mt-6 space-y-4">
          <div>
            <label htmlFor="ws-name" className="block text-xs font-medium text-slate-700">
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
              className="mt-1 w-full rounded border border-slate-300 px-3 py-2 text-sm"
            />
          </div>
          <button
            type="submit"
            disabled={busy}
            className="w-full rounded bg-slate-900 px-4 py-2.5 text-sm font-medium text-white hover:bg-slate-800 disabled:opacity-50"
          >
            {busy ? "Creating Workspace..." : "Create Workspace & Continue"}
          </button>
        </form>
      </div>
    </main>
  );
}
