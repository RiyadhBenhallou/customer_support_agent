import asyncio
import logging
from typing import Any

from pydantic_ai import Agent
from pydantic_ai.mcp import MCPToolset
from pydantic_ai.messages import ToolCallPart

from app.agent_config import AgentDeps
from app.db import PostgresStore
from app.embeddings import GeminiEmbedder
from app.settings import Settings

logger = logging.getLogger(__name__)


def _unwrap_mcp_toolset(toolset: Any) -> MCPToolset | None:
    """Return the underlying MCPToolset even if wrapped by FilteredToolset."""
    if isinstance(toolset, MCPToolset):
        return toolset
    wrapped = getattr(toolset, "wrapped", None)
    if isinstance(wrapped, MCPToolset):
        return wrapped
    return None


def _find_gmail_mcp_toolset(agent: Agent[AgentDeps, str]) -> MCPToolset | None:
    """Locate the Gmail MCPToolset attached to the agent."""
    for ts in agent.toolsets:
        mcp_ts = _unwrap_mcp_toolset(ts)
        if mcp_ts is not None and mcp_ts.id == "gmail":
            return mcp_ts
    return None


def _extract_dict(result: Any) -> dict[str, Any]:
    """Extract structured dict payload from a FastMCP CallToolResult."""
    structured = getattr(result, "structured_content", None)
    if isinstance(structured, dict):
        return structured
    data = getattr(result, "data", None)
    if hasattr(data, "model_dump"):
        return data.model_dump()
    if isinstance(data, dict):
        return data
    return {}


class GmailPoller:
    """Background poller that checks Gmail every minute for new customer emails."""

    def __init__(
        self,
        *,
        settings: Settings,
        agent: Agent[AgentDeps, str],
        db: PostgresStore,
        embedder: GeminiEmbedder | None,
    ) -> None:
        self.settings = settings
        self.agent = agent
        self.db = db
        self.embedder = embedder
        self._stop_event = asyncio.Event()
        self._task: asyncio.Task[None] | None = None
        self.last_run_summary: dict[str, Any] | None = None
        self._label_ids: dict[str, str] = {}

    async def _ensure_label_id(
        self,
        mcp_ts: MCPToolset,
        display_name: str,
        color_preset: str,
    ) -> str | None:
        """Return the Gmail labelId for display_name, creating it if missing."""
        key = display_name.strip().lower()
        if key in self._label_ids:
            return self._label_ids[key]

        list_res = await mcp_ts.client.call_tool("list_labels", {})
        labels = _extract_dict(list_res).get("labels") or []
        for lbl in labels:
            name = (lbl.get("name") or "").strip().lower()
            label_id = lbl.get("labelId") or lbl.get("id")
            if name and label_id:
                self._label_ids[name] = label_id

        if key in self._label_ids:
            return self._label_ids[key]

        create_res = await mcp_ts.client.call_tool(
            "create_label",
            {"displayName": display_name, "colorPreset": color_preset},
        )
        created = _extract_dict(create_res)
        label_id = created.get("labelId") or created.get("id")
        if label_id:
            self._label_ids[key] = label_id
            return label_id
        return None

    async def _apply_thread_labels(
        self,
        mcp_ts: MCPToolset,
        thread_id: str,
        labels_with_colors: list[tuple[str, str]],
    ) -> None:
        """Apply one or more Gmail labels to a thread without failing the poll."""
        if not self.settings.gmail_labeling_enabled or not labels_with_colors:
            return
        try:
            label_ids: list[str] = []
            for display_name, color_preset in labels_with_colors:
                label_id = await self._ensure_label_id(
                    mcp_ts, display_name, color_preset
                )
                if label_id:
                    label_ids.append(label_id)
            if label_ids:
                await mcp_ts.client.call_tool(
                    "label_thread",
                    {"threadId": thread_id, "labelIds": label_ids},
                )
        except Exception as exc:
            logger.warning(
                "Could not label thread %s (ensure gmail.modify scope is authorized): %s",
                thread_id,
                exc,
            )

    def start(self) -> None:
        """Start the background polling loop if not already running."""
        if self._task is not None and not self._task.done():
            return
        self._stop_event.clear()
        self._task = asyncio.create_task(self._run_loop(), name="gmail-poller")

    async def stop(self) -> None:
        """Signal the poller to stop and wait for it to exit."""
        self._stop_event.set()
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

    async def _run_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                self.last_run_summary = await self.poll_once()
            except Exception as exc:
                logger.exception("Gmail poller tick failed: %s", exc)
                self.last_run_summary = {"error": str(exc)}

            try:
                await asyncio.wait_for(
                    self._stop_event.wait(),
                    timeout=self.settings.poller_interval_seconds,
                )
            except TimeoutError:
                continue

    async def poll_once(self) -> dict[str, Any]:
        """Run a single poll cycle: search unread threads, process unseen messages."""
        mcp_ts = _find_gmail_mcp_toolset(self.agent)
        if mcp_ts is None:
            raise RuntimeError("Gmail MCP toolset is not attached to the agent.")

        search_res = await mcp_ts.client.call_tool(
            "search_threads",
            {
                "query": self.settings.poller_query,
                "pageSize": self.settings.poller_max_threads,
                "view": "THREAD_VIEW_SUMMARY",
            },
        )
        search_data = _extract_dict(search_res)
        threads = search_data.get("threads") or []

        processed_count = 0
        skipped_count = 0
        failed_count = 0

        for thread_summary in threads:
            thread_id = thread_summary.get("id")
            if not thread_id:
                continue

            thread_res = await mcp_ts.client.call_tool(
                "get_thread",
                {"threadId": thread_id, "messageFormat": "PLAIN_TEXT"},
            )
            thread_data = _extract_dict(thread_res)
            messages = thread_data.get("messages") or []
            if not messages:
                continue

            latest = messages[-1]
            message_id = latest.get("id")
            if not message_id:
                continue

            if await self.db.is_message_processed(message_id):
                skipped_count += 1
                continue

            labels = latest.get("labelIds") or []
            if "SENT" in labels and "INBOX" not in labels:
                await self.db.mark_message_processed(
                    message_id=message_id,
                    thread_id=thread_id,
                    sender=latest.get("sender"),
                    subject=latest.get("subject"),
                    status="skipped_sent",
                    summary="Skipped outgoing SENT-only message.",
                )
                skipped_count += 1
                continue

            sender = latest.get("sender") or "unknown"
            subject = latest.get("subject") or "(no subject)"
            body = latest.get("plaintextBody") or latest.get("snippet") or ""

            sender_lower = sender.lower()
            if any(
                token in sender_lower
                for token in ("noreply@", "no-reply@", "notifications@", "mailer-daemon@")
            ):
                await self.db.mark_message_processed(
                    message_id=message_id,
                    thread_id=thread_id,
                    sender=sender,
                    subject=subject,
                    status="ignored_automated",
                    summary=f"Ignored automated sender: {sender}",
                )
                skipped_count += 1
                continue

            prompt = (
                "An email arrived in the inbox. First decide if it is a genuine "
                "customer support inquiry.\n"
                f"- Thread ID: {thread_id}\n"
                f"- Message ID: {message_id}\n"
                f"- From: {sender}\n"
                f"- Subject: {subject}\n\n"
                f"Email body:\n{body}\n\n"
                "Instructions:\n"
                "1. If this email is personal, a newsletter, marketing, an automated "
                "notification/receipt, or unrelated to customer support, DO NOT reply "
                "and DO NOT call `escalate_to_human`. Respond ONLY with:\n"
                "   IGNORED_UNRELATED: <short reason>\n"
                "2. Otherwise, use `search_knowledge_base` to find relevant "
                "documentation.\n"
                "3. If the knowledge base answers the question clearly, reply to "
                f"the customer using `reply` with `messageId='{message_id}'`.\n"
                "4. If the knowledge base does not have the answer or human help "
                "is required, call `escalate_to_human` with the reason, customer "
                "email, subject, and a short snippet."
            )

            deps = AgentDeps(
                customer_id=sender,
                db=self.db,
                embedder=self.embedder,
                slack_webhook_url=(
                    self.settings.slack_webhook_url.get_secret_value()
                    if self.settings.slack_webhook_url
                    else None
                ),
                thread_id=thread_id,
                message_id=message_id,
            )

            try:
                result = await self.agent.run(prompt, deps=deps)
                output_text = result.output.strip()
                tool_names = {
                    part.tool_name
                    for msg in result.new_messages()
                    for part in getattr(msg, "parts", [])
                    if isinstance(part, ToolCallPart)
                }

                if output_text.startswith("IGNORED_UNRELATED"):
                    status = "ignored_unrelated"
                    labels_to_apply: list[tuple[str, str]] = (
                        [(self.settings.gmail_label_ignored, "LABEL_COLOR_PRESET_GRAY")]
                        if self.settings.gmail_label_ignored
                        else []
                    )
                elif "escalate_to_human" in tool_names:
                    status = "escalated"
                    labels_to_apply = [
                        (self.settings.gmail_label_processed, "LABEL_COLOR_PRESET_GREEN"),
                        (self.settings.gmail_label_escalated, "LABEL_COLOR_PRESET_RED"),
                    ]
                else:
                    status = "processed"
                    labels_to_apply = [
                        (self.settings.gmail_label_processed, "LABEL_COLOR_PRESET_GREEN")
                    ]

                await self._apply_thread_labels(mcp_ts, thread_id, labels_to_apply)
                await self.db.mark_message_processed(
                    message_id=message_id,
                    thread_id=thread_id,
                    sender=sender,
                    subject=subject,
                    status=status,
                    summary=output_text[:500],
                )
                if status == "ignored_unrelated":
                    skipped_count += 1
                else:
                    processed_count += 1
            except Exception as exc:
                logger.exception(
                    "Failed processing message %s (thread %s): %s",
                    message_id,
                    thread_id,
                    exc,
                )
                await self.db.mark_message_processed(
                    message_id=message_id,
                    thread_id=thread_id,
                    sender=sender,
                    subject=subject,
                    status="failed",
                    summary=f"{type(exc).__name__}: {exc}"[:500],
                )
                failed_count += 1

        return {
            "threads_found": len(threads),
            "processed": processed_count,
            "skipped": skipped_count,
            "failed": failed_count,
        }
