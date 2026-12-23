# AdAstra OIDC & Multi-Tenancy Setup (B03)

## 1. Centralized OIDC Client Registration (`https://auth.solutioneers.in`)

Register a public SPA/Web client in the Solutioneers Identity Provider with:
- **Client ID**: `adastra-web`
- **Grant Type**: Authorization Code (`response_type=code`)
- **PKCE**: Required (`code_challenge_method=S256`)
- **Signing Algorithm**: `RS256` (validated via `https://auth.solutioneers.in/oauth/jwks`)
- **Scopes**: `openid profile email`

### Exact Callback & Post-Logout Redirect URLs

- **Local Development**:
  - Redirect URI: `http://localhost:3000/auth/callback`
  - Post-Logout Redirect URI: `http://localhost:3000/login`
- **Production** (replace domain with your deployment host):
  - Redirect URI: `https://adastra.example.com/auth/callback`
  - Post-Logout Redirect URI: `https://adastra.example.com/login`

## 2. Required Environment Variables

```env
ADASTRA_AUTH_ENABLED=true
ADASTRA_OIDC_ISSUER=https://auth.solutioneers.in
ADASTRA_OIDC_CLIENT_ID=adastra-web
ADASTRA_OIDC_REDIRECT_URI=http://localhost:3000/auth/callback
ADASTRA_OIDC_POST_LOGOUT_REDIRECT_URI=http://localhost:3000/login
ADASTRA_OIDC_SCOPES=openid profile email
# Production requires >= 32-char random secret:
ADASTRA_SESSION_SECRET=replace-with-strong-32-plus-char-random-secret
ADASTRA_SESSION_TTL_SECONDS=28800
```

## 3. Workspace Roles (RBAC)

- **Viewer**: Read-only access to Overview, Campaigns, Creatives, Experiments, Decisions, Reports, Guardrails, and Workspace Members.
- **Analyst**: `Viewer` + execute optimizations (`POST /api/v1/optimizer/run`) and experiment feasibility checks.
- **Admin**: `Analyst` + modify non-locked guardrails, import CSVs, and invite/manage non-Owner members.
- **Owner**: `Admin` + assign/modify `Owner` roles.
