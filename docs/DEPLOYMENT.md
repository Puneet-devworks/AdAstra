# AdAstra Production Deployment & Operations Runbook

## 1. Target Topology

| Layer | Platform | Runtime | Domain |
| --- | --- | --- | --- |
| Frontend | Cloudflare Pages (Static Export) | Next.js 16 / Node.js 22 LTS | `https://adastra.solutioneers.in` |
| Backend API | Northflank | Python 3.12 (`backend/Dockerfile`, UID `10001`) | `https://api.adastra.solutioneers.in` |
| Database | Managed PostgreSQL 16 | PostgreSQL 16 with TLS | Private/SSL connection string |
| Identity (OIDC) | Central Solutioneers Auth | OIDC + Authorization Code + PKCE | `https://auth.solutioneers.in` (`client_id`: `adastra-web`) |

> Paid AI inference (`ADASTRA_AI_ENABLED`) **must remain `false`** until provider credentials, per-workspace budgets, and pricing rates are explicitly reviewed and approved.

---

## 2. DNS Configuration

| Record Type | Host | Target | Notes |
| --- | --- | --- | --- |
| `CNAME` | `adastra.solutioneers.in` | `<project>.pages.dev` | TLS managed by Cloudflare Pages |
| `CNAME` | `api.adastra.solutioneers.in` | Northflank service CNAME | TLS managed by Northflank |

---

## 3. OIDC Client Registration (`https://auth.solutioneers.in`)

- **Client ID**: `adastra-web`
- **Grant Type**: Authorization Code + PKCE (`S256`)
- **Redirect URIs**:
  - `https://adastra-5j1.pages.dev/auth/callback`
  - `https://adastra.solutioneers.in/auth/callback`
- **Post-Logout Redirect URIs**:
  - `https://adastra-5j1.pages.dev/login`
  - `https://adastra.solutioneers.in/login`
- **Allowed Web Origins**:
  - `https://adastra-5j1.pages.dev`
  - `https://adastra.solutioneers.in`

---

## 4. Environment Variables

### Backend (Northflank)

| Variable | Example / Default | Required | Notes |
| --- | --- | --- | --- |
| `ADASTRA_ENVIRONMENT` | `production` | Yes | Enables fail-fast production config validation |
| `ADASTRA_EXECUTION_MODE` | `live` | Yes | Production mode |
| `ADASTRA_STORAGE_BACKEND` | `postgres` | Yes | Disables local SQLite fallback |
| `ADASTRA_DATABASE_URL` | `postgresql+psycopg://<user>:<pass>@<host>:5432/<db>?sslmode=require` | Yes | Managed PostgreSQL 16 |
| `ADASTRA_AUTH_ENABLED` | `true` | Yes | Cannot be `false` in production |
| `ADASTRA_OIDC_ISSUER` | `https://auth.solutioneers.in` | Yes | JWKS & discovery base |
| `ADASTRA_OIDC_CLIENT_ID` | `adastra-web` | Yes | Registered client ID |
| `ADASTRA_OIDC_REDIRECT_URI` | `https://adastra.solutioneers.in/auth/callback` | Yes | Default callback URI |
| `ADASTRA_OIDC_POST_LOGOUT_REDIRECT_URI` | `https://adastra.solutioneers.in/login` | Yes | Default post-logout URI |
| `ADASTRA_OIDC_ALLOWED_ORIGINS` | `["https://adastra-5j1.pages.dev","https://adastra.solutioneers.in"]` | Yes | Allowlisted origins bound to each PKCE/session transaction |
| `ADASTRA_SESSION_SECRET` | `<32+ char CSPRNG secret>` | Yes | Stored in secret manager |
| `ADASTRA_SESSION_COOKIE_DOMAIN` | *(leave unset / empty)* | No | Host-only cookies work on both domains via the Pages `/api/*` proxy (no third-party cookies!) |
| `ADASTRA_CORS_ORIGINS` | `["https://adastra-5j1.pages.dev","https://adastra.solutioneers.in"]` | Yes | Strict allowlist |
| `ADASTRA_CORS_ALLOW_CREDENTIALS` | `true` | Yes | Required for HttpOnly session cookie |
| `ADASTRA_AI_ENABLED` | `false` | Yes | Keep disabled by default |
| `ADASTRA_AI_PROVIDER` | `gemini` | No | Active live adapter when enabled |
| `ADASTRA_MAX_CONCURRENT_AI_REQUESTS` | `8` | No | Global concurrency cap |
| `ADASTRA_GLOBAL_RATE_LIMIT_PER_MINUTE` | `60` | No | Global rate limit |

### Frontend (Cloudflare Pages)

| Variable | Value |
| --- | --- |
| `NODE_VERSION` | `22` |
| `NEXT_OUTPUT` | `export` |
| `NEXT_PUBLIC_API_BASE_URL` | `""` *(empty string — browser sends same-origin `/api/*` requests to the Pages Function proxy)* |
| `ADASTRA_BACKEND_URL` | `https://api.adastra.solutioneers.in` *(server-side Pages Function env var only — never exposed to browser JS)* |

---

## 5. Build, Migration & Start Commands

- **Frontend (Cloudflare Pages)**
  - Root directory: `frontend`
  - Framework preset: `Next.js (Static HTML Export)`
  - Build command: `npm run build` (or `npm run build:pages`)
  - Build output directory: `out`
  - Node.js version: `22`
  - Pages Function proxy: `frontend/functions/api/[[path]].js` (plus repo-root re-export `functions/api/[[path]].js` so Functions discovery succeeds whether Root directory is `frontend` or `/`).
  - Routing manifest, redirects & security headers: committed in `frontend/public/_routes.json` (`include: ["/api/*"]`), `frontend/public/_redirects`, and `frontend/public/_headers` (copied automatically into `out/`).
  - Required server-side Pages Function env var: `ADASTRA_BACKEND_URL=https://p01--adastra-backend--5yrfnp5xyvbl.code.run` (production Northflank URL; never prefix with `NEXT_PUBLIC_`).
  - Troubleshooting `/api/v1/*` returning HTML `404`:
    1. Verify **Root directory** is `frontend` and **Build output directory** is `out` in Cloudflare Pages → Settings → Builds & deployments.
    2. Verify `ADASTRA_BACKEND_URL` is set under **Environment variables** for **Production** (and **Preview** if testing previews), then trigger a fresh deployment (Cloudflare Pages binds Functions env vars on deploy).
    3. Verify `curl -i https://adastra-5j1.pages.dev/api/v1/system/capabilities` returns `HTTP/2 200`, `content-type: application/json`, and `cache-control: no-store, private`.
    4. Locally compile and inspect Functions with `npx wrangler pages functions build frontend/functions --outdir=.wrangler-fn-build`.
- **Backend (Northflank)**
  - Dockerfile: `backend/Dockerfile` (runs as non-root UID `10001`)
  - Pre-deploy migration job: `alembic upgrade head`
  - Start command: `uvicorn backend.api.app:app --host 0.0.0.0 --port 8000`
- **Health Probes**
  - Liveness: `GET /health` → HTTP `200`
  - Readiness: `GET /ready` → HTTP `200` (returns `503` if PostgreSQL or Alembic head revision is unhealthy)

---

## 6. Observability & Incident Response

- Every response includes an `X-Request-Id` header (propagated from incoming header or generated as `req_<hex>`).
- Backend emits structured JSON logs for requests (`event: "http_request"`) and unhandled errors (`event: "http_unhandled_error"`).
- API keys, Bearer tokens, and secrets are automatically redacted via `redact_secrets()` before logging or returning errors.
- Monitor:
  - `/ready` availability (alert on sustained `503`).
  - HTTP `5xx` rate and p95 latency grouped by `path`.
  - Workspace AI quota utilization and `unknown_cost_liability_usd` via `GET /api/v1/ai/usage`.
  - Circuit breaker state via `GET /api/v1/ai/providers/health`.

---

## 7. Rollback & Database Recovery

### Application Rollback
1. **Frontend (Cloudflare Pages)**: Roll back to the previous deployment in Cloudflare Pages Deployments.
2. **Backend (Northflank)**: Roll back to the previous container image tag.
3. All migrations from `0001` through `0005_inflight_fencing` are additive and backward-compatible with the prior release; if a schema downgrade is required, run `alembic downgrade <revision>` only after taking a manual snapshot.

### Database Backup & Restore
1. Enable managed PostgreSQL automated daily snapshots + Point-in-Time Recovery (PITR).
2. Take a manual snapshot before running any production Alembic migration.
3. Restore drill:
   ```bash
   pg_dump "$ADASTRA_DATABASE_URL" -Fc -f backup.dump
   pg_restore --clean --if-exists --dbname="$RESTORE_DATABASE_URL" backup.dump
   alembic current
   ```

---

## 8. Post-Deployment Smoke Test Checklist

1. `curl -fsS https://api.adastra.solutioneers.in/health` returns `200` with `status: "ok"`.
2. `curl -fsS https://api.adastra.solutioneers.in/ready` returns `200` with `storage_ok: true`, `migrations_ok: true`, and `migration_detail: "0005_inflight_fencing"`.
3. `https://adastra.solutioneers.in/login` loads over HTTPS with no console errors.
4. OIDC login + PKCE callback completes and sets `HttpOnly; Secure; SameSite=Lax` session cookie and `adastra_csrf`.
5. Workspace creation/switching, deterministic optimization run, report CSV/PDF download, and `Sign out` succeed end-to-end.
6. Confirm unauthenticated `GET /api/v1/campaigns` returns `401` and missing CSRF header on `POST` returns `403`.
