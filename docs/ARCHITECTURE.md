# AdAstra Backend Architecture & API Contracts (B01-R)

## Overview

AdAstra is a modular monorepo separating deterministic optimization, persistence adapters, provider-agnostic AI clients, orchestration, and versioned FastAPI `/api/v1` contracts:

- `backend/engine/`: Core constraint-aware optimizer (`optimizer.py`), deterministic plan validator (`constraints.py`), bounded uncertainty & experiment feasibility (`feasibility.py`), creative authorization (`creative_auth.py`), evidence enrichment (`evidence_enrichment.py`), API governor (`governor.py`), attempt ledger (`ledger.py`), and generic `LLMClient`-driven `agent.py` + `tools.py` (zero Google SDK imports).
- `backend/providers/`:
  - `llm_client.py`: Typed `LLMClient` abstraction, `MediaInput`, `ProviderCapabilities`, `UnsupportedModalityError`, and explicit `estimate_model_cost_usd` (unknown models return `cost_known=False`, never inheriting Gemini rates).
  - `gateway.py`: Production `AIGateway` with durable workspace budget reservations, exponential backoff retries, circuit breakers, safe fallback, secret redaction (`redact_secrets`), and prompt-injection sanitization.
  - `gemini.py`: Exclusive `google.genai` boundary (`GeminiLLMClient` + `GeminiProvider`).
  - `openai_compatible.py`: Reusable `httpx`-based OpenAI-compatible client/provider supporting OpenAI, OpenRouter, DeepSeek, Groq, and Ollama.
  - `registry.py`: `ProviderRegistry` with dependency injection, capability catalog, and cumulative `UsageGovernor`.
  - `deterministic.py`: Zero-SDK, zero-credential deterministic engine provider.
- `backend/adapters/`: `StorageAdapter`, `context_builder.py` (publication, effective, and settlement cutoffs), `LocalStorageAdapter` (SQLite persistence for decisions, guardrails, creative observations, imports, and evidence), and `PostgresStorageAdapter`.
- `backend/services/`: `OptimizationOrchestrator` (application-scoped single-flight + revision-aware cache), `CampaignService`, `ImportService`, and `ReportService` (CSV & PDF exports).

## PostgreSQL Persistence & Migrations (B02)

`PostgresStorageAdapter` (`backend/adapters/postgres.py`) persists all 15 business entities (`backend/adapters/pg_models.py`) transactionally in PostgreSQL via `psycopg` 3 and SQLAlchemy, with zero in-memory fallback. Schema lifecycle is managed by Alembic (`alembic.ini`, `backend/migrations/`). See [docs/DEPLOYMENT.md](DEPLOYMENT.md) for migration and Docker Compose instructions.

## Local Startup & Verification

```powershell
# Run all backend tests (0 external API calls)
.\.venv\Scripts\python -m pytest backend\tests -v

# Start FastAPI server
.\.venv\Scripts\uvicorn backend.api.app:app --reload --port 8000

# Build frontend placeholder scaffold
cd frontend
npm run typecheck
npm run build
```

Swagger UI: `http://localhost:8000/docs`  
OpenAPI JSON: `http://localhost:8000/openapi.json`
