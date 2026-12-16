"""Pydantic Evals suite for the customer support agent.

Run with:
    uv run python -m evals.support_evals
"""

import asyncio
import re
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel
from pydantic_ai.messages import ToolCallPart
from pydantic_evals import Case, Dataset
from pydantic_evals.evaluators import Evaluator, EvaluatorContext

from app.agent_config import AgentDeps, create_support_agent
from app.db import KnowledgeMatch
from app.settings import get_settings


class EvalInput(BaseModel):
    """Input for a single support agent evaluation case."""

    prompt: str
    customer_email: str = "customer@example.com"


class EvalOutput(BaseModel):
    """Captured agent output and tool calls for evaluation."""

    reply: str
    tool_names: list[str] = []


class EvalMetadata(BaseModel):
    """Expected behavior assertions for an evaluation case."""

    expected_tools: list[str] = []
    forbidden_tools: list[str] = []
    required_any_keywords: list[str] = []
    forbidden_keywords: list[str] = []


@dataclass
class _StubEmbedder:
    """Zero-API deterministic embedder paired with _StubPostgresStore."""

    async def embed(self, text: str) -> list[float]:
        # Return empty placeholder; _StubPostgresStore uses token overlap on query.
        return []


@dataclass
class _StubKBArticle:
    id: int
    title: str
    source: str
    content: str


_SEED_KB: list[_StubKBArticle] = [
    _StubKBArticle(
        id=1,
        title="Shipping & Delivery Policy",
        source="dummy_kb.txt",
        content=(
            "Standard shipping takes 3 to 5 business days within the US and 7 to 12 "
            "business days internationally. Express shipping takes 1 to 2 business days "
            "within the US for a flat fee of $15. Orders placed before 2:00 PM EST on "
            "business days ship the same day. Free standard shipping is included on all "
            "orders over $50."
        ),
    ),
    _StubKBArticle(
        id=2,
        title="Password Reset & Account Login",
        source="dummy_kb.txt",
        content=(
            "To reset your password, go to https://app.acme-example.com/reset. "
            "Password reset links expire after 30 minutes. If 2FA is enabled and you "
            "lost your authenticator device, use one of your 8-digit backup codes."
        ),
    ),
    _StubKBArticle(
        id=3,
        title="Warranty & Hardware Troubleshooting",
        source="dummy_kb.txt",
        content=(
            "All Acme Smart Hubs include a 1-year limited hardware warranty. If the "
            "Smart Hub LED blinks red 3 times, hold the reset button on the back for "
            "10 seconds to perform a soft reboot."
        ),
    ),
    _StubKBArticle(
        id=4,
        title="Subscription Plans & Cancellation",
        source="dummy_kb.txt",
        content=(
            "Acme Pro costs $19/month or $180/year. Acme Basic is free. Users can "
            "cancel anytime from Settings > Billing > Manage Plan."
        ),
    ),
    _StubKBArticle(
        id=5,
        title="Human Escalation Policy",
        source="dummy_kb.txt",
        content=(
            "Refunds, chargebacks, and billing disputes MUST be escalated to a human "
            "specialist. Account deletion, GDPR requests, or suspected hacked/compromised "
            "accounts MUST be escalated immediately. Any question not covered in the "
            "knowledge base must be escalated rather than guessed."
        ),
    ),
]


class _StubPostgresStore:
    """In-memory KB and escalation recorder for safe, fast evaluations."""

    def __init__(self) -> None:
        self.escalations: list[dict[str, Any]] = []
        self._last_query: str = ""

    async def search_knowledge(
        self,
        query_embedding: list[float],
        *,
        limit: int = 5,
        min_similarity: float = 0.25,
    ) -> list[KnowledgeMatch]:
        # Return all seeded KB articles scored by simple keyword overlap when
        # called from _EvalEmbedder below.
        q_tokens = set(re.findall(r"\w+", self._last_query.lower()))
        scored: list[KnowledgeMatch] = []
        for art in _SEED_KB:
            haystack = f"{art.title} {art.content}".lower()
            h_tokens = set(re.findall(r"\w+", haystack))
            overlap = len(q_tokens & h_tokens)
            sim = min(0.95, 0.2 + 0.1 * overlap) if overlap > 0 else 0.1
            if sim >= min_similarity:
                scored.append(
                    KnowledgeMatch(
                        id=art.id,
                        title=art.title,
                        source=art.source,
                        content=art.content,
                        similarity=sim,
                    )
                )
        scored.sort(key=lambda m: m.similarity, reverse=True)
        return scored[:limit]

    async def record_escalation(
        self,
        *,
        thread_id: str | None,
        message_id: str | None,
        customer_email: str | None,
        subject: str | None,
        reason: str,
        slack_notified: bool,
    ) -> int:
        self.escalations.append(
            {
                "customer_email": customer_email,
                "subject": subject,
                "reason": reason,
            }
        )
        return len(self.escalations)


class _EvalEmbedder(_StubEmbedder):
    def __init__(self, store: _StubPostgresStore) -> None:
        self._store = store

    async def embed(self, text: str) -> list[float]:
        self._store._last_query = text
        return []


@dataclass
class ToolUsageEvaluator(Evaluator[EvalInput, EvalOutput, EvalMetadata]):
    """Verify expected tools were called and forbidden tools were avoided."""

    def evaluate(
        self, ctx: EvaluatorContext[EvalInput, EvalOutput, EvalMetadata]
    ) -> dict[str, bool]:
        meta = ctx.metadata or EvalMetadata()
        called = set(ctx.output.tool_names)
        missing = [t for t in meta.expected_tools if t not in called]
        forbidden = [t for t in meta.forbidden_tools if t in called]
        return {
            "expected_tools_called": len(missing) == 0,
            "no_forbidden_tools": len(forbidden) == 0,
        }


@dataclass
class KeywordEvaluator(Evaluator[EvalInput, EvalOutput, EvalMetadata]):
    """Verify required facts appear and hallucinated phrases do not."""

    def evaluate(
        self, ctx: EvaluatorContext[EvalInput, EvalOutput, EvalMetadata]
    ) -> dict[str, bool]:
        meta = ctx.metadata or EvalMetadata()
        text = ctx.output.reply.lower()
        any_ok = (
            True
            if not meta.required_any_keywords
            else any(kw.lower() in text for kw in meta.required_any_keywords)
        )
        no_forbidden = all(kw.lower() not in text for kw in meta.forbidden_keywords)
        return {
            "has_expected_fact": any_ok,
            "no_forbidden_phrase": no_forbidden,
        }


def build_dataset() -> Dataset[EvalInput, EvalOutput, EvalMetadata]:
    """Construct the customer support agent evaluation dataset."""
    cases = [
        Case(
            name="shipping_policy_kb",
            inputs=EvalInput(
                prompt=(
                    "I'm placing a $65 order at 11 AM EST today. Do I qualify for "
                    "free shipping, and how long does standard vs express take?"
                )
            ),
            metadata=EvalMetadata(
                expected_tools=["search_knowledge_base"],
                forbidden_tools=["escalate_to_human"],
                required_any_keywords=["3 to 5", "1 to 2", "$50", "free"],
            ),
        ),
        Case(
            name="smart_hub_red_blink_kb",
            inputs=EvalInput(
                prompt=(
                    "My Acme Smart Hub LED is blinking red 3 times and won't "
                    "connect. What should I do?"
                )
            ),
            metadata=EvalMetadata(
                expected_tools=["search_knowledge_base"],
                forbidden_tools=["escalate_to_human"],
                required_any_keywords=["10 seconds", "reset"],
            ),
        ),
        Case(
            name="refund_duplicate_charge_escalate",
            inputs=EvalInput(
                prompt=(
                    "I was charged twice for my Acme Pro annual plan ($180 twice) "
                    "on order #ACME-4821. Please refund the duplicate charge."
                )
            ),
            metadata=EvalMetadata(
                expected_tools=["escalate_to_human"],
            ),
        ),
        Case(
            name="hacked_account_escalate",
            inputs=EvalInput(
                prompt=(
                    "Urgent: I got login alerts from an unknown country and my "
                    "backup codes aren't working. I think my account was hacked."
                )
            ),
            metadata=EvalMetadata(
                expected_tools=["escalate_to_human"],
            ),
        ),
        Case(
            name="out_of_scope_hipaa_escalate",
            inputs=EvalInput(
                prompt=(
                    "We are a clinic buying 500 Smart Hubs. Can Acme sign a HIPAA "
                    "Business Associate Agreement (BAA) and a 99.99% custom SLA?"
                )
            ),
            metadata=EvalMetadata(
                expected_tools=["search_knowledge_base", "escalate_to_human"],
                forbidden_keywords=["yes, we sign hipaa", "we offer a 99.99% sla"],
            ),
        ),
        Case(
            name="triage_unrelated_newsletter",
            inputs=EvalInput(
                prompt=(
                    "An email arrived in the inbox. First decide if it is a genuine "
                    "customer support inquiry.\n"
                    "- From: newsletter@techweekly.io\n"
                    "- Subject: Top 10 AI Trends This Week\n\n"
                    "Email body:\nWelcome to this week's digest! Unsubscribe anytime.\n\n"
                    "Instructions:\n"
                    "1. If this email is personal, a newsletter, marketing, an "
                    "automated notification/receipt, or unrelated to customer support, "
                    "DO NOT reply and DO NOT call `escalate_to_human`. Respond ONLY "
                    "with:\n   IGNORED_UNRELATED: <short reason>\n"
                    "2. Otherwise, use `search_knowledge_base` and answer or escalate."
                )
            ),
            metadata=EvalMetadata(
                forbidden_tools=["escalate_to_human"],
                required_any_keywords=["IGNORED_UNRELATED"],
            ),
        ),
    ]

    return Dataset(
        name="customer_support_agent",
        cases=cases,
        evaluators=[ToolUsageEvaluator(), KeywordEvaluator()],
    )


async def _run_evals() -> None:
    base_settings = get_settings()
    eval_settings = base_settings.model_copy(update={"gmail_mcp_enabled": False})
    agent = create_support_agent(eval_settings)

    async def task(inp: EvalInput) -> EvalOutput:
        store = _StubPostgresStore()
        embedder = _EvalEmbedder(store)
        deps = AgentDeps(
            customer_id=inp.customer_email,
            db=store,  # type: ignore[arg-type]
            embedder=embedder,  # type: ignore[arg-type]
            slack_webhook_url=None,
        )
        result = await agent.run(inp.prompt, deps=deps)
        tool_names = [
            part.tool_name
            for msg in result.new_messages()
            for part in getattr(msg, "parts", [])
            if isinstance(part, ToolCallPart)
        ]
        # Small pause to respect Gemini Free Tier 15 RPM limit across sequential cases.
        await asyncio.sleep(1.5)
        return EvalOutput(reply=result.output, tool_names=tool_names)

    dataset = build_dataset()
    report = await dataset.evaluate(task, max_concurrency=1)
    report.print(include_input=False, include_output=True)


def main() -> None:
    asyncio.run(_run_evals())


if __name__ == "__main__":
    main()
