"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import React, { createContext, useContext, useEffect, useState } from "react";
import { apiClient, ApiClientError } from "@/services/apiClient";
import type { AuthMeResponse, WorkspaceRole } from "@/types/api";

interface AuthContextValue {
  auth: AuthMeResponse | null;
  workspaceId: string | null;
  role: WorkspaceRole | null;
  workspaceVersion: number;
  refreshAuth: () => Promise<void>;
  hasRole: (minRole: WorkspaceRole) => boolean;
}

const ROLE_ORDER: Record<WorkspaceRole, number> = {
  Viewer: 1,
  Analyst: 2,
  Admin: 3,
  Owner: 4,
};

const AuthContext = createContext<AuthContextValue>({
  auth: null,
  workspaceId: null,
  role: null,
  workspaceVersion: 0,
  refreshAuth: async () => {},
  hasRole: () => false,
});

export function useAuth(): AuthContextValue {
  return useContext(AuthContext);
}

const PRIMARY_NAV = [
  { label: "Overview", href: "/dashboard", icon: "M3 12l2-2m0 0l7-7 7 7M5 10v10a1 1 0 001 1h3m10-11l2 2m-2-2v10a1 1 0 01-1 1h-3m-6 0a1 1 0 001-1v-4a1 1 0 011-1h2a1 1 0 011 1v4a1 1 0 001 1m-6 0h6" },
  { label: "Campaigns", href: "/campaigns", icon: "M11 5.882V19.24a1.76 1.76 0 01-3.417.592l-2.147-6.15M18 13a3 3 0 100-6M5.436 13.683A4.001 4.001 0 017 6h1.832c4.1 0 7.625-1.234 9.168-3v14c-1.543-1.766-5.067-3-9.168-3H7a3.988 3.988 0 01-1.564-.317z" },
  { label: "Optimizer", href: "/optimizer", icon: "M13 10V3L4 14h7v7l9-11h-7z" },
  { label: "Creatives", href: "/creatives", icon: "M4 16l4.586-4.586a2 2 0 012.828 0L16 16m-2-2l1.586-1.586a2 2 0 012.828 0L20 14m-6-6h.01M6 20h12a2 2 0 002-2V6a2 2 0 00-2-2H6a2 2 0 00-2 2v12a2 2 0 002 2z" },
  { label: "Experiments", href: "/experiments", icon: "M9 3v2m6-2v2M9 19v2m6-2v2M5 9H3m2 6H3m18-6h-2m2 6h-2M7 19h10a2 2 0 002-2V7a2 2 0 00-2-2H7a2 2 0 00-2 2v10a2 2 0 002 2zM9 9h6v6H9V9z" },
  { label: "Reports", href: "/reports", icon: "M9 17v-2m3 2v-4m3 4v-6m2 10H7a2 2 0 01-2-2V5a2 2 0 012-2h5.586a1 1 0 01.707.293l5.414 5.414a1 1 0 01.293.707V19a2 2 0 01-2 2z" },
];

const SETTINGS_NAV = {
  label: "Settings",
  href: "/settings",
  icon: "M10.325 4.317c.426-1.756 2.924-1.756 3.35 0a1.724 1.724 0 002.573 1.066c1.543-.94 3.31.826 2.37 2.37a1.724 1.724 0 001.065 2.572c1.756.426 1.756 2.924 0 3.35a1.724 1.724 0 00-1.066 2.573c.94 1.543-.826 3.31-2.37 2.37a1.724 1.724 0 00-2.572 1.065c-.426 1.756-2.924 1.756-3.35 0a1.724 1.724 0 00-2.573-1.066c-1.543.94-3.31-.826-2.37-2.37a1.724 1.724 0 00-1.065-2.572c-1.756-.426-1.756-2.924 0-3.35a1.724 1.724 0 001.066-2.573c-.94-1.543.826-3.31 2.37-2.37.996.608 2.296.07 2.572-1.065z",
};

export function AuthShell({ children }: { children: React.ReactNode }) {
  const router = useRouter();
  const pathname = usePathname();
  const [auth, setAuth] = useState<AuthMeResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [mobileOpen, setMobileOpen] = useState(false);
  const [dark, setDark] = useState(false);
  const [workspaceVersion, setWorkspaceVersion] = useState(0);
  const [sessionError, setSessionError] = useState<string | null>(null);

  useEffect(() => {
    if (typeof window === "undefined") return;
    const saved = window.localStorage.getItem("adastra_theme");
    const isDark =
      saved === "dark" ||
      (!saved && window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches);
    setDark(isDark);
    document.documentElement.classList.toggle("dark", isDark);
  }, []);

  function toggleTheme() {
    const next = !dark;
    setDark(next);
    if (typeof window !== "undefined") {
      document.documentElement.classList.toggle("dark", next);
      window.localStorage.setItem("adastra_theme", next ? "dark" : "light");
    }
  }

  async function refreshAuth() {
    try {
      const res = await apiClient.getAuthMe();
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
      setSessionError(null);
      setLoading(false);
    } catch (err: unknown) {
      if (err instanceof ApiClientError && err.status === 401) {
        router.replace("/login");
        return;
      }
      setSessionError(err instanceof Error ? err.message : "Unable to verify session.");
      setLoading(false);
    }
  }

  useEffect(() => {
    refreshAuth();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function handleSwitchWorkspace(workspaceId: string) {
    try {
      await apiClient.switchWorkspace(workspaceId);
      apiClient.setWorkspaceId(workspaceId);
      const updated = await apiClient.getAuthMe();
      setAuth(updated);
      setWorkspaceVersion((v) => v + 1);
      setMobileOpen(false);
    } catch (err: unknown) {
      setSessionError(err instanceof Error ? err.message : "Failed to switch workspace.");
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

  const activeRole = auth?.active_role ?? null;
  const hasRole = (minRole: WorkspaceRole) =>
    activeRole ? ROLE_ORDER[activeRole] >= ROLE_ORDER[minRole] : false;

  if (loading) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-slate-50 dark:bg-slate-950">
        <div className="flex flex-col items-center gap-3 text-sm text-slate-500 dark:text-slate-400">
          <div className="h-6 w-6 animate-spin rounded-full border-2 border-[#183e55] border-t-transparent dark:border-[#7db3d1]" />
          <span>Loading workspace...</span>
        </div>
      </div>
    );
  }

  // Fail closed: never render protected workspace content without a verified session.
  if (!auth || !auth.authenticated) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-slate-50 p-6 dark:bg-slate-950">
        <div role="alert" className="card w-full max-w-md p-8 text-center">
          <div className="mx-auto mb-4 flex h-11 w-11 items-center justify-center rounded-full bg-rose-50 text-rose-600 dark:bg-rose-950/60 dark:text-rose-300">
            <svg className="h-5 w-5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
              <path strokeLinecap="round" strokeLinejoin="round" d="M12 9v2m0 4h.01M5.07 19h13.86c1.54 0 2.5-1.67 1.73-3L13.73 4c-.77-1.33-2.69-1.33-3.46 0L3.34 16c-.77 1.33.19 3 1.73 3z" />
            </svg>
          </div>
          <h1 className="text-lg font-semibold text-slate-900 dark:text-white">
            Unable to verify session
          </h1>
          <p className="mt-2 text-sm text-slate-600 dark:text-slate-400">
            {sessionError ?? "The authentication service is temporarily unavailable. Please try again."}
          </p>
          <div className="mt-6 flex flex-col gap-2.5 sm:flex-row sm:justify-center">
            <button
              type="button"
              onClick={() => {
                setLoading(true);
                setSessionError(null);
                refreshAuth();
              }}
              className="btn-primary text-sm"
            >
              Retry
            </button>
            <Link href="/login" className="btn-secondary text-sm">
              Return to Sign In
            </Link>
          </div>
        </div>
      </div>
    );
  }

  const sidebarContent = (
    <div className="flex h-full flex-col justify-between">
      <div>
        <div className="mb-5 flex items-center justify-between px-2">
          <Link href="/dashboard" className="flex items-center gap-2.5">
            <img
              src="/logo.png"
              alt="AdAstra logo"
              className="h-8 w-8 object-contain dark:brightness-0 dark:invert"
            />
            <div>
              <span className="block text-sm font-semibold tracking-tight text-slate-900 dark:text-white">
                AdAstra
              </span>
              <span className="block text-[11px] text-slate-500 dark:text-slate-400">
                Marketing Intelligence
              </span>
            </div>
          </Link>
          <button
            type="button"
            onClick={toggleTheme}
            aria-label={dark ? "Switch to light theme" : "Switch to dark theme"}
            className="rounded-lg p-1.5 text-slate-500 hover:bg-slate-100 dark:text-slate-400 dark:hover:bg-slate-800"
          >
            {dark ? (
              <svg className="h-4 w-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
                <path strokeLinecap="round" strokeLinejoin="round" d="M12 3v1m0 16v1m9-9h-1M4 12H3m15.364 6.364l-.707-.707M6.343 6.343l-.707-.707m12.728 0l-.707.707M6.343 17.657l-.707.707M16 12a4 4 0 11-8 0 4 4 0 018 0z" />
              </svg>
            ) : (
              <svg className="h-4 w-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
                <path strokeLinecap="round" strokeLinejoin="round" d="M20.354 15.354A9 9 0 018.646 3.646 9.003 9.003 0 0012 21a9.003 9.003 0 008.354-5.646z" />
              </svg>
            )}
          </button>
        </div>

        {auth && auth.workspaces.length > 0 && (
          <div className="mb-5 px-2">
            <label
              htmlFor="ws-selector"
              className="block text-[11px] font-semibold uppercase tracking-wider text-slate-400 dark:text-slate-500"
            >
              Workspace
            </label>
            <select
              id="ws-selector"
              aria-label="Active workspace"
              value={auth.active_workspace_id ?? ""}
              onChange={(e) => handleSwitchWorkspace(e.target.value)}
              className="input-field mt-1.5 py-1.5 text-xs font-medium"
            >
              {auth.workspaces.map(({ workspace, role }) => (
                <option key={workspace.workspace_id} value={workspace.workspace_id}>
                  {workspace.name} ({role})
                </option>
              ))}
            </select>
          </div>
        )}

        <nav aria-label="Primary navigation" className="space-y-1">
          {PRIMARY_NAV.map((item) => {
            const active = pathname === item.href || pathname.startsWith(`${item.href}/`);
            return (
              <Link
                key={item.href}
                href={item.href}
                onClick={() => setMobileOpen(false)}
                className={`flex items-center gap-2.5 rounded-lg px-2.5 py-2 text-sm font-medium transition ${
                  active
                    ? "bg-[#183e55] text-white shadow-sm dark:bg-[#245a7a]"
                    : "text-slate-600 hover:bg-slate-100 hover:text-slate-900 dark:text-slate-300 dark:hover:bg-slate-800/80 dark:hover:text-white"
                }`}
              >
                <svg className="h-4 w-4 shrink-0" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={1.75}>
                  <path strokeLinecap="round" strokeLinejoin="round" d={item.icon} />
                </svg>
                {item.label}
              </Link>
            );
          })}
        </nav>

        <div className="my-4 border-t border-slate-200 dark:border-slate-800" />

        <nav aria-label="Settings navigation" className="space-y-1">
          {(() => {
            const active =
              pathname === SETTINGS_NAV.href ||
              pathname.startsWith(`${SETTINGS_NAV.href}/`);
            return (
              <Link
                href={SETTINGS_NAV.href}
                onClick={() => setMobileOpen(false)}
                className={`flex items-center gap-2.5 rounded-lg px-2.5 py-2 text-sm font-medium transition ${
                  active
                    ? "bg-[#183e55] text-white shadow-sm dark:bg-[#245a7a]"
                    : "text-slate-600 hover:bg-slate-100 hover:text-slate-900 dark:text-slate-300 dark:hover:bg-slate-800/80 dark:hover:text-white"
                }`}
              >
                <svg className="h-4 w-4 shrink-0" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={1.75}>
                  <path strokeLinecap="round" strokeLinejoin="round" d={SETTINGS_NAV.icon} />
                </svg>
                {SETTINGS_NAV.label}
              </Link>
            );
          })()}
        </nav>
      </div>

      <div className="border-t border-slate-200 pt-3 dark:border-slate-800">
        {auth?.user && (
          <div className="mb-3 flex items-center gap-2.5 px-2">
            <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-slate-200 text-xs font-semibold text-slate-700 dark:bg-slate-700 dark:text-slate-200">
              {(auth.user.display_name || auth.user.email || "U").slice(0, 1).toUpperCase()}
            </div>
            <div className="min-w-0 flex-1">
              <p className="truncate text-xs font-semibold text-slate-900 dark:text-white">
                {auth.user.display_name || auth.user.email}
              </p>
              <p className="truncate text-[11px] text-slate-500 dark:text-slate-400">
                {auth.active_role ?? "Member"}
              </p>
            </div>
          </div>
        )}
        <button
          type="button"
          onClick={handleLogout}
          className="btn-secondary w-full justify-start py-1.5 text-xs"
        >
          Sign out
        </button>
      </div>
    </div>
  );

  return (
    <AuthContext.Provider
      value={{
        auth,
        workspaceId: auth?.active_workspace_id ?? null,
        role: activeRole,
        workspaceVersion,
        refreshAuth,
        hasRole,
      }}
    >
      <div className="flex min-h-screen bg-slate-50 text-slate-900 dark:bg-slate-950 dark:text-slate-100">
        {/* Desktop Sidebar */}
        <aside className="hidden w-64 shrink-0 border-r border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900 lg:block">
          <div className="sticky top-4 flex h-[calc(100vh-2rem)] flex-col">
            {sidebarContent}
          </div>
        </aside>

        {/* Mobile Drawer */}
        {mobileOpen && (
          <div className="fixed inset-0 z-50 flex lg:hidden">
            <div
              className="fixed inset-0 bg-slate-900/50 backdrop-blur-sm"
              onClick={() => setMobileOpen(false)}
            />
            <aside className="relative z-10 w-64 bg-white p-4 shadow-xl dark:bg-slate-900">
              {sidebarContent}
            </aside>
          </div>
        )}

        <div className="flex min-w-0 flex-1 flex-col">
          {/* Mobile Header */}
          <header className="sticky top-0 z-30 flex items-center justify-between border-b border-slate-200 bg-white px-4 py-3 dark:border-slate-800 dark:bg-slate-900 lg:hidden">
            <button
              type="button"
              onClick={() => setMobileOpen(true)}
              aria-label="Open navigation menu"
              className="rounded-lg p-1.5 text-slate-600 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800"
            >
              <svg className="h-5 w-5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
                <path strokeLinecap="round" strokeLinejoin="round" d="M4 6h16M4 12h16M4 18h16" />
              </svg>
            </button>
            <span className="text-sm font-semibold text-slate-900 dark:text-white">AdAstra</span>
            <button
              type="button"
              onClick={toggleTheme}
              aria-label={dark ? "Switch to light theme" : "Switch to dark theme"}
              className="rounded-lg p-1.5 text-slate-600 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800"
            >
              {dark ? "☀" : "☾"}
            </button>
          </header>

          {sessionError && (
            <div
              role="alert"
              className="mx-4 mt-4 rounded-lg border border-rose-200 bg-rose-50 px-4 py-2 text-xs text-rose-800 dark:border-rose-900 dark:bg-rose-950/40 dark:text-rose-200 lg:mx-8"
            >
              {sessionError}
            </div>
          )}

          <main className="mx-auto w-full max-w-7xl flex-1 px-4 py-6 sm:px-6 lg:px-8">
            {children}
          </main>
        </div>
      </div>
    </AuthContext.Provider>
  );
}
