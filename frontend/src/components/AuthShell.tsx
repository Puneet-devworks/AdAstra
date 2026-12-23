"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { apiClient, ApiClientError } from "@/services/apiClient";
import type { AuthMeResponse } from "@/types/api";

const NAV_ITEMS = [
  { label: "Overview", href: "/dashboard" },
  { label: "Campaigns", href: "/campaigns" },
  { label: "AI Optimizer", href: "/optimizer" },
  { label: "Creative Intelligence", href: "/creatives" },
  { label: "Experiments", href: "/experiments" },
  { label: "Reports", href: "/reports" },
  { label: "Settings", href: "/settings" },
];

export function AuthShell({ children }: { children: React.ReactNode }) {
  const router = useRouter();
  const pathname = usePathname();
  const [auth, setAuth] = useState<AuthMeResponse | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let active = true;
    apiClient
      .getAuthMe()
      .then((res) => {
        if (!active) return;
        if (!res.authenticated) {
          router.replace("/login");
          return;
        }
        if (res.needs_onboarding) {
          router.replace("/onboarding");
          return;
        }
        apiClient.setWorkspaceId(res.active_workspace_id ?? null);
        setAuth(res);
        setLoading(false);
      })
      .catch((err: unknown) => {
        if (!active) return;
        if (err instanceof ApiClientError && err.status === 401) {
          router.replace("/login");
          return;
        }
        setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [router]);

  async function handleSwitchWorkspace(workspaceId: string) {
    try {
      await apiClient.switchWorkspace(workspaceId);
      apiClient.setWorkspaceId(workspaceId);
      const updated = await apiClient.getAuthMe();
      setAuth(updated);
    } catch {
      // handled by workspace selector state
    }
  }

  async function handleLogout() {
    try {
      const res = await apiClient.logout();
      apiClient.setWorkspaceId(null);
      window.location.href = res.logout_url || "/login";
    } catch {
      router.replace("/login");
    }
  }

  if (loading) {
    return (
      <div className="flex min-h-screen items-center justify-center text-sm text-slate-500">
        Verifying workspace session...
      </div>
    );
  }

  return (
    <div className="flex min-h-screen bg-slate-50 text-slate-900">
      <aside className="flex w-64 flex-col justify-between border-r border-slate-200 bg-white p-4">
        <div>
          <div className="mb-4 px-2">
            <span className="text-base font-semibold tracking-tight">AdAstra</span>
            <p className="text-xs text-slate-500">Marketing Intelligence</p>
          </div>

          {auth && auth.workspaces.length > 0 && (
            <div className="mb-4 px-2">
              <label className="block text-[11px] font-medium uppercase tracking-wider text-slate-400">
                Workspace
              </label>
              <select
                aria-label="Active workspace"
                value={auth.active_workspace_id ?? ""}
                onChange={(e) => handleSwitchWorkspace(e.target.value)}
                className="mt-1 w-full rounded border border-slate-200 bg-white px-2 py-1.5 text-xs font-medium"
              >
                {auth.workspaces.map(({ workspace, role }) => (
                  <option key={workspace.workspace_id} value={workspace.workspace_id}>
                    {workspace.name} ({role})
                  </option>
                ))}
              </select>
            </div>
          )}

          <nav className="space-y-1">
            {NAV_ITEMS.map((item) => {
              const active = pathname === item.href || pathname.startsWith(`${item.href}/`);
              return (
                <Link
                  key={item.href}
                  href={item.href}
                  className={`block rounded px-2.5 py-1.5 text-sm ${
                    active ? "bg-slate-900 font-medium text-white" : "text-slate-600 hover:bg-slate-100"
                  }`}
                >
                  {item.label}
                </Link>
              );
            })}
          </nav>
        </div>

        <div className="border-t border-slate-200 pt-3">
          {auth?.user && (
            <div className="mb-2 px-2">
              <p className="truncate text-xs font-medium text-slate-800">
                {auth.user.display_name || auth.user.email}
              </p>
              <p className="truncate text-[11px] text-slate-500">
                {auth.user.email} · {auth.active_role ?? "Member"}
              </p>
            </div>
          )}
          <button
            type="button"
            onClick={handleLogout}
            className="w-full rounded border border-slate-200 px-2.5 py-1.5 text-left text-xs font-medium text-slate-700 hover:bg-slate-100"
          >
            Sign out
          </button>
        </div>
      </aside>

      <div className="flex-1">{children}</div>
    </div>
  );
}
