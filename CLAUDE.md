# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project

FastAPI backend for a 保研加分 (postgraduate recommendation bonus) assistant system ("ID-AIDemo API", Xiamen University). Stack: FastAPI + SQLAlchemy 2.0 (async `asyncpg` / sync `psycopg2`) + PostgreSQL/pgvector + Redis + MinIO (S3) + JWT (`python-jose`). A LangGraph agent exists under `src/agent/` but is **not wired into the running API** (see below).

## Commands

### Run (dev)
- `python main.py` — preferred entrypoint: runs schema sync (`Base.metadata.create_all`, idempotent) then starts uvicorn on `HOST:PORT` from `.env` (default `0.0.0.0:8000`).
- `uvicorn main:app --reload --port 8000` — hot reload. **Does NOT run the schema sync** (that only lives in `main()`), so use `python main.py` for first run / schema changes.

### Install
- `pip install -r requirements.txt` (Python 3.11+)

### Docker
- Build: `docker build -t idbackend .` (Dockerfile runs `uvicorn main:app --workers 2`; schema sync happens at startup).
- Compose: `scripts/docker-compose.yml`.

### Tests
- There are **no automated tests** (no `test_*.py`, no `conftest.py`). `tests/` contains only manual RAG-retrieval fixtures (`.docx`/`.csv`) and `tests/TEST_GUIDE.md` (a manual vector-search validation checklist). `pytest tests/ -v` collects nothing.

### Lint / format
- No linter or formatter is configured (no `ruff`/`flake8`/`black`/`pyproject.toml`).

### DB migrations / seed
- Schema is auto-created at startup via `Base.metadata.create_all` (Alembic was intentionally dropped).
- Manual raw-SQL migrations live in `migrations/` and `src/scripts/migrate_*.py`; each is run individually (no migration manager).
- Seed RBAC roles/permissions: `python src/scripts/init_rbac_data.py`.

## Architecture

### Layering
`route (src/app/routes) → service (src/services) → repository (src/repositories) → model (src/models)`.
Routes are thin; business logic in services; DB access in repositories. Not every service has a repository (e.g. `user_service` has none). Authentication/authorization are middleware, not routes.

### Request pipeline (middleware order)
Registered in `register_middlewares` (`src/app/middleware/__init__.py`); Starlette runs last-added first (onion):

`CORS → Logging → Permission → Auth → route`

- **Auth** (`auth_middleware.py`): verifies JWT (`expected_type="access"`), checks account is active, sets user context. `BYPASS_PATHS` whitelist covers `/health`, `/docs`, `/openapi.json`, `/redoc`, and auth endpoints. A `system_router`/root path **not** in the whitelist returns 401.
- **Permission** (`permission_middleware.py`): RBAC. Loads roles/permissions, maps request path → required permission code via `RbacService.get_path_permission`, returns 403 on mismatch. Super-admins short-circuit to `permissions=["*"]` either via `.env` `SYSTEM_ACCOUNTS` whitelist or a DB `super_admin` role.
- **Logging** (`logging_middleware.py`): emits `{elapsed_ms}ms | {status} | METHOD path | user=...`; `>500ms` or `>=400` gets a `SLOW` prefix to stderr.

### Response convention
All JSON responses use the `{code, msg, data}` envelope via factories in `src/app/response.py`. Use `query_resp` for GET lists (empty `msg` suppresses frontend toast) and `success_resp`/`created_resp` for writes. Auth errors are dual-track (HTTP status + `body.code`): `10001` access expired, `10002` refresh expired, `10003` invalid/disabled token.

Business exceptions (`src/exceptions.py`: `NotFoundError`, `BadRequestError`, `ForbiddenError`, `ConflictError`, etc.) are caught by global handlers in `src/app/middleware/exception_handlers.py`; routes should not `try/except` them.

### Config (two layers)
`src/infra/config.py`:
1. **Static** — `.env` only, via pydantic-settings `Settings` (`get_settings()`): DB/Redis/MinIO/JWT.
2. **Runtime** — DB-backed with `.env` fallback (`get_llm_config` / `get_embed_config` / `get_smtp_config` / `get_rag_config`), cached by `refresh_cache(db)` (called at startup lifespan and after `PUT /api/system/config/*`).

### Data layer
- Async engine is primary (`get_db` dependency yields `AsyncSession`); sync engine (`get_sync_db`) is for migrations/init.
- URL helpers (`to_async_database_url` / `to_sync_database_url`) convert `postgresql://` ↔ `+asyncpg` / `+psycopg2`.
- Every ORM model must be imported in `src/models/__init__.py` or `Base.metadata.create_all` will not see it.

### Storage
`src/infra/storage/factory.py` selects an adapter by the `storage_backend` env var (`minio`/`s3` → `MinIOAdapter`, `local` → `LocalAdapter`). A single module-level instance is created in `main.py` lifespan and retrieved via `get_storage()` (`src/app/dependencies.py`).

### LangGraph agent (scaffolding, not wired in)
`src/agent/` (`graph`/`nodes`/`state`/`tools`) is scaffolding. It uses `from agent.*` imports — inconsistent with the rest of the codebase's `from src.*` — so it only imports when `src/` is on `sys.path`. Nothing outside `src/agent/` imports it: the live chat path (`src/services/ai_chat_service.py` → `src/repositories/ai_chat_repo.py`) bypasses the agent graph entirely.

## Gotchas

- `.env` is committed to git and defaults point to a remote server; edit it for local dev (see README).
- `python main.py` runs schema sync; `uvicorn main:app --reload` does **not**.
- `src/app/routes/user.py` defines **three** routers with different prefixes: `/api/users` (`users_router`), `/api/user` (`router`), and a prefix-less `system_router` — re-exported in `src/app/routes/__init__.py` as `user_profile_router`, `user_router`, `user_system_router`.
- Two script directories: top-level `scripts/` (docker-compose, infra checks) vs `src/scripts/` (migrations + RBAC seed). The seed script inserts `sys.path` itself so it can run standalone.
- HTTP response headers are latin-1-encoded by Starlette — non-ASCII header values (e.g. Chinese filenames in `Content-Disposition`) must be percent-encoded (RFC 5987 `filename*=UTF-8''…`).
