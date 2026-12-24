"use client";

import { useEffect, useState } from "react";
import { AuthShell, useAuth } from "@/components/AuthShell";
import { SettingsTabs } from "@/components/SettingsTabs";
import {
  ErrorState,
  LoadingState,
  PageHeader,
  PermissionDeniedState,
  SourceBadge,
  SuccessBanner,
} from "@/components/ui/States";
import { apiClient } from "@/services/apiClient";
import type { WorkspaceRole } from "@/types/api";

function WorkspaceSettingsContent() {
  const { workspaceId, workspaceVersion, hasRole, role, refreshAuth } = useAuth();
  const [members, setMembers] = useState<Array<Record<string, unknown>>>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);

  const [inviteEmail, setInviteEmail] = useState("");
  const [inviteRole, setInviteRole] = useState<WorkspaceRole>("Analyst");
  const [inviteToken, setInviteToken] = useState<string | null>(null);
  const [newWsName, setNewWsName] = useState("");
  const [busy, setBusy] = useState(false);

  const canManage = hasRole("Admin");

  async function load() {
    if (!workspaceId) return;
    setLoading(true);
    setError(null);
    try {
      const res = await apiClient.listWorkspaceMembers(workspaceId);
      setMembers(res);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to load workspace members.");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [workspaceId, workspaceVersion]);

  async function handleInvite(e: React.FormEvent) {
    e.preventDefault();
    if (!workspaceId || !inviteEmail.trim()) return;
    setBusy(true);
    setError(null);
    setSuccess(null);
    try {
      const res = await apiClient.createInvitation(workspaceId, inviteEmail.trim(), inviteRole);
      setInviteToken(res.invite_token);
      setInviteEmail("");
      setSuccess("Invitation created. Share the one-time token securely with the member.");
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to create invitation.");
    } finally {
      setBusy(false);
    }
  }

  async function handleRoleChange(userId: string, nextRole: WorkspaceRole) {
    if (!workspaceId) return;
    setError(null);
    setSuccess(null);
    try {
      await apiClient.updateMemberRole(workspaceId, userId, nextRole);
      setSuccess("Member role updated.");
      load();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to update role.");
    }
  }

  async function handleCreateWorkspace(e: React.FormEvent) {
    e.preventDefault();
    if (!newWsName.trim()) return;
    setBusy(true);
    setError(null);
    try {
      const created = await apiClient.createWorkspace(newWsName.trim());
      apiClient.setWorkspaceId(created.workspace.workspace_id);
      setNewWsName("");
      await refreshAuth();
      setSuccess(`Workspace "${created.workspace.name}" created and activated.`);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to create workspace.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <PageHeader
        title="Settings"
        subtitle="Manage mandatory safety guardrails, data imports, AI governance, and workspace access."
      />
      <SettingsTabs />

      <div className="space-y-6">
        {success && <SuccessBanner message={success} onDismiss={() => setSuccess(null)} />}
        {error && <ErrorState message={error} onRetry={load} />}

        {canManage ? (
          <form onSubmit={handleInvite} className="card p-5">
            <h2 className="text-sm font-semibold text-slate-900 dark:text-white">
              Invite Member
            </h2>
            <div className="mt-4 grid grid-cols-1 gap-4 sm:grid-cols-3">
              <div>
                <label htmlFor="inv-email" className="mb-1 block text-xs font-medium text-slate-700 dark:text-slate-300">
                  Email Address
                </label>
                <input
                  id="inv-email"
                  type="email"
                  required
                  value={inviteEmail}
                  onChange={(e) => setInviteEmail(e.target.value)}
                  placeholder="teammate@company.com"
                  className="input-field"
                />
              </div>
              <div>
                <label htmlFor="inv-role" className="mb-1 block text-xs font-medium text-slate-700 dark:text-slate-300">
                  Role
                </label>
                <select
                  id="inv-role"
                  value={inviteRole}
                  onChange={(e) => setInviteRole(e.target.value as WorkspaceRole)}
                  className="input-field"
                >
                  <option value="Viewer">Viewer</option>
                  <option value="Analyst">Analyst</option>
                  <option value="Admin">Admin</option>
                  {role === "Owner" && <option value="Owner">Owner</option>}
                </select>
              </div>
              <div className="flex items-end">
                <button type="submit" disabled={busy} className="btn-primary w-full">
                  Create Invitation
                </button>
              </div>
            </div>
            {inviteToken && (
              <div className="mt-3 rounded-lg border border-indigo-200 bg-indigo-50 p-3 text-xs text-indigo-900 dark:border-indigo-900 dark:bg-indigo-950/40 dark:text-indigo-200">
                Invite token (shown once): <code className="select-all font-mono">{inviteToken}</code>
              </div>
            )}
          </form>
        ) : (
          <PermissionDeniedState requiredRole="Admin" currentRole={role} />
        )}

        <div className="card overflow-hidden">
          <div className="border-b border-slate-200 px-5 py-3.5 dark:border-slate-800">
            <h2 className="text-sm font-semibold text-slate-900 dark:text-white">
              Workspace Members ({members.length})
            </h2>
          </div>
          {loading ? (
            <div className="p-5"><LoadingState /></div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead className="bg-slate-50 text-xs uppercase text-slate-500 dark:bg-slate-800/50 dark:text-slate-400">
                  <tr>
                    <th className="px-5 py-2.5">Member</th>
                    <th className="px-5 py-2.5">Email</th>
                    <th className="px-5 py-2.5">Role</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                  {members.map((m, i) => {
                    const uid = String(m.user_id ?? i);
                    const mRole = String(m.role ?? "Viewer") as WorkspaceRole;
                    return (
                      <tr key={uid}>
                        <td className="px-5 py-3 font-medium">
                          {String(m.display_name || m.email || uid)}
                        </td>
                        <td className="px-5 py-3 text-slate-500">{String(m.email ?? "—")}</td>
                        <td className="px-5 py-3">
                          {canManage && (mRole !== "Owner" || role === "Owner") ? (
                            <select
                              aria-label={`Role for ${String(m.email ?? uid)}`}
                              value={mRole}
                              onChange={(e) => handleRoleChange(uid, e.target.value as WorkspaceRole)}
                              className="input-field w-auto py-1 text-xs"
                            >
                              <option value="Viewer">Viewer</option>
                              <option value="Analyst">Analyst</option>
                              <option value="Admin">Admin</option>
                              {role === "Owner" && <option value="Owner">Owner</option>}
                            </select>
                          ) : (
                            <SourceBadge kind="neutral" label={mRole} />
                          )}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </div>

        <form onSubmit={handleCreateWorkspace} className="card p-5">
          <h2 className="text-sm font-semibold text-slate-900 dark:text-white">
            Create New Workspace
          </h2>
          <div className="mt-3 flex flex-col gap-3 sm:flex-row">
            <input
              type="text"
              required
              minLength={2}
              value={newWsName}
              onChange={(e) => setNewWsName(e.target.value)}
              placeholder="Regional Marketing Team"
              className="input-field flex-1"
            />
            <button type="submit" disabled={busy} className="btn-secondary shrink-0">
              Create Workspace
            </button>
          </div>
        </form>
      </div>
    </>
  );
}

export default function SettingsWorkspacePage() {
  return (
    <AuthShell>
      <WorkspaceSettingsContent />
    </AuthShell>
  );
}
