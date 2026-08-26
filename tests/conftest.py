import pytest

TEST_ADMIN_TOKEN = "test-admin-token-" + "a" * 48


@pytest.fixture(autouse=True)
def configured_admin_token(monkeypatch):
    monkeypatch.setenv("AIMEMORY_ADMIN_TOKEN", TEST_ADMIN_TOKEN)
