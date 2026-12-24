"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { AuthShell, useAuth } from "@/components/AuthShell";
import {
  EmptyState,
  ErrorState,
  fmtCurrency,
  LoadingState,
  PageHeader,
  SourceBadge,
} from "@/components/ui/States";
import { apiClient } from "@/services/apiClient";
import type { Campaign } from "@/types/api";

function CampaignsContent() {
  const { workspaceVersion } = useAuth();
  const [campaigns, setCampaigns] = useState<Campaign[]>([]);
  const [selected, setSelected] = useState<Campaign | null>(null);
  const [scopes, setScopes] = useState<Array<Record<string, unknown>>>([]);
  const [ads, setAds] = useState<Array<Record<string, unknown>>>([]);
  const [loading, setLoading] = useState(true);
  const [detailLoading, setDetailLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function load() {
    setLoading(true);
    setError(null);
    try {
      const res = await apiClient.listCampaigns();
      setCampaigns(res.campaigns);
      if (res.campaigns.length > 0 && !selected) {
        selectCampaign(res.campaigns[0]);
      }
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to load campaigns.");
    } finally {
      setLoading(false);
    }
  }

  async function selectCampaign(c: Campaign) {
    setSelected(c);
    setDetailLoading(true);
    try {
      const [sc, ad] = await Promise.all([
        apiClient.getCampaignScopes(c.campaign_id),
        apiClient.getCampaignAds(c.campaign_id),
      ]);
      setScopes(sc);
      setAds(ad);
    } catch {
      setScopes([]);
      setAds([]);
    } finally {
      setDetailLoading(false);
    }
  }

  useEffect(() => {
    setSelected(null);
    load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [workspaceVersion]);

  return (
    <>
      <PageHeader
        title="Campaigns"
        subtitle="Inspect campaign objectives, delivery scopes, spending caps, and ad variants."
        actions={
          <Link href="/settings/data-sources" className="btn-secondary text-xs">
            Import CSV Data
          </Link>
        }
      />

      {loading ? (
        <LoadingState />
      ) : error ? (
        <ErrorState message={error} onRetry={load} />
      ) : campaigns.length === 0 ? (
        <EmptyState
          title="No campaigns found"
          description="Import campaign performance CSV files in Settings → Data Sources to get started."
          action={
            <Link href="/settings/data-sources" className="btn-primary text-xs">
              Import Campaigns
            </Link>
          }
        />
      ) : (
        <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
          <div className="space-y-3 lg:col-span-1">
            {campaigns.map((c) => {
              const isSelected = selected?.campaign_id === c.campaign_id;
              return (
                <button
                  key={c.campaign_id}
                  type="button"
                  onClick={() => selectCampaign(c)}
                  className={`card w-full p-4 text-left transition ${
                    isSelected
                      ? "border-indigo-500 ring-1 ring-indigo-500"
                      : "hover:border-slate-300 dark:hover:border-slate-700"
                  }`}
                >
                  <div className="flex items-start justify-between gap-2">
                    <h3 className="text-sm font-semibold text-slate-900 dark:text-white">
                      {c.title}
                    </h3>
                    <SourceBadge
                      kind={c.status === "active" ? "success" : "neutral"}
                      label={c.status}
                    />
                  </div>
                  <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
                    Objective: <span className="font-medium">{c.objective.replace(/_/g, " ")}</span>
                  </p>
                  <p className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">
                    Guardrail: {c.secondary_metric} {c.secondary_operator} {c.secondary_limit_pct}%
                  </p>
                </button>
              );
            })}
          </div>

          <div className="space-y-6 lg:col-span-2">
            {selected && (
              <>
                <div className="card p-5">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div>
                      <h2 className="text-base font-semibold text-slate-900 dark:text-white">
                        {selected.title}
                      </h2>
                      <p className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">
                        ID: <code>{selected.campaign_id}</code> · Success event:{" "}
                        <strong>{selected.success_event}</strong>
                      </p>
                    </div>
                    <Link href="/optimizer" className="btn-primary text-xs">
                      Optimize Campaign
                    </Link>
                  </div>
                  {selected.brief_content && (
                    <p className="mt-3 text-sm text-slate-600 dark:text-slate-300">
                      {selected.brief_content}
                    </p>
                  )}
                </div>

                {detailLoading ? (
                  <LoadingState />
                ) : (
                  <>
                    <div className="card overflow-hidden">
                      <div className="border-b border-slate-200 px-5 py-3.5 dark:border-slate-800">
                        <h3 className="text-sm font-semibold text-slate-900 dark:text-white">
                          Delivery Scopes ({scopes.length})
                        </h3>
                      </div>
                      <div className="overflow-x-auto">
                        <table className="w-full text-left text-sm">
                          <thead className="bg-slate-50 text-xs uppercase text-slate-500 dark:bg-slate-800/50 dark:text-slate-400">
                            <tr>
                              <th className="px-5 py-2.5">Scope</th>
                              <th className="px-5 py-2.5">Max Spend</th>
                              <th className="px-5 py-2.5">Min Block</th>
                              <th className="px-5 py-2.5">Eligibility</th>
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                            {scopes.length === 0 ? (
                              <tr>
                                <td colSpan={4} className="px-5 py-6 text-center text-xs text-slate-500">
                                  No scopes configured for this campaign.
                                </td>
                              </tr>
                            ) : (
                              scopes.map((sc, i) => (
                                <tr key={String(sc.scope_id ?? i)}>
                                  <td className="px-5 py-3 font-medium text-slate-900 dark:text-white">
                                    {String(sc.label ?? sc.scope_id)}
                                  </td>
                                  <td className="px-5 py-3 tabular-nums">
                                    {fmtCurrency(Number(sc.max_spend_usd ?? 0))}
                                  </td>
                                  <td className="px-5 py-3 tabular-nums">
                                    {fmtCurrency(Number(sc.min_booking_usd ?? 0))}
                                  </td>
                                  <td className="px-5 py-3">
                                    <SourceBadge
                                      kind={sc.eligible === false || sc.eligible === 0 ? "danger" : "success"}
                                      label={sc.eligible === false || sc.eligible === 0 ? "Ineligible" : "Eligible"}
                                    />
                                  </td>
                                </tr>
                              ))
                            )}
                          </tbody>
                        </table>
                      </div>
                    </div>

                    <div className="card overflow-hidden">
                      <div className="border-b border-slate-200 px-5 py-3.5 dark:border-slate-800">
                        <h3 className="text-sm font-semibold text-slate-900 dark:text-white">
                          Ad Variants ({ads.length})
                        </h3>
                      </div>
                      <div className="overflow-x-auto">
                        <table className="w-full text-left text-sm">
                          <thead className="bg-slate-50 text-xs uppercase text-slate-500 dark:bg-slate-800/50 dark:text-slate-400">
                            <tr>
                              <th className="px-5 py-2.5">Ad ID</th>
                              <th className="px-5 py-2.5">Headline</th>
                              <th className="px-5 py-2.5">Ownership</th>
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                            {ads.length === 0 ? (
                              <tr>
                                <td colSpan={3} className="px-5 py-6 text-center text-xs text-slate-500">
                                  No ad variants found for this campaign.
                                </td>
                              </tr>
                            ) : (
                              ads.map((ad, i) => (
                                <tr key={String(ad.ad_variant_id ?? i)}>
                                  <td className="px-5 py-3 font-mono text-xs">{String(ad.ad_variant_id)}</td>
                                  <td className="px-5 py-3 text-slate-700 dark:text-slate-300">
                                    {String(ad.headline ?? ad.title ?? "—")}
                                  </td>
                                  <td className="px-5 py-3">
                                    <SourceBadge
                                      kind={ad.ownership === "peer" ? "warning" : "neutral"}
                                      label={String(ad.ownership ?? "owned")}
                                    />
                                  </td>
                                </tr>
                              ))
                            )}
                          </tbody>
                        </table>
                      </div>
                    </div>
                  </>
                )}
              </>
            )}
          </div>
        </div>
      )}
    </>
  );
}

export default function CampaignsPage() {
  return (
    <AuthShell>
      <CampaignsContent />
    </AuthShell>
  );
}
