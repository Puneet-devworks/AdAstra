"use client";

import Link from "next/link";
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
      setError(err instanceof Error ? err.message : "Failed to start OIDC login.");
      setBusy(false);
    }
  }

  return (
    <main className="flex min-h-screen items-center justify-center bg-slate-50 p-6 font-sans">
      <div className="w-full max-w-md rounded-lg border border-slate-200 bg-white p-8 shadow-sm">
        <h1 className="text-2xl font-semibold tracking-tight text-slate-900">Sign in to AdAstra</h1>
        <p className="mt-2 text-sm text-slate-600">
          Authenticate via Solutioneers Identity (OIDC + PKCE) to access your marketing workspaces.
        </p>

        {error && (
          <div className="mt-4 rounded border border-red-200 bg-red-50 p-3 text-xs text-red-700">
            {error}
          </div>
        )}

        <div className="mt-6 space-y-3">
          <button
            type="button"
            disabled={busy}
            onClick={() => handleLogin(false)}
            className="w-full rounded bg-slate-900 px-4 py-2.5 text-sm font-medium text-white hover:bg-slate-800 disabled:opacity-50"
          >
            {busy ? "Redirecting..." : "Continue with Solutioneers Auth"}
          </button>
          <button
            type="button"
            disabled={busy}
            onClick={() => handleLogin(true)}
            className="w-full rounded border border-slate-300 bg-white px-4 py-2.5 text-sm font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50"
          >
            Create an Account
          </button>
        </div>

        <p className="mt-6 text-center text-xs text-slate-500">
          Client ID: <code>adastra-web</code> ·{" "}
          <Link href="/architecture" className="underline">
            Architecture
          </Link>
        </p>
      </div>
    </main>
  );
}
