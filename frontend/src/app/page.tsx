"use client";

import { useEffect, useState } from "react";
import { apiClient, ApiClientError } from "@/services/apiClient";
import Link from "next/link";

const CAPABILITIES = [
  {
    title: "Constraint-Safe Budget Optimization",
    description:
      "Allocate campaign spend across placements for lowest cost per outcome, maximum confirmed outcomes, or net economic value while respecting shared caps and indivisible bookings.",
  },
  {
    title: "Deterministic Guardrails",
    description:
      "Enforce mandatory eligibility rules, evidence cutoff dates, secondary metric limits, and non-bypassable safety policies on every optimization run.",
  },
  {
    title: "Creative Intelligence",
    description:
      "Track creative asset observations with clear provenance, separating verified local fixtures from optional governed model inspections.",
  },
  {
    title: "Experiment Feasibility",
    description:
      "Evaluate proposed A/B comparisons against available test budget, delivery inventory, and settlement deadlines before committing spend.",
  },
  {
    title: "Isolated Team Workspaces",
    description:
      "Organize campaigns, imports, guardrails, and optimization decisions in tenant-scoped workspaces protected by role-based access control.",
  },
  {
    title: "Auditable Reports & Exports",
    description:
      "Review full decision rationales, validation outcomes, and export performance, optimization, experiment, and audit reports as CSV or PDF.",
  },
];

const WORKFLOW = [
  {
    step: "01",
    title: "Import & validate evidence",
    description:
      "Upload campaign, scope, ad variant, and outcome CSV data with strict schema and cutoff validation.",
  },
  {
    step: "02",
    title: "Configure guardrails & objectives",
    description:
      "Set your target objective, budget, and secondary metric thresholds while mandatory safety rules remain locked.",
  },
  {
    step: "03",
    title: "Optimize & export decisions",
    description:
      "Generate reproducible allocations with transparent rationales and share audit-ready CSV or PDF reports.",
  },
];

type Session = "checking" | "member" | "guest" | "unavailable";

export default function HomePage() {
  const [session, setSession] = useState<Session>("checking");

  useEffect(() => {
    let version = 0;
    async function checkSession() {
      const request = ++version;
      try {
        const { authenticated } = await apiClient.getAuthMe();
        if (request === version) setSession(authenticated ? "member" : "guest");
      } catch (error) {
        if (request === version) {
          setSession(error instanceof ApiClientError && error.status === 401 ? "guest" : "unavailable");
        }
      }
    }

    function onPageShow(event: PageTransitionEvent) {
      if (event.persisted) void checkSession();
    }

    void checkSession();
    window.addEventListener("pageshow", onPageShow);
    window.addEventListener("focus", checkSession);
    return () => {
      version++;
      window.removeEventListener("pageshow", onPageShow);
      window.removeEventListener("focus", checkSession);
    };
  }, []);

  function workspaceLink(classes: string) {
    if (session === "checking") {
      return <span aria-hidden="true" className={`invisible btn-primary ${classes}`}>Dashboard</span>;
    }
    return (
      <Link href="/dashboard" className={`btn-primary ${classes}`}>
        {session === "member" ? "Dashboard" : "Open workspace"}
      </Link>
    );
  }

  return (
    <div className="min-h-screen bg-slate-50 text-slate-900 dark:bg-slate-950 dark:text-slate-100">
      {/* Header */}
      <header className="sticky top-0 z-20 border-b border-slate-200/80 bg-white/90 backdrop-blur dark:border-slate-800 dark:bg-slate-900/90">
        <div className="mx-auto flex max-w-6xl items-center justify-between px-4 py-4 sm:px-6 lg:px-8">
          <Link href="/" className="flex items-center gap-2.5">
            <img
              src="/logo.png"
              alt="AdAstra logo"
              className="h-9 w-9 object-contain dark:brightness-0 dark:invert"
            />
            <div className="leading-tight">
              <span className="block text-base font-semibold tracking-tight text-slate-900 dark:text-white">
                AdAstra
              </span>
              <span className="block text-[11px] text-slate-500 dark:text-slate-400">
                Marketing Intelligence
              </span>
            </div>
          </Link>

          <nav aria-label="Landing navigation" className="flex items-center gap-2 sm:gap-3">
            {session === "guest" ? (
              <>
                <Link href="/login" className="btn-secondary text-xs sm:text-sm">
                  Sign In
                </Link>
                <Link href="/login" className="btn-primary text-xs sm:text-sm">
                  Get Started
                </Link>
              </>
            ) : (
              workspaceLink("text-xs sm:text-sm")
            )}
          </nav>
        </div>
      </header>

      <main>
        {/* Hero */}
        <section className="mx-auto max-w-6xl px-4 pb-16 pt-16 text-center sm:px-6 sm:pt-24 lg:px-8">
          <span className="inline-flex items-center rounded-full bg-[#eef4f8] px-3 py-1 text-xs font-medium text-[#183e55] ring-1 ring-inset ring-[#c5d7e3] dark:bg-[#183e55]/40 dark:text-[#b7d3e4] dark:ring-[#245a7a]">
            AI Marketing Intelligence &amp; Campaign Optimization
          </span>
          <h1 className="mx-auto mt-6 max-w-3xl text-4xl font-semibold tracking-tight text-slate-900 dark:text-white sm:text-5xl">
            Optimize campaign budgets with deterministic guardrails.
          </h1>
          <p className="mx-auto mt-5 max-w-2xl text-base leading-relaxed text-slate-600 dark:text-slate-300 sm:text-lg">
            AdAstra helps marketing teams allocate spend across campaigns, evaluate experiment
            feasibility, and export audit-ready decisions—all inside isolated, role-governed
            workspaces.
          </p>
          <div className="mt-8 flex flex-col items-center justify-center gap-3 sm:flex-row">
            {session === "guest" ? (
              <>
                <Link href="/login" className="btn-primary w-full px-6 py-3 text-sm sm:w-auto">
                  Get Started
                </Link>
                <Link href="/login" className="btn-secondary w-full px-6 py-3 text-sm sm:w-auto">
                  Sign In to Workspace
                </Link>
              </>
            ) : (
              workspaceLink("w-full px-6 py-3 text-sm sm:w-auto")
            )}
          </div>
        </section>

        {/* Capabilities */}
        <section className="border-t border-slate-200 bg-white py-16 dark:border-slate-800 dark:bg-slate-900/40 sm:py-20">
          <div className="mx-auto max-w-6xl px-4 sm:px-6 lg:px-8">
            <div className="mx-auto max-w-2xl text-center">
              <h2 className="text-2xl font-semibold tracking-tight text-slate-900 dark:text-white sm:text-3xl">
                Built for disciplined media buying
              </h2>
              <p className="mt-2 text-sm text-slate-600 dark:text-slate-400 sm:text-base">
                Every allocation is validated against cutoff-aware evidence, budget conservation,
                and workspace safety rules before it reaches your team.
              </p>
            </div>

            <div className="mt-12 grid grid-cols-1 gap-5 sm:grid-cols-2 lg:grid-cols-3">
              {CAPABILITIES.map((cap) => (
                <div key={cap.title} className="card p-6">
                  <div className="mb-3 h-2 w-10 rounded-full bg-[#183e55] dark:bg-[#7db3d1]" />
                  <h3 className="text-sm font-semibold text-slate-900 dark:text-white">
                    {cap.title}
                  </h3>
                  <p className="mt-2 text-sm leading-relaxed text-slate-600 dark:text-slate-400">
                    {cap.description}
                  </p>
                </div>
              ))}
            </div>
          </div>
        </section>

        {/* Workflow */}
        <section className="mx-auto max-w-6xl px-4 py-16 sm:px-6 sm:py-20 lg:px-8">
          <div className="mx-auto max-w-2xl text-center">
            <h2 className="text-2xl font-semibold tracking-tight text-slate-900 dark:text-white sm:text-3xl">
              How AdAstra works
            </h2>
            <p className="mt-2 text-sm text-slate-600 dark:text-slate-400 sm:text-base">
              Move from raw campaign data to validated budget decisions in three clear steps.
            </p>
          </div>

          <div className="mt-12 grid grid-cols-1 gap-6 md:grid-cols-3">
            {WORKFLOW.map((item) => (
              <div key={item.step} className="card p-6">
                <span className="font-mono text-xs font-semibold text-[#183e55] dark:text-[#7db3d1]">
                  STEP {item.step}
                </span>
                <h3 className="mt-2 text-base font-semibold text-slate-900 dark:text-white">
                  {item.title}
                </h3>
                <p className="mt-2 text-sm leading-relaxed text-slate-600 dark:text-slate-400">
                  {item.description}
                </p>
              </div>
            ))}
          </div>
        </section>

        {/* Bottom CTA */}
        <section className="border-t border-slate-200 bg-white py-14 dark:border-slate-800 dark:bg-slate-900/40">
          <div className="mx-auto max-w-4xl px-4 text-center sm:px-6 lg:px-8">
            <h2 className="text-2xl font-semibold tracking-tight text-slate-900 dark:text-white">
              Ready to optimize your next campaign?
            </h2>
            <p className="mt-2 text-sm text-slate-600 dark:text-slate-400">
              {session === "guest"
                ? "Sign in with your SecureFlow account to open your isolated workspace."
                : "Continue to your workspace to manage campaigns and review results."}
            </p>
            <div className="mt-6 flex flex-col items-center justify-center gap-3 sm:flex-row">
              {session === "guest" ? (
                <>
                  <Link href="/login" className="btn-primary w-full px-6 py-2.5 sm:w-auto">
                    Get Started
                  </Link>
                  <Link href="/login" className="btn-secondary w-full px-6 py-2.5 sm:w-auto">
                    Sign In
                  </Link>
                </>
              ) : (
                workspaceLink("w-full px-6 py-2.5 sm:w-auto")
              )}
            </div>
          </div>
        </section>
      </main>

      <footer className="border-t border-slate-200 py-8 text-center text-xs text-slate-500 dark:border-slate-800 dark:text-slate-400">
        <div className="mx-auto max-w-6xl px-4 sm:px-6 lg:px-8">
          AdAstra · Marketing Intelligence &amp; Campaign Optimization · Secured by SecureFlow
        </div>
      </footer>
    </div>
  );
}
