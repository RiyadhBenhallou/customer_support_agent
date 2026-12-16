import asyncio
import json
from collections.abc import AsyncGenerator, Generator
from pathlib import Path

import httpx2
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials

from app.settings import Settings


GOOGLE_TOKEN_URI = "https://oauth2.googleapis.com/token"


class GoogleOAuthHttpxAuth(httpx2.Auth):
    """httpx2 Auth that attaches and auto-refreshes a Google OAuth2 Bearer token."""

    def __init__(
        self,
        credentials: Credentials | None = None,
        token_file: Path | None = None,
        scopes: list[str] | None = None,
    ) -> None:
        self._credentials = credentials
        self._token_file = token_file
        self._scopes = scopes
        self._token_mtime: float | None = None
        self._lock = asyncio.Lock()

    def _ensure_credentials(self) -> Credentials:
        if self._token_file is not None:
            if not self._token_file.exists():
                self._credentials = None
                self._token_mtime = None
                raise RuntimeError(
                    "Google OAuth token not found. Authenticate via Google first."
                )
            mtime = self._token_file.stat().st_mtime
            if self._credentials is None or self._token_mtime != mtime:
                data = json.loads(self._token_file.read_text(encoding="utf-8"))
                self._credentials = Credentials.from_authorized_user_info(
                    data, self._scopes
                )
                self._token_mtime = mtime
        if self._credentials is None:
            raise RuntimeError("Google OAuth credentials are not configured.")
        return self._credentials

    def _refresh_sync(self) -> str:
        creds = self._ensure_credentials()
        if not creds.valid:
            creds.refresh(Request())
            if self._token_file is not None and self._token_file.exists():
                self._token_file.write_text(creds.to_json(), encoding="utf-8")
        if not creds.token:
            raise RuntimeError("Failed to obtain Google OAuth2 access token.")
        return creds.token

    def invalidate(self) -> None:
        """Clear cached credentials (e.g. after logout)."""
        self._credentials = None

    def auth_flow(
        self, request: httpx2.Request
    ) -> Generator[httpx2.Request, httpx2.Response, None]:
        token = self._refresh_sync()
        request.headers["Authorization"] = f"Bearer {token}"
        yield request

    async def async_auth_flow(
        self, request: httpx2.Request
    ) -> AsyncGenerator[httpx2.Request, httpx2.Response]:
        async with self._lock:
            token = await asyncio.to_thread(self._refresh_sync)
        request.headers["Authorization"] = f"Bearer {token}"
        yield request


def build_gmail_mcp_auth(settings: Settings) -> httpx2.Auth | None:
    """Build Google OAuth2 auth for the Gmail MCP HTTP transport, if configured."""
    if (
        settings.google_client_id
        and settings.google_client_secret
        and settings.google_refresh_token
        and not settings.gmail_token_file.exists()
    ):
        creds = Credentials(
            token=None,
            refresh_token=settings.google_refresh_token.get_secret_value(),
            token_uri=GOOGLE_TOKEN_URI,
            client_id=settings.google_client_id,
            client_secret=settings.google_client_secret.get_secret_value(),
            scopes=settings.gmail_oauth_scopes,
        )
        return GoogleOAuthHttpxAuth(creds)

    if settings.gmail_token_file.exists() or (
        settings.google_client_id and settings.google_client_secret
    ):
        return GoogleOAuthHttpxAuth(
            credentials=None,
            token_file=settings.gmail_token_file,
            scopes=settings.gmail_oauth_scopes,
        )

    return None
