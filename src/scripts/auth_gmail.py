"""One-time Google OAuth2 authorization helper for Gmail MCP.

Reads GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET from .env, opens a browser
for consent, saves token.json, and prints GOOGLE_REFRESH_TOKEN for .env.
"""

import argparse

from google_auth_oauthlib.flow import InstalledAppFlow

from app.settings import get_settings


def main() -> None:
    parser = argparse.ArgumentParser(description="Authorize Gmail MCP OAuth2.")
    parser.add_argument(
        "--port",
        type=int,
        default=8080,
        help="Local callback port (default: 8080 -> redirect URI http://localhost:8080/).",
    )
    args = parser.parse_args()

    settings = get_settings()
    if not settings.google_client_id or not settings.google_client_secret:
        raise SystemExit(
            "GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET must be set in .env"
        )

    redirect_uri = f"http://localhost:{args.port}/" if args.port else "http://localhost"
    client_config = {
        "installed": {
            "client_id": settings.google_client_id,
            "client_secret": settings.google_client_secret.get_secret_value(),
            "auth_uri": "https://accounts.google.com/o/oauth2/auth",
            "token_uri": "https://oauth2.googleapis.com/token",
            "redirect_uris": [redirect_uri],
        }
    }

    flow = InstalledAppFlow.from_client_config(
        client_config, scopes=settings.gmail_oauth_scopes
    )
    creds = flow.run_local_server(port=args.port)

    settings.gmail_token_file.write_text(creds.to_json(), encoding="utf-8")
    print(f"Saved OAuth credentials to {settings.gmail_token_file}")
    if creds.refresh_token:
        print(f"GOOGLE_REFRESH_TOKEN={creds.refresh_token}")


if __name__ == "__main__":
    main()
