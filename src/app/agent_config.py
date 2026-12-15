import os
from dataclasses import dataclass

from pydantic_ai import Agent
from pydantic_ai.settings import ModelSettings

from app.mcp_config import build_mcp_toolsets
from app.settings import Settings, get_settings


@dataclass
class AgentDeps:
    """Runtime dependencies passed to the customer support agent."""

    request_id: str | None = None
    customer_id: str | None = None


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

    return Agent(
        model=resolved_settings.llm_model,
        instructions=resolved_settings.agent_system_prompt,
        retries=resolved_settings.agent_max_retries,
        model_settings=build_model_settings(resolved_settings),
        deps_type=AgentDeps,
        toolsets=toolsets,
    )
