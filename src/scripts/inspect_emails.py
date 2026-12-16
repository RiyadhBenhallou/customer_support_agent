"""CLI tool to inspect processed, escalated, skipped, and failed emails."""

import argparse
import asyncio
from collections import Counter

from app.db import create_postgres_store
from app.settings import get_settings


async def _run(status: str | None, limit: int) -> None:
    settings = get_settings()
    db = create_postgres_store(settings)
    if db is None:
        raise SystemExit("DATABASE_URL is not configured in .env")

    await db.open()
    try:
        rows = await db.list_recent_processed(limit=limit, status=status)
    finally:
        await db.close()

    if not rows:
        print("No email records found.")
        return

    counts = Counter(r["status"] for r in rows)
    summary_line = ", ".join(f"{k}: {v}" for k, v in sorted(counts.items()))
    print(f"Showing {len(rows)} email(s) [{summary_line}]\n")

    for r in rows:
        ts = r["processed_at"].strftime("%Y-%m-%d %H:%M:%S")
        reason = (r.get("summary") or "").replace("\n", " ").strip()
        print(f"[{ts}] {r['status'].upper():18} | {r.get('sender') or '-'}")
        print(f"  Subject: {r.get('subject') or '(no subject)'}")
        if reason:
            print(f"  Reason : {reason[:200]}")
        print()


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Inspect processed, escalated, skipped, and failed emails."
    )
    parser.add_argument(
        "--status",
        choices=[
            "processed",
            "escalated",
            "failed",
            "ignored_unrelated",
            "ignored_automated",
            "skipped_sent",
        ],
        default=None,
        help="Filter by processing status.",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=25,
        help="Maximum number of recent emails to display (default: 25).",
    )
    args = parser.parse_args()
    asyncio.run(_run(args.status, args.limit))


if __name__ == "__main__":
    main()
