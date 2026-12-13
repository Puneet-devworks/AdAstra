# AdAstra – AI Marketing Intelligence & Campaign Optimization Platform

Phase B01 Foundation & Backend Implementation.

## Structure

- `backend/` – FastAPI `/api/v1` service, deterministic optimization engine, adapters, providers, and tests
- `demo/` – Original synthetic campaign fixtures covering all optimization & guardrail scenarios
- `frontend/` – Next.js + TypeScript + Tailwind placeholder routes and typed API client
- `docs/` – Architecture and API documentation
- `.github/workflows/` – CI checks for backend tests and frontend scaffold build

## Quick Start

```powershell
.\.venv\Scripts\uvicorn backend.api.app:app --reload --port 8000
```

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for full setup, API contracts, and test commands.
