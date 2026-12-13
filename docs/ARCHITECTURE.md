# AdAstra Backend Architecture & API Contracts

## Overview

AdAstra is organized as a modular monorepo separating deterministic optimization, data/persistence adapters, AI providers, application orchestration, and versioned FastAPI REST contracts:

- `backend/engine/`: Core constraint-aware budget optimizer (`optimizer.py`), deterministic plan validator (`constraints.py`), bounded uncertainty & experiment feasibility (`feasibility.py`), creative authorization & multi-guardrails (`creative_auth.py`), evidence enrichment (`evidence_enrichment.py`), API usage governor (`governor.py`), attempt ledger (`ledger.py`), manifest hashing (`manifest.py`), and Gemini agent/tools (`agent.py`, `tools.py`).
- `backend/adapters/`: `StorageAdapter` abstraction (`base.py`), normalized cutoff-enforced context builder (`context_builder.py`), lightweight SQLite + synthetic demo adapter (`local.py`), and PostgreSQL-compatible SQLAlchemy adapter (`postgres.py`).
- `backend/providers/`: Provider-independent `AIProvider` (`base.py`), zero-credential `DeterministicProvider` (`deterministic.py`), and optional server-side `GeminiProvider` (`gemini.py`).
- `backend/services/`: `OptimizationOrchestrator` (content-hash caching + single-flight deduplication), `CampaignService`, and `ImportService` (CSV validation, formula-injection checks, upload size limits).
- `backend/api/`: FastAPI application (`app.py`), dependency injection (`dependencies.py`), and `/api/v1` routers (`dashboard`, `campaigns`, `optimizer`, `creatives`, `experiments`, `guardrails`, `audit`, `imports`, `system`).

## Execution Modes

- **Deterministic Demo Mode (default)**: Requires zero external APIs or Gemini credentials. Uses `demo/synthetic_data.py` and fixture-based creative observations (`source_type: "deterministic"` or `"fixture_observation"`).
- **Live Gemini Mode**: Enabled only when `GEMINI_API_KEY` is configured on the server and `use_live_ai: true` is passed to `POST /api/v1/optimizer/run` (`source_type: "live_gemini"`). Usage and cost are recorded only from actual API responses.

## Local Setup & Commands

```powershell
# 1. Create & activate venv
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r backend/requirements.txt

# 2. Run backend tests (0 API calls)
.\.venv\Scripts\python -m pytest backend\tests -v

# 3. Start FastAPI server
.\.venv\Scripts\uvicorn backend.api.app:app --reload --port 8000

# 4. Build & run frontend scaffold
cd frontend
npm install
npm run typecheck
npm run build
```

Swagger UI: `http://localhost:8000/docs`  
OpenAPI JSON: `http://localhost:8000/openapi.json`
