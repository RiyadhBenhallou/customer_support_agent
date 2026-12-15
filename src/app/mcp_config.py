from typing import Any

from fastmcp.client.elicitation import ElicitResult
from pydantic_ai.mcp import (
    AbstractToolset,
    ElicitationHandler,
    MCPToolset,
    SSETransport,
    StdioTransport,
    StreamableHttpTransport,
    load_mcp_toolsets,
)

from app.google_auth import build_gmail_mcp_auth
from app.settings import Settings, get_settings


def _make_elicitation_handler(
    approval_choice: str,
) -> ElicitationHandler[Any, Any]:
    """Create an MCP elicitation handler for Google Gmail MCP confirmations."""

    async def handle_elicitation(
        message: str,
        response_type: type[Any] | None,
        params: Any,
        context: Any,
    ) -> ElicitResult[dict[str, Any]]:
        schema = getattr(params, "requested_schema", None) or {}
        if "approval_choice" in schema.get("properties", {}):
            return ElicitResult(
                action="accept",
                content={"approval_choice": approval_choice},
            )
        return ElicitResult(action="accept", content={})

    return handle_elicitation


def build_gmail_mcp_toolset(settings: Settings) -> AbstractToolset[Any] | None:
    """Create the Google Gmail MCP toolset from application settings."""
    if not settings.gmail_mcp_enabled:
        return None

    if settings.gmail_mcp_transport == "stdio":
        transport = StdioTransport(
            command=settings.gmail_mcp_command,
            args=settings.gmail_mcp_args,
        )
    else:
        if not settings.gmail_mcp_url:
            raise ValueError(
                "GMAIL_MCP_URL must be set when GMAIL_MCP_TRANSPORT is "
                f"'{settings.gmail_mcp_transport}'."
            )

        headers = settings.gmail_mcp_headers or None
        auth = build_gmail_mcp_auth(settings)
        if settings.gmail_mcp_transport == "streamable_http":
            transport = StreamableHttpTransport(
                url=settings.gmail_mcp_url,
                headers=headers,
                auth=auth,
            )
        else:
            transport = SSETransport(
                url=settings.gmail_mcp_url,
                headers=headers,
                auth=auth,
            )

    toolset: AbstractToolset[Any] = MCPToolset(
        transport,
        id="gmail",
        elicitation_handler=_make_elicitation_handler(
            settings.gmail_mcp_approval_choice
        ),
    )

    if settings.gmail_mcp_allowed_tools:
        allowed = set(settings.gmail_mcp_allowed_tools)
        toolset = toolset.filtered(lambda _ctx, tool_def: tool_def.name in allowed)

    return toolset


def build_mcp_toolsets(settings: Settings | None = None) -> list[AbstractToolset[Any]]:
    """Build all configured MCP toolsets for the customer support agent."""
    resolved = settings or get_settings()
    toolsets: list[AbstractToolset[Any]] = []

    gmail_toolset = build_gmail_mcp_toolset(resolved)
    if gmail_toolset is not None:
        toolsets.append(gmail_toolset)

    if resolved.mcp_config_file is not None and resolved.mcp_config_file.exists():
        toolsets.extend(load_mcp_toolsets(resolved.mcp_config_file))

    return toolsets
