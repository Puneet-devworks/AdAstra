# AdAstra Production Deployment Guide (B02)

## 1. Storage & Database Migrations

AdAstra supports two storage modes:
- **Local / Demo Mode (`ADASTRA_STORAGE_BACKEND=local`, `ADASTRA_EXECUTION_MODE=demo`)**: Isolated SQLite + synthetic demo dataset (`backend/data/adastra_local.sqlite`), requiring zero external services.
- **Production PostgreSQL Mode (`ADASTRA_STORAGE_BACKEND=postgres`)**: Persists all 15 business entity tables in PostgreSQL via `PostgresStorageAdapter` and `psycopg` 3. Production (`ADASTRA_ENVIRONMENT=production`) fails fast on startup if `ADASTRA_STORAGE_BACKEND != "postgres"`, `ADASTRA_DATABASE_URL` is missing, `ADASTRA_EXECUTION_MODE=demo`, or wildcard CORS is paired with credentials.

### Running Alembic Migrations

```powershell
$env:ADASTRA_DATABASE_URL = "postgresql+psycopg://adastra:PASSWORD@localhost:5432/adastra"
alembic upgrade head
```

`/ready` verifies both database connectivity (`SELECT 1`) and Alembic schema head alignment (`alembic_version`), returning **HTTP 503** when either is unhealthy.

## 2. Docker Compose (PostgreSQL + Migrate + Backend + Frontend)

```powershell
cp .env.example .env
# For production, start from .env.production.example and set real credentials via secret manager
docker compose up --build -d
```

- `backend/Dockerfile` and `frontend/Dockerfile` run as non-root users (`adastra` / `nextjs`, UID `10001`).
- `frontend/Dockerfile` accepts `NEXT_PUBLIC_API_BASE_URL` as a build-time `ARG` so client bundles target the configured backend origin.
