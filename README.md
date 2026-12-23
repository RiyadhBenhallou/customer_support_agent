# Customer Support AI Agent

An autonomous customer support agent built with **FastAPI**, **PydanticAI**, **Google Gmail MCP**, **Supabase (`pgvector`)**, **Slack**, and a **React + shadcn/ui** admin dashboard.

## Demo

https://private-user-images.githubusercontent.com/157654216/755799881-4042a729-9a3e-4817-bb04-1c92cb9c48d6.mp4?jwt=eyJ0eXAiOiJKV1QiLCJhbGciOiJIUzI1NiJ9.eyJpc3MiOiJnaXRodWIuY29tIiwiYXVkIjoicmF3LmdpdGh1YnVzZXJjb250ZW50LmNvbSIsImtleSI6ImtleTUiLCJleHAiOjE3OTgwNDg0NjIsIm5iZiI6MTc5ODA0ODE2MiwicGF0aCI6Ii8xNTc2NTQyMTYvNzU1Nzk5ODgxLTQwNDJhNzI5LTlhM2UtNDgxNy1iYjA0LTFjOTJjYjljNDhkNi5tcDQ_WC1BbXotQWxnb3JpdGhtPUFXUzQtSE1BQy1TSEEyNTYmWC1BbXotQ3JlZGVudGlhbD1BS0lBVkNPRFlMU0E1M1BRSzRaQSUyRjIwMjYxMjIzJTJGdXMtZWFzdC0xJTJGczMlMkZhd3M0X3JlcXVlc3QmWC1BbXotRGF0ZT0yMDI2MTIyM1QxNzQ5MjJaJlgtQW16LUV4cGlyZXM9MzAwJlgtQW16LVNpZ25hdHVyZT1lNmVkZTJmYzMzMjI2ZTcxMGI3Y2FkZTQ3NTg3Yjg3NTkyNTRhOWFhN2E0NGUwZjZmY2UyNGI5ZGY0NGZhNTQ0JlgtQW16LVNpZ25lZEhlYWRlcnM9aG9zdCZyZXNwb25zZS1jb250ZW50LXR5cGU9dmlkZW8lMkZtcDQifQ.f0vkC359goN-fQ_0oC8KCO9NgE6eli4bjyOsOq9Ti4c

> Recorded live against the running FastAPI + React/shadcn dashboard: admin login, KPI overview, dark/light theme toggle, email log inspection, escalations, knowledge base, and live agent chat with `search_knowledge_base`.

---

## Architecture

```mermaid
flowchart LR
    Gmail["Gmail Inbox"] <-->|"MCP (Streamable HTTP + OAuth2)"| MCP["Google Gmail MCP"]
    MCP --> Poller["1-Min Background Poller"]
    Poller --> Guards["Layered Guards\n(Dedup · SENT · noreply · LLM Triage)"]
    Guards --> Agent["PydanticAI Agent\n(Gemini 3.1 Flash Lite)"]
    Agent <-->|"Vector Search\n(gemini-embedding-001)"| DB["Supabase Postgres\n+ pgvector"]
    Agent -->|"Escalations"| Slack["Slack Webhook"]
    Agent -->|"Reply + Labels"| MCP
    Dashboard["React + shadcn/ui\nAdmin Dashboard"] <-->|"Bearer Auth API"| API["FastAPI Server"]
    API --- Poller
    API --- Agent
    API --- DB
```

---

## Key Features

- **Autonomous Gmail Poller**: Polls unread inbox threads every 60 seconds inside FastAPI's `lifespan` using Google's managed Gmail MCP server (`search_threads`, `get_thread`, `reply`, `label_thread`).
- **Context-Efficient MCP**: Filters 30 Gmail MCP tools down to 6 essential tools (`send_message`, `reply`, `create_draft`, `get_thread`, `get_message`, `search_threads`) and handles MCP form elicitation (`approval_choice`) automatically.
- **Layered Guard Pipeline**:
  1. Gmail search query (`POLLER_QUERY`)
  2. Postgres deduplication (`processed_emails` table)
  3. `SENT`-only message skip
  4. Automated-sender pre-filter (`noreply@`, `no-reply@`, `notifications@`)
  5. LLM relevance triage (`IGNORED_UNRELATED` for personal/marketing mail)
- **RAG Knowledge Base**: Supports `.txt`, `.md`, `.pdf`, `.csv`, and `.json` uploads with boundary-aware text chunking, `gemini-embedding-001` embeddings (768 dims), and HNSW cosine similarity search in Supabase `pgvector`.
- **Human Escalation & Gmail Labeling**: Escalates out-of-scope, refund, or security cases to Slack with context snippets, logs them to Postgres, and applies `"Processed by AI"` / `"Escalated"` Gmail labels.
- **Admin Dashboard (`dashboard/`)**: Minimal React + Vite + Tailwind + shadcn/ui dashboard with dark/light themes, `.env`-configured login, KPI cards, filterable email/escalation logs, KB file management, and an interactive agent test chat.
- **Automated Evals (`src/evals/support_evals.py`)**: `pydantic_evals` suite testing KB grounding, escalation triggers, out-of-scope refusal, and unrelated-email triage against isolated in-memory stubs.

---

## Tech Stack

| Layer | Technology |
|---|---|
| Agent Framework | PydanticAI (`google:gemini-3.1-flash-lite`) + Pydantic Evals |
| Backend API | FastAPI + Uvicorn |
| Email Integration | Google Gmail MCP (`streamable_http` + OAuth2 auto-refresh) |
| Database & Vector Store | Supabase Postgres + `pgvector` (`asyncpg`) |
| Embeddings | Google Gemini (`gemini-embedding-001`) |
| Escalations | Slack Incoming Webhooks |
| Admin Dashboard | React, TypeScript, Vite, Tailwind CSS, shadcn/ui |

---

## Project Structure

```text
├── src/
│   ├── app/
│   │   ├── main.py            # FastAPI app, lifespan, API routes
│   │   ├── settings.py        # Pydantic BaseSettings (.env)
│   │   ├── agent_config.py    # PydanticAI agent, KB & Slack tools
│   │   ├── mcp_config.py      # Gmail MCP transport, filtering & elicitation
│   │   ├── google_auth.py     # Auto-refreshing OAuth2 httpx auth
│   │   ├── db.py              # asyncpg + pgvector store
│   │   ├── embeddings.py      # Gemini embedding client
│   │   ├── knowledge.py       # PDF/text extraction & chunking
│   │   ├── poller.py          # 1-min Gmail poller & guard pipeline
│   │   ├── slack.py           # Slack escalation webhook client
│   │   └── admin_auth.py      # Env-based admin auth & signed tokens
│   ├── evals/
│   │   └── support_evals.py   # Pydantic Evals suite (6 cases)
│   └── scripts/
│       ├── auth_gmail.py      # One-time Google OAuth helper
│       └── inspect_emails.py  # CLI email processing log inspector
├── dashboard/                 # React + shadcn/ui admin dashboard
├── streamlit_app.py           # Optional Streamlit test & OAuth UI
├── dummy_knowledge_base_and_test_emails.txt
├── CLAUDE.md                  # AI engineering architecture standards
└── pyproject.toml
```

---

## Quick Start

### 1. Install Dependencies
```bash
uv sync
cd dashboard && pnpm install && cd ..
```

### 2. Configure Environment
Copy `.env.example` to `.env` and fill in your credentials:
```bash
cp .env.example .env
```
Key variables:
- `GEMINI_API_KEY` — Google Gemini API key
- `DATABASE_URL` — Supabase Postgres connection string
- `GOOGLE_CLIENT_ID` / `GOOGLE_CLIENT_SECRET` — Google OAuth2 credentials
- `GMAIL_MCP_ENABLED=true`, `GMAIL_MCP_TRANSPORT="streamable_http"`, `GMAIL_MCP_URL="https://gmailmcp.googleapis.com/mcp/v1"`
- `SLACK_WEBHOOK_URL` — Slack incoming webhook URL
- `ADMIN_USERNAME` / `ADMIN_PASSWORD` — Admin dashboard login credentials

### 3. Authorize Google OAuth (One-Time)
```bash
uv run python src/scripts/auth_gmail.py
```

### 4. Run the Servers
Terminal 1 — FastAPI backend (and 1-min poller when `POLLER_ENABLED=true`):
```bash
uv run uvicorn app.main:app
```

Terminal 2 — React Admin Dashboard:
```bash
cd dashboard
pnpm dev
```

---

## Running Evaluations & CLI Tools

Run the isolated `pydantic_evals` suite (no live emails or Slack messages sent):
```bash
uv run python src/evals/support_evals.py
```

Inspect processed, escalated, skipped, or failed emails from the CLI:
```bash
uv run python src/scripts/inspect_emails.py --limit 25
```
