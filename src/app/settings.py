from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


DEFAULT_SYSTEM_PROMPT = (
    "You are a helpful, accurate, and polite customer support agent. "
    "Always search the knowledge base (`search_knowledge_base`) before answering "
    "policy, product, or account questions. Do not invent information that is not "
    "in the knowledge base. If the knowledge base does not contain the answer, "
    "or if the request requires human intervention (such as refunds, disputes, or "
    "account changes), call `escalate_to_human` with a clear reason and let the "
    "customer know a human specialist will follow up."
)


class Settings(BaseSettings):
    """Application and agent configuration loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # FastAPI / Server settings
    app_name: str = "Customer Support Agent"
    app_version: str = "0.1.0"
    environment: Literal["development", "staging", "production"] = "development"
    debug: bool = False
    host: str = "0.0.0.0"
    port: int = Field(default=8000, ge=1, le=65535)
    cors_origins: list[str] = Field(default_factory=lambda: ["*"])

    # LLM / Provider credentials
    llm_model: str = "google:gemini-3.1-flash-lite"
    openai_api_key: SecretStr | None = None
    gemini_api_key: SecretStr | None = None
    anthropic_api_key: SecretStr | None = None

    # PydanticAI agent settings
    agent_max_retries: int = Field(default=2, ge=0)
    agent_temperature: float = Field(default=0.2, ge=0.0, le=2.0)
    agent_max_tokens: int | None = Field(default=None, ge=1)
    agent_timeout_seconds: float = Field(default=30.0, gt=0.0)
    agent_system_prompt: str = DEFAULT_SYSTEM_PROMPT

    # Gmail MCP settings
    gmail_mcp_enabled: bool = False
    gmail_mcp_transport: Literal["stdio", "streamable_http", "sse"] = "stdio"
    gmail_mcp_command: str = "npx"
    gmail_mcp_args: list[str] = Field(
        default_factory=lambda: ["-y", "@gongrzhe/server-gmail-autoauth-mcp"]
    )
    gmail_mcp_url: str | None = None
    gmail_mcp_headers: dict[str, str] = Field(default_factory=dict)
    gmail_mcp_approval_choice: Literal[
        "ALLOW_ONCE", "ALLOW_AUDIENCE_ALWAYS", "ALLOW_TOOL_ALWAYS", "DENY_ONCE"
    ] = "ALLOW_ONCE"
    gmail_mcp_allowed_tools: list[str] = Field(
        default_factory=lambda: [
            "send_message",
            "reply",
            "create_draft",
            "get_thread",
            "get_message",
            "search_threads",
        ]
    )
    mcp_config_file: Path | None = None

    # Google OAuth2 settings (for Gmail MCP authentication)
    google_client_id: str | None = None
    google_client_secret: SecretStr | None = None
    google_refresh_token: SecretStr | None = None
    gmail_token_file: Path = Path("token.json")
    gmail_oauth_scopes: list[str] = Field(
        default_factory=lambda: [
            "https://www.googleapis.com/auth/gmail.send",
            "https://www.googleapis.com/auth/gmail.readonly",
            "https://www.googleapis.com/auth/gmail.modify",
        ]
    )

    # Supabase Postgres + pgvector settings
    database_url: SecretStr | None = None
    embedding_model: str = "gemini-embedding-001"
    embedding_dimensions: int = Field(default=768, ge=128, le=2000)
    kb_chunk_size: int = Field(default=800, ge=100, le=8000)
    kb_chunk_overlap: int = Field(default=150, ge=0, le=2000)

    # Slack escalation webhook
    slack_webhook_url: SecretStr | None = None

    # 1-minute Gmail poller settings
    poller_enabled: bool = False
    poller_interval_seconds: int = Field(default=60, ge=10)
    poller_query: str = "in:inbox is:unread"
    poller_max_threads: int = Field(default=10, ge=1, le=50)

    # Gmail labeling settings
    gmail_labeling_enabled: bool = True
    gmail_label_processed: str = "Processed by AI"
    gmail_label_escalated: str = "Escalated"
    gmail_label_ignored: str | None = None

    # Admin dashboard credentials
    admin_username: str = "admin"
    admin_password: SecretStr | None = None
    admin_session_secret: SecretStr | None = None


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings instance."""
    return Settings()
