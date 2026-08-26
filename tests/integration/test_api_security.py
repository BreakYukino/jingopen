from pathlib import Path

from starlette.testclient import TestClient

from src.api import security
from src.api.main import app
from src.utils import settings

TEST_ADMIN_TOKEN = "test-admin-token-" + "a" * 48


def test_sensitive_api_requires_authentication() -> None:
    client = TestClient(app)

    response = client.get("/v1/status")

    assert response.status_code == 401
    assert response.json()["detail"] == "Admin authentication required"


def test_api_key_memory_chat_and_admin_routes_are_protected() -> None:
    client = TestClient(app)

    responses = [
        client.post(
            "/v1/config/api-key",
            json={"api_key": "sk-test-untrusted-key", "model": "gpt-test"},
        ),
        client.post(
            "/v1/chat",
            json={"user_id": "u1", "session_id": "s1", "message": "你好"},
        ),
        client.get("/v1/memories/live2d_user"),
        client.get("/v1/admin/dialogue-iteration-status"),
    ]

    assert [response.status_code for response in responses] == [401, 401, 401, 401]


def test_unauthenticated_api_key_request_cannot_write_secret(monkeypatch, tmp_path: Path) -> None:
    api_key_path = tmp_path / "apikey.txt"
    monkeypatch.setattr(settings, "API_KEY_FILE", api_key_path)
    client = TestClient(app)

    response = client.post(
        "/v1/config/api-key",
        json={"api_key": "test-api-key-should-never-be-written", "model": "gpt-test"},
    )

    assert response.status_code == 401
    assert not api_key_path.exists()


def test_sensitive_api_rejects_invalid_token() -> None:
    client = TestClient(app, headers={security.ADMIN_TOKEN_HEADER: "wrong-" + "x" * 58})

    response = client.get("/v1/admin/persona-docs")

    assert response.status_code == 401


def test_admin_login_sets_http_only_strict_cookie() -> None:
    client = TestClient(app)

    invalid = client.post("/v1/auth/session", json={"token": "wrong-" + "x" * 58})
    assert invalid.status_code == 401

    response = client.post("/v1/auth/session", json={"token": TEST_ADMIN_TOKEN})

    assert response.status_code == 200
    assert response.json() == {"authenticated": True}
    cookie = response.headers["set-cookie"].lower()
    assert security.ADMIN_COOKIE_NAME in cookie
    assert TEST_ADMIN_TOKEN not in response.headers["set-cookie"]
    assert "httponly" in cookie
    assert "samesite=strict" in cookie
    assert client.get("/v1/status").status_code == 200


def test_logout_clears_admin_session() -> None:
    client = TestClient(app)
    assert client.post("/v1/auth/session", json={"token": TEST_ADMIN_TOKEN}).status_code == 200

    response = client.post("/v1/auth/logout")

    assert response.status_code == 200
    assert response.json() == {"authenticated": False}
    assert client.get("/v1/status").status_code == 401


def test_signed_session_token_expires_and_rejects_tampering() -> None:
    session_token = security.create_session_token(now=1_000)

    assert security.verify_session_token(session_token, now=1_001) is True
    assert security.verify_session_token(session_token, now=1_000 + security.AUTHENTICATED_SESSION_SECONDS + 1) is False
    assert security.verify_session_token(session_token + "tampered", now=1_001) is False


def test_auth_status_does_not_require_authentication() -> None:
    client = TestClient(app)

    response = client.get("/v1/auth/status")

    assert response.status_code == 200
    assert response.json() == {"configured": True, "authenticated": False}


def test_invalid_host_header_is_rejected() -> None:
    client = TestClient(app)

    response = client.get("/health", headers={"Host": "attacker.example"})

    assert response.status_code == 400


def test_ipv6_loopback_host_header_is_allowed() -> None:
    client = TestClient(app)

    response = client.get("/health", headers={"Host": "[::1]:8000"})

    assert response.status_code == 200


def test_non_loopback_client_is_rejected() -> None:
    client = TestClient(app, base_url="http://localhost", client=("203.0.113.10", 50000))

    response = client.get("/health")

    assert response.status_code == 403
    assert response.json()["detail"] == "Local access only"


def test_missing_admin_token_returns_service_unavailable(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.delenv("AIMEMORY_ADMIN_TOKEN", raising=False)
    monkeypatch.setattr(security, "ADMIN_TOKEN_FILE", tmp_path / "missing-admin-token.txt")
    client = TestClient(app)

    response = client.get("/v1/status")

    assert response.status_code == 503
    assert "Admin token is not configured" in response.json()["detail"]
