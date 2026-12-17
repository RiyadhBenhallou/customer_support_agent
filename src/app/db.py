import json
from dataclasses import dataclass
from typing import Any

import asyncpg
from pgvector.asyncpg import register_vector

from app.settings import Settings


@dataclass
class KnowledgeMatch:
    """A knowledge base chunk matched by vector similarity."""

    id: int
    title: str | None
    source: str | None
    content: str
    similarity: float


class PostgresStore:
    """Async Supabase Postgres + pgvector store for KB, poller state, and escalations."""

    def __init__(self, dsn: str, embedding_dimensions: int = 768) -> None:
        self._dsn = dsn
        self._embedding_dimensions = embedding_dimensions
        self._pool: asyncpg.Pool | None = None

    async def open(self) -> None:
        """Ensure pgvector extension, open asyncpg pool, and create tables."""
        if self._pool is not None:
            return

        # Ensure the vector extension exists before register_vector runs on pool init.
        bootstrap_conn = await asyncpg.connect(self._dsn, statement_cache_size=0)
        try:
            await bootstrap_conn.execute("CREATE EXTENSION IF NOT EXISTS vector;")
        finally:
            await bootstrap_conn.close()

        self._pool = await asyncpg.create_pool(
            dsn=self._dsn,
            min_size=1,
            max_size=5,
            init=register_vector,
            statement_cache_size=0,
        )
        await self.ensure_schema()

    async def close(self) -> None:
        """Close the asyncpg connection pool."""
        if self._pool is not None:
            await self._pool.close()
            self._pool = None

    def _require_pool(self) -> asyncpg.Pool:
        if self._pool is None:
            raise RuntimeError("PostgresStore is not open. Call open() first.")
        return self._pool

    async def ensure_schema(self) -> None:
        """Create required tables and indexes if missing."""
        pool = self._require_pool()
        dims = self._embedding_dimensions
        statements = [
            f"""
            CREATE TABLE IF NOT EXISTS knowledge_chunks (
                id BIGSERIAL PRIMARY KEY,
                title TEXT,
                source TEXT,
                content TEXT NOT NULL,
                metadata JSONB NOT NULL DEFAULT '{{}}'::jsonb,
                embedding VECTOR({dims}) NOT NULL,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            );
            """,
            """
            CREATE INDEX IF NOT EXISTS knowledge_chunks_embedding_idx
            ON knowledge_chunks
            USING hnsw (embedding vector_cosine_ops);
            """,
            """
            CREATE TABLE IF NOT EXISTS processed_emails (
                message_id TEXT PRIMARY KEY,
                thread_id TEXT NOT NULL,
                sender TEXT,
                subject TEXT,
                status TEXT NOT NULL,
                summary TEXT,
                processed_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            );
            """,
            """
            CREATE TABLE IF NOT EXISTS escalations (
                id BIGSERIAL PRIMARY KEY,
                thread_id TEXT,
                message_id TEXT,
                customer_email TEXT,
                subject TEXT,
                reason TEXT NOT NULL,
                slack_notified BOOLEAN NOT NULL DEFAULT FALSE,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            );
            """,
        ]
        async with pool.acquire() as conn:
            for stmt in statements:
                await conn.execute(stmt)

    async def add_knowledge_chunk(
        self,
        *,
        content: str,
        embedding: list[float],
        title: str | None = None,
        source: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> int:
        """Insert a knowledge base chunk and return its ID."""
        pool = self._require_pool()
        async with pool.acquire() as conn:
            row_id = await conn.fetchval(
                """
                INSERT INTO knowledge_chunks (title, source, content, metadata, embedding)
                VALUES ($1, $2, $3, $4::jsonb, $5)
                RETURNING id;
                """,
                title,
                source,
                content,
                json.dumps(metadata or {}),
                embedding,
            )
            return int(row_id)

    async def search_knowledge(
        self,
        query_embedding: list[float],
        *,
        limit: int = 5,
        min_similarity: float = 0.25,
    ) -> list[KnowledgeMatch]:
        """Search knowledge chunks by cosine similarity."""
        pool = self._require_pool()
        async with pool.acquire() as conn:
            rows = await conn.fetch(
                """
                SELECT
                    id,
                    title,
                    source,
                    content,
                    1 - (embedding <=> $1) AS similarity
                FROM knowledge_chunks
                WHERE 1 - (embedding <=> $1) >= $2
                ORDER BY embedding <=> $1
                LIMIT $3;
                """,
                query_embedding,
                min_similarity,
                limit,
            )
        return [
            KnowledgeMatch(
                id=int(r["id"]),
                title=r["title"],
                source=r["source"],
                content=r["content"],
                similarity=float(r["similarity"]),
            )
            for r in rows
        ]

    async def is_message_processed(self, message_id: str) -> bool:
        """Return True if a Gmail message ID has already been handled (non-failed)."""
        pool = self._require_pool()
        async with pool.acquire() as conn:
            val = await conn.fetchval(
                "SELECT 1 FROM processed_emails WHERE message_id = $1 AND status != 'failed';",
                message_id,
            )
            return val is not None

    async def mark_message_processed(
        self,
        *,
        message_id: str,
        thread_id: str,
        sender: str | None,
        subject: str | None,
        status: str,
        summary: str | None = None,
    ) -> None:
        """Record or update a Gmail message processing status and reason."""
        pool = self._require_pool()
        async with pool.acquire() as conn:
            await conn.execute(
                """
                INSERT INTO processed_emails (message_id, thread_id, sender, subject, status, summary)
                VALUES ($1, $2, $3, $4, $5, $6)
                ON CONFLICT (message_id) DO UPDATE SET
                    status = EXCLUDED.status,
                    summary = EXCLUDED.summary,
                    processed_at = NOW();
                """,
                message_id,
                thread_id,
                sender,
                subject,
                status,
                summary,
            )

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
        """Log a human escalation event and return its ID."""
        pool = self._require_pool()
        async with pool.acquire() as conn:
            row_id = await conn.fetchval(
                """
                INSERT INTO escalations (
                    thread_id, message_id, customer_email, subject, reason, slack_notified
                )
                VALUES ($1, $2, $3, $4, $5, $6)
                RETURNING id;
                """,
                thread_id,
                message_id,
                customer_email,
                subject,
                reason,
                slack_notified,
            )
            return int(row_id)

    async def list_recent_processed(
        self, limit: int = 20, status: str | None = None
    ) -> list[dict[str, Any]]:
        """Return recent processed email records, optionally filtered by status."""
        pool = self._require_pool()
        async with pool.acquire() as conn:
            if status:
                rows = await conn.fetch(
                    """
                    SELECT message_id, thread_id, sender, subject, status, summary, processed_at
                    FROM processed_emails
                    WHERE status = $1
                    ORDER BY processed_at DESC
                    LIMIT $2;
                    """,
                    status,
                    limit,
                )
            else:
                rows = await conn.fetch(
                    """
                    SELECT message_id, thread_id, sender, subject, status, summary, processed_at
                    FROM processed_emails
                    ORDER BY processed_at DESC
                    LIMIT $1;
                    """,
                    limit,
                )
            return [dict(r) for r in rows]

    async def list_recent_escalations(self, limit: int = 20) -> list[dict[str, Any]]:
        """Return recent human escalations."""
        pool = self._require_pool()
        async with pool.acquire() as conn:
            rows = await conn.fetch(
                """
                SELECT id, thread_id, message_id, customer_email, subject, reason, slack_notified, created_at
                FROM escalations
                ORDER BY created_at DESC
                LIMIT $1;
                """,
                limit,
            )
            return [dict(r) for r in rows]

    async def get_dashboard_stats(self) -> dict[str, Any]:
        """Return aggregate counts for the admin dashboard."""
        pool = self._require_pool()
        async with pool.acquire() as conn:
            status_rows = await conn.fetch(
                """
                SELECT status, COUNT(*)::int AS count
                FROM processed_emails
                GROUP BY status;
                """
            )
            escalation_count = await conn.fetchval(
                "SELECT COUNT(*)::int FROM escalations;"
            )
            knowledge_count = await conn.fetchval(
                "SELECT COUNT(*)::int FROM knowledge_chunks;"
            )
        return {
            "email_counts": {r["status"]: int(r["count"]) for r in status_rows},
            "escalation_count": int(escalation_count or 0),
            "knowledge_chunk_count": int(knowledge_count or 0),
        }

    async def list_knowledge_chunks(self, limit: int = 100) -> list[dict[str, Any]]:
        """Return stored knowledge base chunks without raw embedding vectors."""
        pool = self._require_pool()
        async with pool.acquire() as conn:
            rows = await conn.fetch(
                """
                SELECT id, title, source, content, metadata, created_at
                FROM knowledge_chunks
                ORDER BY created_at DESC, id DESC
                LIMIT $1;
                """,
                limit,
            )
            return [dict(r) for r in rows]

    async def delete_knowledge_chunk(self, chunk_id: int) -> bool:
        """Delete a knowledge base chunk by ID. Returns True if deleted."""
        pool = self._require_pool()
        async with pool.acquire() as conn:
            result = await conn.execute(
                "DELETE FROM knowledge_chunks WHERE id = $1;",
                chunk_id,
            )
            return result.endswith("1")


def create_postgres_store(settings: Settings) -> PostgresStore | None:
    """Create a PostgresStore if DATABASE_URL is configured."""
    if not settings.database_url:
        return None
    return PostgresStore(
        dsn=settings.database_url.get_secret_value(),
        embedding_dimensions=settings.embedding_dimensions,
    )
