"""Simple HMAC-signed bearer token authentication for admin routes."""

import base64
import hashlib
import hmac
import json
import time
from typing import Optional

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.config import ADMIN_PASSWORD, FACULTY_PIN, SESSION_SECRET

TOKEN_TTL_SECONDS = 60 * 60 * 24  # 24 hours
_bearer_scheme = HTTPBearer(auto_error=False)


def _sign(payload_b64: str) -> str:
    sig = hmac.new(
        SESSION_SECRET.encode("utf-8"),
        payload_b64.encode("utf-8"),
        hashlib.sha256,
    ).digest()
    return base64.urlsafe_b64encode(sig).decode("ascii").rstrip("=")


def create_admin_token() -> str:
    payload = {"role": "admin", "exp": int(time.time()) + TOKEN_TTL_SECONDS}
    payload_bytes = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    payload_b64 = base64.urlsafe_b64encode(payload_bytes).decode("ascii").rstrip("=")
    return f"{payload_b64}.{_sign(payload_b64)}"


def verify_admin_token(token: str) -> bool:
    try:
        payload_b64, sig = token.split(".", 1)
    except ValueError:
        return False

    expected_sig = _sign(payload_b64)
    if not hmac.compare_digest(sig, expected_sig):
        return False

    padded = payload_b64 + "=" * (-len(payload_b64) % 4)
    try:
        payload = json.loads(base64.urlsafe_b64decode(padded))
    except (ValueError, json.JSONDecodeError):
        return False

    if payload.get("role") != "admin":
        return False
    if int(payload.get("exp", 0)) < int(time.time()):
        return False
    return True


def verify_password(password: str) -> bool:
    return hmac.compare_digest(password.encode("utf-8"), ADMIN_PASSWORD.encode("utf-8"))


def verify_faculty_pin(pin: str) -> bool:
    """Verify faculty PIN or admin password for manual refresh."""
    if not pin:
        return False
    return (
        hmac.compare_digest(pin.encode("utf-8"), FACULTY_PIN.encode("utf-8"))
        or hmac.compare_digest(pin.encode("utf-8"), ADMIN_PASSWORD.encode("utf-8"))
    )


def require_admin(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(_bearer_scheme),
) -> str:
    if not credentials or not verify_admin_token(credentials.credentials):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired admin session. Please log in again.",
        )
    return "admin"
