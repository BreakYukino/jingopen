from __future__ import annotations

import os
import time
from hashlib import sha256
from hmac import compare_digest
from hmac import new as new_hmac
from ipaddress import ip_address
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import Request

ADMIN_COOKIE_NAME = "aimemory_admin_session"
ADMIN_TOKEN_FILE = Path("admin_token.txt")
ADMIN_TOKEN_HEADER = "X-AImemory-Admin-Token"
AUTHENTICATED_SESSION_SECONDS = 12 * 60 * 60
PUBLIC_V1_PATHS = {"/v1/auth/session", "/v1/auth/status"}


def load_admin_token() -> str | None:
    env_token = os.getenv("AIMEMORY_ADMIN_TOKEN", "").strip()
    if env_token:
        return env_token
    try:
        token = ADMIN_TOKEN_FILE.read_text(encoding="utf-8-sig").strip()
    except OSError:
        return None
    return token or None


def request_admin_token(request: Request) -> str | None:
    header_token = request.headers.get(ADMIN_TOKEN_HEADER)
    if header_token:
        return header_token.strip()
    authorization = request.headers.get("Authorization", "")
    scheme, _, value = authorization.partition(" ")
    if scheme.lower() == "bearer" and value.strip():
        return value.strip()
    return None


def is_admin_authenticated(request: Request) -> bool:
    if verify_admin_token(request_admin_token(request)):
        return True
    return verify_session_token(request.cookies.get(ADMIN_COOKIE_NAME))


def verify_admin_token(supplied: str | None) -> bool:
    expected = load_admin_token()
    if not expected or not supplied:
        return False
    return compare_digest(supplied.encode("utf-8"), expected.encode("utf-8"))


def create_session_token(now: int | None = None) -> str:
    admin_token = load_admin_token()
    if admin_token is None:
        raise RuntimeError("Admin token is not configured")
    issued_at = int(time.time() if now is None else now)
    expires_at = issued_at + AUTHENTICATED_SESSION_SECONDS
    payload = f"v1:{expires_at}"
    signature = new_hmac(admin_token.encode("utf-8"), payload.encode("utf-8"), sha256).hexdigest()
    return f"{payload}:{signature}"


def verify_session_token(session_token: str | None, now: int | None = None) -> bool:
    admin_token = load_admin_token()
    if admin_token is None or not session_token:
        return False
    try:
        version, expires_text, supplied_signature = session_token.split(":", 2)
        expires_at = int(expires_text)
    except (ValueError, TypeError):
        return False
    if version != "v1" or expires_at < int(time.time() if now is None else now):
        return False
    payload = f"{version}:{expires_at}"
    expected_signature = new_hmac(
        admin_token.encode("utf-8"),
        payload.encode("utf-8"),
        sha256,
    ).hexdigest()
    return compare_digest(supplied_signature, expected_signature)


def is_loopback_client(request: Request) -> bool:
    if request.client is None:
        return False
    host = request.client.host.strip("[]")
    if host == "testclient":
        return True
    try:
        return ip_address(host).is_loopback
    except ValueError:
        return host.lower() == "localhost"


def has_allowed_host_header(request: Request) -> bool:
    host_header = request.headers.get("host", "")
    try:
        hostname = urlsplit(f"//{host_header}").hostname
    except ValueError:
        return False
    return bool(hostname and hostname.lower() in {"127.0.0.1", "localhost", "::1", "testserver"})
