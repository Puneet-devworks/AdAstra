import { expect, test } from "@playwright/test";

const MOCK_AUTH_OWNER = {
  authenticated: true,
  user: {
    user_id: "usr_1",
    oidc_subject: "sub_1",
    email: "owner@adastra.local",
    display_name: "Alex Owner",
    created_at: "2026-01-01T00:00:00Z",
  },
  active_workspace_id: "ws_demo",
  active_role: "Owner",
  needs_onboarding: false,
  workspaces: [
    {
      workspace: {
        workspace_id: "ws_demo",
        name: "Demo Workspace",
        slug: "demo-workspace",
        is_demo: true,
        created_by: "usr_1",
        created_at: "2026-01-01T00:00:00Z",
      },
      role: "Owner",
    },
  ],
};

async function setupApiMocks(page: import("@playwright/test").Page, role: "Owner" | "Viewer" = "Owner") {
  await page.route("**/api/v1/**", async (route) => {
    const url = route.request().url();
    if (url.includes("/auth/me")) {
      return route.fulfill({ json: { ...MOCK_AUTH_OWNER, active_role: role } });
    }
    if (url.includes("/system/capabilities")) {
      return route.fulfill({
        json: {
          execution_mode: "demo",
          storage_backend: "postgres",
          deterministic_available: true,
          live_ai_available: false,
          ai_provider: "deterministic",
          gemini_model: "gemini-2.5-flash",
          objectives_supported: ["cost_per_outcome", "max_confirmed_outcomes", "net_value"],
          max_upload_bytes: 5242880,
          features: {},
        },
      });
    }
    if (url.includes("/dashboard/summary")) {
      return route.fulfill({
        json: {
          total_campaigns: 3,
          total_ads: 9,
          total_scopes: 6,
          total_decisions: 4,
          total_historical_spend_usd: 12450,
          total_confirmed_outcomes: 312,
          avg_cost_per_outcome_usd: 39.9,
          performance_trends: [
            { date: "2026-03-01", spend_usd: 1200 },
            { date: "2026-03-02", spend_usd: 1850 },
            { date: "2026-03-03", spend_usd: 2100 },
          ],
          scenario_coverage: ["shared_cap", "indivisible_booking", "bounded_uncertainty"],
        },
      });
    }
    if (url.includes("/campaigns/") && url.endsWith("/scopes")) {
      return route.fulfill({
        json: [{ scope_id: "sc_1", label: "Paid Social", max_spend_usd: 500, min_booking_usd: 50, eligible: 1 }],
      });
    }
    if (url.includes("/campaigns/") && url.endsWith("/ads")) {
      return route.fulfill({
        json: [{ ad_variant_id: "ad_1", headline: "Spring Launch", ownership: "owned" }],
      });
    }
    if (url.includes("/campaigns")) {
      return route.fulfill({
        json: {
          total: 1,
          campaigns: [
            {
              campaign_id: "camp_a",
              title: "Q1 Acquisition",
              objective: "max_confirmed_outcomes",
              success_event: "qualified_lead",
              secondary_metric: "refund_rate",
              secondary_operator: "<=",
              secondary_limit_pct: 2.0,
              brief_content: "Acquire high-intent leads within shared cap.",
              status: "active",
            },
          ],
        },
      });
    }
    if (url.includes("/optimizer/run")) {
      return route.fulfill({
        json: {
          cache_hit: false,
          execution_mode: "deterministic",
          source_type: "deterministic",
          decision: {
            decision_id: "dec_e2e_1",
            case_id: "c1",
            campaign_id: "camp_a",
            request_fingerprint: "fp1",
            execution_mode: "deterministic",
            source_type: "deterministic",
            provider_used: "deterministic",
            used_fallback: false,
            objective: "max_confirmed_outcomes",
            budget_usd: 400,
            allocations: [{ ad_variant_id: "ad_1", scope: { scope_id: "sc_1" }, allocation_usd: 400 }],
            unallocated_budget_usd: 0,
            projected_outcomes: 12,
            projected_net_value_usd: 240,
            decision_metrics: {},
            creative_recommendations: [],
            comparisons: [],
            evidence_refs: [],
            rationale: "Deterministic allocation respecting all mandatory guardrails.",
            validation_passed: true,
            validation_errors: [],
            rejected_candidates: [],
            created_at: "2026-03-10T00:00:00Z",
          },
        },
      });
    }
    if (url.includes("/creatives")) {
      return route.fulfill({
        json: {
          total: 1,
          observations: [
            { observation_id: "obs_1", media_path: "video_a.mp4", source_type: "fixture_observation", observation: "Strong hook in first 3s." },
          ],
        },
      });
    }
    if (url.includes("/experiments")) {
      return route.fulfill({
        json: {
          total: 1,
          comparisons: [{ comparison_id: "cmp_1", status: "analyzed", varied_element: "CTA copy", reported_at: "2026-03-08" }],
        },
      });
    }
    if (url.includes("/reports")) {
      return route.fulfill({ json: { decisions: [], ai_usage_ledger: [], usage_summary: {}, available_reports: [] } });
    }
    if (url.includes("/guardrails")) {
      return route.fulfill({
        json: {
          guardrails: [
            { guardrail_id: "g_1", name: "No Peer Funding", description: "Never allocate budget to peer ads.", enabled: true, locked: true, rule_type: "eligibility", parameters: {} },
          ],
        },
      });
    }
    if (url.includes("/data-sources/imports")) {
      return route.fulfill({ json: { imports: [] } });
    }
    if (url.includes("/ai/usage")) {
      return route.fulfill({
        json: { used_calls: 2, remaining_calls: 23, used_tokens: 4200, remaining_tokens: 115800, used_cost_usd: 0.01, remaining_cost_usd: 0.49, unknown_cost_liability_usd: 0, reserved_calls: 0 },
      });
    }
    if (url.includes("/ai/quotas")) {
      return route.fulfill({ json: { max_api_calls: 25, max_total_tokens: 120000, max_cost_usd: 0.5 } });
    }
    if (url.includes("/ai/providers/health")) {
      return route.fulfill({ json: { providers: [{ provider_id: "gemini", state: "closed", failure_count: 0, updated_at: "2026-03-10T00:00:00Z" }] } });
    }
    if (url.includes("/members")) {
      return route.fulfill({ json: [{ user_id: "usr_1", display_name: "Alex Owner", email: "owner@adastra.local", role: "Owner" }] });
    }
    return route.fulfill({ json: {} });
  });
}

const LIVE_BACKEND = process.env.E2E_LIVE_BACKEND === "1";

test("core customer journey and screenshots", async ({ page }, testInfo) => {
  const consoleErrors: string[] = [];
  page.on("console", (msg) => {
    if (msg.type() === "error") consoleErrors.push(msg.text());
  });

  if (!LIVE_BACKEND) {
    await setupApiMocks(page, "Owner");
  }
  const routes = [
    "/login",
    "/onboarding",
    "/dashboard",
    "/campaigns",
    "/optimizer",
    "/creatives",
    "/experiments",
    "/reports",
    "/settings/guardrails",
    "/settings/data-sources",
    "/settings/ai",
    "/settings/workspace",
  ];

  for (const r of routes) {
    await page.goto(r);
    await page.waitForLoadState("networkidle");
    const slug = r.replace(/\//g, "_").replace(/^_/, "");
    await page.screenshot({ path: `e2e/screenshots/${testInfo.project.name}_${slug}.png`, fullPage: true });
  }

  // Run optimization flow against real backend (in CI) or mock (local standalone)
  await page.goto("/optimizer");
  await page.waitForLoadState("networkidle");
  await page.getByRole("button", { name: "Run Optimization" }).click();
  await expect(page.getByText(/dec_/).first()).toBeVisible({ timeout: 15000 });

  // Architecture must not appear in primary navigation
  await expect(page.locator("nav[aria-label='Primary navigation']")).not.toContainText("Architecture");

  expect(consoleErrors).toEqual([]);
});

test("viewer RBAC blocks restricted controls", async ({ page }) => {
  await setupApiMocks(page, "Viewer");
  await page.goto("/optimizer");
  await expect(page.getByText("Restricted action")).toBeVisible();
  await expect(page.getByRole("button", { name: "Run Optimization" })).toBeDisabled();
});
