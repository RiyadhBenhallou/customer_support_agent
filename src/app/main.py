import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse
from google_auth_oauthlib.flow import Flow
from pydantic import BaseModel, Field
from pydantic_ai.messages import ModelMessage, ToolCallPart

from app.admin_auth import (
    create_admin_token,
    require_admin,
    verify_admin_credentials,
)
from app.agent_config import AgentDeps, create_support_agent
from app.db import PostgresStore, create_postgres_store
from app.embeddings import GeminiEmbedder, create_embedder
from app.knowledge import extract_text_from_file, index_document
from app.poller import GmailPoller
from app.settings import Settings, get_settings


class ChatRequest(BaseModel):
    """Payload for sending a message to the customer support agent."""

    message: str = Field(..., min_length=1)
    session_id: str | None = None
    customer_id: str | None = None


class ToolCallSummary(BaseModel):
    """Summary of a tool call executed during an agent turn."""

    tool_name: str
    args: Any = None


class ChatResponse(BaseModel):
    """Response returned from the customer support agent."""

    reply: str
    session_id: str
    tool_calls: list[ToolCallSummary] = Field(default_factory=list)


class KnowledgeCreateRequest(BaseModel):
    """Payload for adding a knowledge base article."""

    title: str | None = None
    source: str | None = None
    content: str = Field(..., min_length=1)


class AdminLoginRequest(BaseModel):
    """Credentials payload for admin dashboard login."""

    username: str = Field(..., min_length=1)
    password: str = Field(..., min_length=1)


def _extract_tool_calls(messages: list[ModelMessage]) -> list[ToolCallSummary]:
    calls: list[ToolCallSummary] = []
    for msg in messages:
        for part in getattr(msg, "parts", []):
            if isinstance(part, ToolCallPart):
                calls.append(
                    ToolCallSummary(tool_name=part.tool_name, args=part.args_as_dict())
                )
    return calls


def _google_client_config(settings: Settings) -> dict[str, Any]:
    if not settings.google_client_id or not settings.google_client_secret:
        raise HTTPException(
            status_code=400,
            detail="GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET must be set in .env.",
        )
    return {
        "web": {
            "client_id": settings.google_client_id,
            "client_secret": settings.google_client_secret.get_secret_value(),
            "auth_uri": "https://accounts.google.com/o/oauth2/auth",
            "token_uri": "https://oauth2.googleapis.com/token",
        }
    }


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Initialize shared resources, DB pool, MCP connections, and poller."""
    settings = get_settings()
    db = create_postgres_store(settings)
    if db is not None:
        await db.open()

    embedder = create_embedder(settings)
    support_agent = create_support_agent(settings)

    app.state.settings = settings
    app.state.db = db
    app.state.embedder = embedder
    app.state.support_agent = support_agent
    app.state.sessions: dict[str, list[ModelMessage]] = {}
    app.state.oauth_flows: dict[str, Flow] = {}
    app.state.poller: GmailPoller | None = None

    try:
        async with support_agent:
            if settings.poller_enabled and db is not None and settings.gmail_mcp_enabled:
                poller = GmailPoller(
                    settings=settings,
                    agent=support_agent,
                    db=db,
                    embedder=embedder,
                )
                poller.start()
                app.state.poller = poller
            try:
                yield
            finally:
                if app.state.poller is not None:
                    await app.state.poller.stop()
    finally:
        if db is not None:
            await db.close()


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create and configure the FastAPI application."""
    resolved_settings = settings or get_settings()

    application = FastAPI(
        title=resolved_settings.app_name,
        version=resolved_settings.app_version,
        debug=resolved_settings.debug,
        lifespan=lifespan,
    )

    application.add_middleware(
        CORSMiddleware,
        allow_origins=resolved_settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @application.get("/", tags=["meta"])
    async def root() -> dict[str, str]:
        return {
            "name": resolved_settings.app_name,
            "version": resolved_settings.app_version,
            "environment": resolved_settings.environment,
            "status": "running",
        }

    @application.get("/health", tags=["meta"])
    async def health_check() -> dict[str, str]:
        return {
            "status": "ok",
            "model": resolved_settings.llm_model,
        }

    @application.post("/chat", response_model=ChatResponse, tags=["agent"])
    async def chat(payload: ChatRequest, request: Request) -> ChatResponse:
        session_id = payload.session_id or uuid.uuid4().hex
        sessions: dict[str, list[ModelMessage]] = request.app.state.sessions
        history = sessions.get(session_id)
        settings_obj: Settings = request.app.state.settings

        deps = AgentDeps(
            request_id=uuid.uuid4().hex,
            customer_id=payload.customer_id,
            db=request.app.state.db,
            embedder=request.app.state.embedder,
            slack_webhook_url=(
                settings_obj.slack_webhook_url.get_secret_value()
                if settings_obj.slack_webhook_url
                else None
            ),
        )
        result = await request.app.state.support_agent.run(
            payload.message,
            deps=deps,
            message_history=history,
        )
        sessions[session_id] = result.all_messages()

        return ChatResponse(
            reply=result.output,
            session_id=session_id,
            tool_calls=_extract_tool_calls(result.new_messages()),
        )

    @application.post("/knowledge", tags=["knowledge"])
    async def add_knowledge(
        payload: KnowledgeCreateRequest, request: Request
    ) -> dict[str, Any]:
        db: PostgresStore | None = request.app.state.db
        embedder: GeminiEmbedder | None = request.app.state.embedder
        settings_obj: Settings = request.app.state.settings
        if db is None or embedder is None:
            raise HTTPException(
                status_code=400,
                detail="DATABASE_URL and GEMINI_API_KEY must be configured.",
            )
        chunk_ids = await index_document(
            db=db,
            embedder=embedder,
            title=payload.title,
            source=payload.source,
            content=payload.content,
            chunk_size=settings_obj.kb_chunk_size,
            chunk_overlap=settings_obj.kb_chunk_overlap,
        )
        return {
            "ids": chunk_ids,
            "chunks_indexed": len(chunk_ids),
            "status": "indexed",
        }

    @application.post("/knowledge/upload", tags=["knowledge"])
    async def upload_knowledge_file(
        request: Request,
        file: UploadFile = File(...),
        title: str | None = Form(None),
    ) -> dict[str, Any]:
        db: PostgresStore | None = request.app.state.db
        embedder: GeminiEmbedder | None = request.app.state.embedder
        settings_obj: Settings = request.app.state.settings
        if db is None or embedder is None:
            raise HTTPException(
                status_code=400,
                detail="DATABASE_URL and GEMINI_API_KEY must be configured.",
            )
        filename = file.filename or "upload.txt"
        raw_bytes = await file.read()
        try:
            text = extract_text_from_file(filename, raw_bytes)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        resolved_title = title.strip() if title and title.strip() else Path(filename).stem
        chunk_ids = await index_document(
            db=db,
            embedder=embedder,
            title=resolved_title,
            source=filename,
            content=text,
            chunk_size=settings_obj.kb_chunk_size,
            chunk_overlap=settings_obj.kb_chunk_overlap,
        )
        return {
            "filename": filename,
            "title": resolved_title,
            "ids": chunk_ids,
            "chunks_indexed": len(chunk_ids),
            "status": "indexed",
        }

    @application.get("/poller/status", tags=["poller"])
    async def poller_status(request: Request) -> dict[str, Any]:
        settings_obj: Settings = request.app.state.settings
        poller: GmailPoller | None = request.app.state.poller
        return {
            "poller_enabled": settings_obj.poller_enabled,
            "running": poller is not None,
            "interval_seconds": settings_obj.poller_interval_seconds,
            "query": settings_obj.poller_query,
            "last_run_summary": poller.last_run_summary if poller else None,
        }

    @application.post("/poller/run-once", tags=["poller"])
    async def poller_run_once(request: Request) -> dict[str, Any]:
        settings_obj: Settings = request.app.state.settings
        db: PostgresStore | None = request.app.state.db
        if db is None:
            raise HTTPException(
                status_code=400, detail="DATABASE_URL must be configured."
            )
        poller: GmailPoller | None = request.app.state.poller
        if poller is None:
            poller = GmailPoller(
                settings=settings_obj,
                agent=request.app.state.support_agent,
                db=db,
                embedder=request.app.state.embedder,
            )
        summary = await poller.poll_once()
        return summary

    @application.get("/escalations", tags=["escalations"])
    async def list_escalations(request: Request) -> dict[str, Any]:
        db: PostgresStore | None = request.app.state.db
        if db is None:
            return {"escalations": []}
        rows = await db.list_recent_escalations(limit=20)
        return {"escalations": rows}

    @application.get("/poller/emails", tags=["poller"])
    async def list_poller_emails(
        request: Request,
        limit: int = 50,
        status: str | None = None,
    ) -> dict[str, Any]:
        db: PostgresStore | None = request.app.state.db
        if db is None:
            return {"emails": []}
        rows = await db.list_recent_processed(
            limit=max(1, min(limit, 200)),
            status=status or None,
        )
        return {"emails": rows}

    @application.get("/auth/google/status", tags=["auth"])
    async def google_auth_status(request: Request) -> dict[str, Any]:
        settings_obj: Settings = request.app.state.settings
        has_token = settings_obj.gmail_token_file.exists() or bool(
            settings_obj.google_refresh_token
        )
        return {
            "authenticated": has_token,
            "token_file": str(settings_obj.gmail_token_file),
            "has_client_credentials": bool(
                settings_obj.google_client_id and settings_obj.google_client_secret
            ),
            "gmail_mcp_enabled": settings_obj.gmail_mcp_enabled,
        }

    @application.get("/auth/google/login", tags=["auth"])
    async def google_auth_login(request: Request) -> dict[str, str]:
        settings_obj: Settings = request.app.state.settings
        redirect_uri = str(request.url_for("google_auth_callback"))
        flow = Flow.from_client_config(
            _google_client_config(settings_obj),
            scopes=settings_obj.gmail_oauth_scopes,
            redirect_uri=redirect_uri,
        )
        auth_url, state = flow.authorization_url(
            access_type="offline",
            prompt="consent",
            include_granted_scopes="true",
        )
        request.app.state.oauth_flows[state] = flow
        return {"auth_url": auth_url, "redirect_uri": redirect_uri}

    @application.get(
        "/auth/google/callback", name="google_auth_callback", tags=["auth"]
    )
    async def google_auth_callback(
        request: Request, code: str, state: str
    ) -> HTMLResponse:
        settings_obj: Settings = request.app.state.settings
        flow: Flow | None = request.app.state.oauth_flows.pop(state, None)
        if flow is None:
            raise HTTPException(
                status_code=400, detail="Invalid or expired OAuth state."
            )
        flow.fetch_token(code=code)
        creds = flow.credentials
        settings_obj.gmail_token_file.write_text(creds.to_json(), encoding="utf-8")
        return HTMLResponse(
            "<html><body style='font-family:sans-serif;padding:2rem;'>"
            "<h2>Google authentication succeeded</h2>"
            "<p>Your OAuth token has been saved. You can close this tab and "
            "return to the Streamlit app.</p>"
            "</body></html>"
        )

    @application.post("/auth/google/logout", tags=["auth"])
    async def google_auth_logout(request: Request) -> dict[str, bool]:
        settings_obj: Settings = request.app.state.settings
        if settings_obj.gmail_token_file.exists():
            settings_obj.gmail_token_file.unlink()
        return {"logged_out": True}

    # ------------------------------------------------------------------
    # Admin dashboard API (protected by env-configured credentials)
    # ------------------------------------------------------------------

    @application.post("/admin/login", tags=["admin"])
    async def admin_login(
        payload: AdminLoginRequest, request: Request
    ) -> dict[str, str]:
        settings_obj: Settings = request.app.state.settings
        if not verify_admin_credentials(
            settings_obj, payload.username, payload.password
        ):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid username or password.",
            )
        token = create_admin_token(settings_obj, payload.username)
        return {
            "access_token": token,
            "token_type": "bearer",
            "username": payload.username,
        }

    @application.get("/admin/me", tags=["admin"])
    async def admin_me(username: str = Depends(require_admin)) -> dict[str, str]:
        return {"username": username}

    @application.get("/admin/overview", tags=["admin"])
    async def admin_overview(
        request: Request, _admin: str = Depends(require_admin)
    ) -> dict[str, Any]:
        settings_obj: Settings = request.app.state.settings
        db: PostgresStore | None = request.app.state.db
        poller: GmailPoller | None = request.app.state.poller
        has_token = settings_obj.gmail_token_file.exists() or bool(
            settings_obj.google_refresh_token
        )
        stats = (
            await db.get_dashboard_stats()
            if db is not None
            else {
                "email_counts": {},
                "escalation_count": 0,
                "knowledge_chunk_count": 0,
            }
        )
        return {
            "app_name": settings_obj.app_name,
            "environment": settings_obj.environment,
            "model": settings_obj.llm_model,
            "allowed_tools": settings_obj.gmail_mcp_allowed_tools,
            "google_authenticated": has_token,
            "gmail_mcp_enabled": settings_obj.gmail_mcp_enabled,
            "slack_configured": bool(settings_obj.slack_webhook_url),
            "database_configured": db is not None,
            "poller": {
                "enabled": settings_obj.poller_enabled,
                "running": poller is not None,
                "interval_seconds": settings_obj.poller_interval_seconds,
                "query": settings_obj.poller_query,
                "last_run_summary": poller.last_run_summary if poller else None,
            },
            "stats": stats,
        }

    @application.get("/admin/emails", tags=["admin"])
    async def admin_emails(
        request: Request,
        limit: int = 50,
        status_filter: str | None = None,
        _admin: str = Depends(require_admin),
    ) -> dict[str, Any]:
        db: PostgresStore | None = request.app.state.db
        if db is None:
            return {"emails": []}
        rows = await db.list_recent_processed(
            limit=max(1, min(limit, 200)),
            status=status_filter or None,
        )
        return {"emails": rows}

    @application.get("/admin/escalations", tags=["admin"])
    async def admin_escalations(
        request: Request,
        limit: int = 50,
        _admin: str = Depends(require_admin),
    ) -> dict[str, Any]:
        db: PostgresStore | None = request.app.state.db
        if db is None:
            return {"escalations": []}
        rows = await db.list_recent_escalations(limit=max(1, min(limit, 200)))
        return {"escalations": rows}

    @application.get("/admin/knowledge", tags=["admin"])
    async def admin_list_knowledge(
        request: Request,
        limit: int = 100,
        _admin: str = Depends(require_admin),
    ) -> dict[str, Any]:
        db: PostgresStore | None = request.app.state.db
        if db is None:
            return {"chunks": []}
        chunks = await db.list_knowledge_chunks(limit=max(1, min(limit, 200)))
        return {"chunks": chunks}

    @application.post("/admin/knowledge", tags=["admin"])
    async def admin_add_knowledge(
        payload: KnowledgeCreateRequest,
        request: Request,
        _admin: str = Depends(require_admin),
    ) -> dict[str, Any]:
        return await add_knowledge(payload, request)

    @application.post("/admin/knowledge/upload", tags=["admin"])
    async def admin_upload_knowledge(
        request: Request,
        file: UploadFile = File(...),
        title: str | None = Form(None),
        _admin: str = Depends(require_admin),
    ) -> dict[str, Any]:
        return await upload_knowledge_file(request, file=file, title=title)

    @application.delete("/admin/knowledge/{chunk_id}", tags=["admin"])
    async def admin_delete_knowledge(
        chunk_id: int,
        request: Request,
        _admin: str = Depends(require_admin),
    ) -> dict[str, Any]:
        db: PostgresStore | None = request.app.state.db
        if db is None:
            raise HTTPException(
                status_code=400, detail="DATABASE_URL must be configured."
            )
        deleted = await db.delete_knowledge_chunk(chunk_id)
        if not deleted:
            raise HTTPException(status_code=404, detail="Knowledge chunk not found.")
        return {"deleted": True, "id": chunk_id}

    @application.post("/admin/poller/run-once", tags=["admin"])
    async def admin_poller_run_once(
        request: Request, _admin: str = Depends(require_admin)
    ) -> dict[str, Any]:
        return await poller_run_once(request)

    @application.post("/admin/chat", response_model=ChatResponse, tags=["admin"])
    async def admin_chat(
        payload: ChatRequest,
        request: Request,
        _admin: str = Depends(require_admin),
    ) -> ChatResponse:
        return await chat(payload, request)

    return application


app = create_app()
