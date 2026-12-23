"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { apiClient } from "@/services/apiClient";

function CallbackHandler() {
  const router = useRouter();
  const params = useSearchParams();
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const code = params.get("code");
    const state = params.get("state");
    if (!code || !state) {
      setError("Missing OIDC authorization code or state parameter.");
      return;
    }

    apiClient
      .completeOidcCallback(code, state)
      .then((me) => {
        if (me.needs_onboarding) {
          router.replace("/onboarding");
        } else {
          apiClient.setWorkspaceId(me.active_workspace_id ?? null);
          router.replace("/dashboard");
        }
      })
      .catch((err: unknown) => {
        setError(err instanceof Error ? err.message : "OIDC callback failed.");
      });
  }, [params, router]);

  return (
    <main className="flex min-h-screen items-center justify-center bg-slate-50 p-6 font-sans">
      <div className="w-full max-w-md rounded-lg border border-slate-200 bg-white p-6 text-center shadow-sm">
        {error ? (
          <>
            <h1 className="text-lg font-semibold text-red-700">Authentication Failed</h1>
            <p className="mt-2 text-sm text-slate-600">{error}</p>
            <button
              type="button"
              onClick={() => router.replace("/login")}
              className="mt-4 rounded bg-slate-900 px-4 py-2 text-xs font-medium text-white"
            >
              Return to Sign In
            </button>
          </>
        ) : (
          <p className="text-sm text-slate-600">Completing secure OIDC sign-in...</p>
        )}
      </div>
    </main>
  );
}

export default function AuthCallbackPage() {
  return (
    <Suspense
      fallback={
        <main className="flex min-h-screen items-center justify-center text-sm text-slate-500">
          Completing sign-in...
        </main>
      }
    >
      <CallbackHandler />
    </Suspense>
  );
}
