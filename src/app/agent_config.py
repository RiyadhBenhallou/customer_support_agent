import os
from dataclasses import dataclass

from pydantic_ai import Agent, RunContext
from pydantic_ai.settings import ModelSettings

from app.db import PostgresStore
from app.embeddings import GeminiEmbedder
from app.mcp_config import build_mcp_toolsets
from app.settings import Settings, get_settings
from app.slack import send_slack_escalation


@dataclass
class AgentDeps:
    """Runtime dependencies passed to the customer support agent."""

    request_id: str | None = None
    customer_id: str | None = None
    db: PostgresStore | None = None
    embedder: GeminiEmbedder | None = None
    slack_webhook_url: str | None = None
    thread_id: str | None = None
    message_id: str | None = None


def _sync_provider_env(settings: Settings) -> None:
    """Populate provider API key env vars from Settings if not already set."""
    key_mapping = {
        "OPENAI_API_KEY": settings.openai_api_key,
        "GEMINI_API_KEY": settings.gemini_api_key,
        "ANTHROPIC_API_KEY": settings.anthropic_api_key,
    }
    for env_var, secret in key_mapping.items():
        if secret is not None and not os.environ.get(env_var):
            os.environ[env_var] = secret.get_secret_value()


def build_model_settings(settings: Settings) -> ModelSettings:
    """Build PydanticAI ModelSettings from application settings."""
    model_settings: ModelSettings = {
        "temperature": settings.agent_temperature,
        "timeout": settings.agent_timeout_seconds,
    }
    if settings.agent_max_tokens is not None:
        model_settings["max_tokens"] = settings.agent_max_tokens
    return model_settings


def create_support_agent(settings: Settings | None = None) -> Agent[AgentDeps, str]:
    """Create and configure the PydanticAI customer support agent."""
    resolved_settings = settings or get_settings()
    _sync_provider_env(resolved_settings)
    toolsets = build_mcp_toolsets(resolved_settings)

    agent = Agent(
        model=resolved_settings.llm_model,
        instructions=resolved_settings.agent_system_prompt,
        retries=resolved_settings.agent_max_retries,
        model_settings=build_model_settings(resolved_settings),
        deps_type=AgentDeps,
        toolsets=toolsets,
    )

    @agent.tool
    async def search_knowledge_base(
        ctx: RunContext[AgentDeps],
        query: str,
        limit: int = 5,
    ) -> str:
        """Search the support knowledge base for articles relevant to the query."""
        if ctx.deps.db is None or ctx.deps.embedder is None:
            return "Knowledge base is not configured."
        embedding = await ctx.deps.embedder.embed(query)
        matches = await ctx.deps.db.search_knowledge(embedding, limit=limit)
        if not matches:
            return "No relevant knowledge base articles found."
        sections: list[str] = []
        for idx, match in enumerate(matches, start=1):
            heading = match.title or f"Article {idx}"
            source = f" ({match.source})" if match.source else ""
            sections.append(
                f"[{idx}] {heading}{source} [similarity={match.similarity:.2f}]\n"
                f"{match.content}"
            )
        return "\n\n".join(sections)

    @agent.tool
    async def escalate_to_human(
        ctx: RunContext[AgentDeps],
        reason: str,
        customer_email: str | None = None,
        subject: str | None = None,
        message_snippet: str | None = None,
    ) -> str:
        """Escalate the inquiry to a human support specialist via Slack."""
        slack_notified = False
        if ctx.deps.slack_webhook_url:
            slack_notified = await send_slack_escalation(
                ctx.deps.slack_webhook_url,
                customer_email=customer_email or ctx.deps.customer_id,
                subject=subject,
                reason=reason,
                thread_id=ctx.deps.thread_id,
                message_snippet=message_snippet,
            )

        escalation_id: int | None = None
        if ctx.deps.db is not None:
            escalation_id = await ctx.deps.db.record_escalation(
                thread_id=ctx.deps.thread_id,
                message_id=ctx.deps.message_id,
                customer_email=customer_email or ctx.deps.customer_id,
                subject=subject,
                reason=reason,
                slack_notified=slack_notified,
            )

        return (
            f"Escalated to human support (id={escalation_id}, "
            f"slack_notified={slack_notified})."
        )

    return agent
