# CLAUDE.md — AI Engineering Project Standards

This document defines the standard project structure, architecture, and engineering conventions for AI-engineered applications. Follow these guidelines when scaffolding, extending, or reviewing code.

---

## 1. Core Architectural Principles

1. **Deterministic code around probabilistic models**: Keep routing, auth, validation, persistence, deduplication, and retries in deterministic Python. Reserve the LLM for reasoning, classification, synthesis, and tool selection.
2. **Thin transport layers**: HTTP routes, CLI commands, and UI handlers should validate inputs, call service/agent functions, and format outputs—never embed business logic or prompts inside route handlers.
3. **Typed boundaries everywhere**: Use Pydantic models for settings, API schemas, tool inputs/outputs, and structured agent outputs.
4. **Config-driven behavior**: All model names, thresholds, intervals, feature flags, and credentials belong in typed settings loaded from `.env` (never hardcoded).

---

## 2. Standard Directory Structure

```text
project-root/
├── .env.example              # Committed template of all required/optional env vars
├── .gitignore                # Must ignore .env, .venv, token/credential files, build artifacts
├── pyproject.toml            # Python dependencies, build config, ruff/mypy/pytest settings
├── CLAUDE.md
├── src/
│   ├── app/
│   │   ├── __init__.py
│   │   ├── main.py           # App factory, lifespan (DB pool, MCP, workers), router mounting
│   │   ├── settings.py       # Pydantic BaseSettings + cached get_settings()
│   │   ├── core/             # Cross-cutting concerns (auth, security, logging/telemetry)
│   │   ├── db/               # Async DB pool, schema/migrations, repository methods
│   │   ├── agent/            # Agent factory, instructions, typed Deps, native tools, MCP config
│   │   ├── rag/              # File extraction, chunking, embeddings, retrieval
│   │   ├── workers/          # Background pollers / queue consumers (with idempotency)
│   │   └── routers/          # FastAPI APIRouters grouped by domain (health, chat, admin, etc.)
│   ├── evals/                # Evaluation datasets, stubs, and evaluators
│   └── scripts/              # One-off CLI utilities (auth setup, migrations, log inspection)
├── tests/                    # Unit & API integration tests (pytest)
└── dashboard/                # Optional frontend (React + Vite + Tailwind + shadcn/ui)
```

> **Note**: Keep `main.py` small. As soon as endpoints exceed a single domain, split them into `src/app/routers/<domain>.py`.

---

## 3. Agent & MCP Design

- **Dependency injection**: Pass DB pools, embedders, HTTP clients, and request/user context through a typed `Deps` dataclass—avoid module-level mutable globals.
- **Minimal tool surface**: When attaching MCP servers or toolkits, filter exposed tools to only what the agent actually needs so schemas do not bloat the context window or degrade tool selection.
- **Layered guard pipeline**: Order checks from cheapest to most expensive before invoking the primary agent:
  1. Query/source filtering
  2. Idempotency / deduplication check in the database
  3. Deterministic rule filters (e.g., automated senders, self-sent messages, allow/block lists)
  4. Lightweight triage/classification (or prompt-level refusal/ignore path)
  5. Full agent execution with RAG and side-effect tools
- **Safe side effects**: Any action with external impact (sending messages, webhooks, writes) should be logged, idempotent, and gated by explicit policy or confirmation hooks when appropriate.

---

## 4. RAG & Persistence

- **Chunking**: Never embed arbitrary-length documents as a single vector. Extract text cleanly, split along natural boundaries (paragraphs, lines, sentences) with configurable `chunk_size` and `chunk_overlap`, and store chunk metadata (`source`, `chunk_index`, `total_chunks`).
- **Async database access**:
  - Use async-native drivers compatible with the target OS event loop (e.g., `asyncpg` works cleanly across Linux and Windows `ProactorEventLoop`).
  - Disable prepared statement caches (`statement_cache_size=0`) when connecting through transaction poolers (e.g., PgBouncer / Supabase).
- **Durable state**: Avoid storing long-lived session history or OAuth state only in process memory (`app.state` dicts) when moving beyond single-process development; persist them in Postgres or Redis.
- **Worker scaling**: Background pollers inside FastAPI `lifespan` are appropriate for a single worker process. For multi-worker deployments, run pollers in a dedicated worker entrypoint or guard each tick with a distributed/advisory lock.

---

## 5. Evals, Testing & Observability

- **Evaluations (`src/evals/`)**:
  - Maintain an automated eval dataset covering: (a) grounded RAG answers, (b) fallback/escalation triggers, (c) out-of-scope refusal without hallucination, and (d) irrelevant-input triage.
  - Run evals against **isolated in-memory stubs** for DB/webhooks/external APIs so eval runs are fast, repeatable, and never trigger real side effects.
- **Tests (`tests/`)**:
  - Unit test chunking, auth/token verification, deterministic guards, and API endpoints (`TestClient`).
- **Observability & Error Tracking**:
  - Record failed background jobs with `status="failed"` and the exception summary in the DB so failures are inspectable and retryable.
  - Instrument model requests, tool latencies, token usage, and rate-limit (`429`) errors with OpenTelemetry / structured logging.

---

## 6. Security & Credentials

- Store all secrets in `.env` using `pydantic.SecretStr` in `settings.py`; keep `.env.example` up to date with empty placeholders.
- Never commit `.env`, OAuth `token.json` / `credentials.json`, or API keys.
- Use constant-time comparison (`hmac.compare_digest`) for credential checks and signed, expiring tokens (`Authorization: Bearer`) for admin endpoints.
- Never log or return raw secret values in error messages or API responses.

---

## 7. Frontend / Admin Dashboard (When Included)

- Keep the UI minimal, responsive, and accessible with full **dark/light theme** support.
- Route API calls through a single typed client (`src/lib/api.ts`) with centralized auth header injection and `401` handling.
- In local development, proxy `/api/*` to the backend via Vite config to avoid CORS friction.
