"use client";

import { useState } from "react";
import { apiClient } from "@/services/apiClient";

export default function LoginPage() {
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function handleLogin(signup = false) {
    setBusy(true);
    setError(null);
    try {
      const { authorization_url } = await apiClient.initiateLogin(signup);
      window.location.href = authorization_url;
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to start sign-in flow.");
      setBusy(false);
    }
  }

  return (
    <main className="flex min-h-screen items-center justify-center bg-slate-50 p-6 dark:bg-slate-950">
      <div className="card w-full max-w-md p-8">
        <div className="mb-6 flex items-center gap-3">
          <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-indigo-600 text-lg font-bold text-white shadow-sm">
            A
          </div>
          <div>
            <h1 className="text-xl font-semibold tracking-tight text-slate-900 dark:text-white">
              AdAstra
            </h1>
            <p className="text-xs text-slate-500 dark:text-slate-400">
              AI Marketing Intelligence & Optimization
            </p>
          </div>
        </div>

        <h2 className="text-lg font-semibold text-slate-900 dark:text-white">
          Sign in to your workspace
        </h2>
        <p className="mt-1.5 text-sm text-slate-600 dark:text-slate-400">
          Use your Solutioneers account to access campaigns, optimizations, and reports securely.
        </p>

        {error && (
          <div
            role="alert"
            className="mt-4 rounded-lg border border-rose-200 bg-rose-50 p-3 text-xs text-rose-700 dark:border-rose-900 dark:bg-rose-950/40 dark:text-rose-200"
          >
            {error}
          </div>
        )}

        <div className="mt-6 space-y-3">
          <button
            type="button"
            disabled={busy}
            onClick={() => handleLogin(false)}
            className="btn-primary w-full py-2.5"
          >
            {busy ? "Redirecting..." : "Continue with Solutioneers Auth"}
          </button>
          <button
            type="button"
            disabled={busy}
            onClick={() => handleLogin(true)}
            className="btn-secondary w-full py-2.5"
          >
            Create an Account
          </button>
        </div>
      </div>
    </main>
  );
}
