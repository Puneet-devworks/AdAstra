"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { apiClient } from "@/services/apiClient";

function sanitizeOAuthError(code: string, description: string | null): string {
  const safeCode = code.replace(/[^a-zA-Z0-9_.\-:]/g, "").slice(0, 64) || "oauth_error";
  if (description) {
    const trimmed = description.replace(/[\r\n\t]+/g, " ").trim().slice(0, 200);
    if (trimmed) return `${trimmed} (${safeCode})`;
  }
  const friendly: Record<string, string> = {
    access_denied: "Sign-in was canceled or access was denied.",
    invalid_request: "The authentication request could not be completed.",
    unauthorized_client: "This application is not authorized for the requested flow.",
    server_error: "The authentication service encountered an error. Please try again.",
    temporarily_unavailable: "The authentication service is temporarily unavailable.",
  };
  return friendly[safeCode] ?? `Authentication failed (${safeCode}).`;
}

function CallbackHandler() {
  const router = useRouter();
  const params = useSearchParams();
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    // Check OAuth error responses BEFORE checking for missing code/state
    const oauthError = params.get("error");
    if (oauthError) {
      setError(sanitizeOAuthError(oauthError, params.get("error_description")));
      return;
    }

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
    <main className="flex min-h-screen items-center justify-center bg-slate-50 p-6 dark:bg-slate-950">
      <div className="card w-full max-w-md p-6 text-center">
        {error ? (
          <>
            <h1 className="text-lg font-semibold text-rose-700 dark:text-rose-300">
              Authentication Failed
            </h1>
            <p className="mt-2 text-sm text-slate-600 dark:text-slate-300">{error}</p>
            <button
              type="button"
              onClick={() => router.replace("/login")}
              className="btn-primary mt-5 text-xs"
            >
              Return to Sign In
            </button>
          </>
        ) : (
          <p className="text-sm text-slate-600 dark:text-slate-300">
            Completing secure sign-in via SecureFlow...
          </p>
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
