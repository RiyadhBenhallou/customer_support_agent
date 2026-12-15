import asyncio

from google import genai
from google.genai import types

from app.settings import Settings


class GeminiEmbedder:
    """Async wrapper for generating vector embeddings with Google Gemini."""

    def __init__(self, api_key: str, model: str, dimensions: int) -> None:
        self._client = genai.Client(api_key=api_key)
        self._model = model
        self._dimensions = dimensions

    def _embed_sync(self, text: str) -> list[float]:
        result = self._client.models.embed_content(
            model=self._model,
            contents=text,
            config=types.EmbedContentConfig(
                output_dimensionality=self._dimensions,
            ),
        )
        if not result.embeddings:
            raise RuntimeError("Gemini embedding response was empty.")
        return list(result.embeddings[0].values)

    async def embed(self, text: str) -> list[float]:
        """Generate an embedding vector for the given text."""
        return await asyncio.to_thread(self._embed_sync, text)


def create_embedder(settings: Settings) -> GeminiEmbedder | None:
    """Create a GeminiEmbedder if GEMINI_API_KEY is configured."""
    if not settings.gemini_api_key:
        return None
    return GeminiEmbedder(
        api_key=settings.gemini_api_key.get_secret_value(),
        model=settings.embedding_model,
        dimensions=settings.embedding_dimensions,
    )
