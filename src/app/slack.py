import httpx2 as httpx


async def send_slack_escalation(
    webhook_url: str,
    *,
    customer_email: str | None,
    subject: str | None,
    reason: str,
    thread_id: str | None = None,
    message_snippet: str | None = None,
) -> bool:
    """Post an escalation alert to a Slack incoming webhook."""
    lines = [
        "*Customer Support Escalation Needed*",
        f"*From:* {customer_email or 'unknown'}",
        f"*Subject:* {subject or '(no subject)'}",
        f"*Reason:* {reason}",
    ]
    if thread_id:
        lines.append(f"*Gmail Thread ID:* `{thread_id}`")
    if message_snippet:
        trimmed = message_snippet.strip()[:400]
        lines.append(f"*Snippet:*\n```{trimmed}```")

    payload = {"text": "\n".join(lines)}
    async with httpx.AsyncClient(timeout=10.0) as client:
        response = await client.post(webhook_url, json=payload)
        response.raise_for_status()
    return True
