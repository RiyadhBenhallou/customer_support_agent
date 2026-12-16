import io
from pathlib import Path

from pypdf import PdfReader

from app.db import PostgresStore
from app.embeddings import GeminiEmbedder

TEXT_EXTENSIONS = {".txt", ".md", ".csv", ".json", ".log"}
SUPPORTED_EXTENSIONS = TEXT_EXTENSIONS | {".pdf"}


def extract_text_from_file(filename: str, data: bytes) -> str:
    """Extract plain text from an uploaded knowledge base file."""
    ext = Path(filename).suffix.lower()
    if ext not in SUPPORTED_EXTENSIONS:
        supported = ", ".join(sorted(SUPPORTED_EXTENSIONS))
        raise ValueError(
            f"Unsupported file type '{ext or 'unknown'}'. Supported: {supported}"
        )

    if ext == ".pdf":
        reader = PdfReader(io.BytesIO(data))
        pages = [page.extract_text() or "" for page in reader.pages]
        text = "\n\n".join(p.strip() for p in pages if p.strip())
    else:
        text = data.decode("utf-8", errors="replace")

    cleaned = text.strip()
    if not cleaned:
        raise ValueError(f"No readable text found in '{filename}'.")
    return cleaned


def chunk_text(
    text: str,
    *,
    chunk_size: int = 800,
    chunk_overlap: int = 150,
) -> list[str]:
    """Split text into overlapping chunks preferring paragraph/line boundaries."""
    normalized = text.strip()
    if not normalized:
        return []
    if len(normalized) <= chunk_size:
        return [normalized]

    overlap = min(chunk_overlap, max(chunk_size // 2, 0))
    chunks: list[str] = []
    start = 0
    length = len(normalized)

    while start < length:
        end = min(start + chunk_size, length)
        if end < length:
            # Prefer breaking at paragraph, newline, sentence, or space.
            split_at = -1
            for sep in ("\n\n", "\n", ". ", " "):
                pos = normalized.rfind(sep, start + chunk_size // 2, end)
                if pos != -1:
                    split_at = pos + len(sep)
                    break
            if split_at > start:
                end = split_at

        chunk = normalized[start:end].strip()
        if chunk:
            chunks.append(chunk)

        if end >= length:
            break
        start = max(end - overlap, start + 1)

    return chunks


async def index_document(
    *,
    db: PostgresStore,
    embedder: GeminiEmbedder,
    content: str,
    title: str | None = None,
    source: str | None = None,
    chunk_size: int = 800,
    chunk_overlap: int = 150,
) -> list[int]:
    """Chunk a document, embed each chunk, and store them in Postgres."""
    chunks = chunk_text(
        content,
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
    )
    chunk_ids: list[int] = []
    total = len(chunks)
    for idx, chunk in enumerate(chunks):
        embedding = await embedder.embed(chunk)
        chunk_id = await db.add_knowledge_chunk(
            title=title,
            source=source,
            content=chunk,
            metadata={"chunk_index": idx, "total_chunks": total},
            embedding=embedding,
        )
        chunk_ids.append(chunk_id)
    return chunk_ids
