import base64
import hashlib
import hmac
import json
import time

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.settings import Settings

_bearer_scheme = HTTPBearer(auto_error=False)
_TOKEN_TTL_SECONDS = 60 * 60 * 24  # 24 hours


def _signing_key(settings: Settings) -> bytes:
    if settings.admin_session_secret is not None:
        raw = settings.admin_session_secret.get_secret_value()
    elif settings.admin_password is not None:
        raw = f"admin-session:{settings.admin_username}:{settings.admin_password.get_secret_value()}"
    else:
        raw = "unconfigured-admin-secret"
    return hashlib.sha256(raw.encode("utf-8")).digest()


def verify_admin_credentials(
    settings: Settings, username: str, password: str
) -> bool:
    """Validate username and password against .env Settings."""
    if settings.admin_password is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="ADMIN_PASSWORD is not configured in .env.",
        )
    expected_user = settings.admin_username
    expected_pass = settings.admin_password.get_secret_value()
    user_ok = hmac.compare_digest(username.encode("utf-8"), expected_user.encode("utf-8"))
    pass_ok = hmac.compare_digest(password.encode("utf-8"), expected_pass.encode("utf-8"))
    return user_ok and pass_ok


def create_admin_token(settings: Settings, username: str) -> str:
    """Create a signed HMAC-SHA256 bearer token for the admin dashboard."""
    payload = {"sub": username, "exp": int(time.time()) + _TOKEN_TTL_SECONDS}
    payload_b64 = base64.urlsafe_b64encode(
        json.dumps(payload, separators=(",", ":")).encode("utf-8")
    ).decode("ascii")
    sig = hmac.new(
        _signing_key(settings), payload_b64.encode("ascii"), hashlib.sha256
    ).hexdigest()
    return f"{payload_b64}.{sig}"


def verify_admin_token(settings: Settings, token: str) -> str:
    """Verify a signed admin bearer token and return the username."""
    if "." not in token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token format."
        )
    payload_b64, sig = token.split(".", 1)
    expected_sig = hmac.new(
        _signing_key(settings), payload_b64.encode("ascii"), hashlib.sha256
    ).hexdigest()
    if not hmac.compare_digest(sig, expected_sig):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token signature."
        )
    try:
        payload = json.loads(base64.urlsafe_b64decode(payload_b64.encode("ascii")))
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Malformed token."
        ) from exc

    if int(payload.get("exp", 0)) < int(time.time()):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Session expired."
        )
    return str(payload.get("sub", ""))


def require_admin(
    request: Request,
    creds: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
) -> str:
    """FastAPI dependency that enforces a valid admin Bearer token."""
    if creds is None or creds.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required.",
        )
    settings: Settings = request.app.state.settings
    return verify_admin_token(settings, creds.credentials)
