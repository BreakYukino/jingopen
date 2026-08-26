from starlette.testclient import TestClient

from src.api import main
from src.api.main import app

TEST_ADMIN_TOKEN = "test-admin-token-" + "a" * 48
client = TestClient(app, headers={"X-AImemory-Admin-Token": TEST_ADMIN_TOKEN})


def test_live2d_index_is_served() -> None:
    response = client.get("/")
    assert response.status_code == 200
    assert "AI Memory Live2D Companion" in response.text
    assert response.headers["cache-control"] == "no-store"
    assert "/web/styles.css?v=" in response.text
    assert "/web/app.js?v=" in response.text
    assert 'script type="module"' in response.text
    assert "cdn.jsdelivr.net" not in response.text
    assert "api-key-form" in response.text
    assert "auth-form" in response.text
    assert "auth-token-input" in response.text
    assert "model-input" in response.text
    assert "base-url-input" in response.text
    assert "exit-session" in response.text
    assert "stop-generation" in response.text
    assert "voice-toggle" in response.text
    assert "stop-speech" in response.text
    assert "voice-status" in response.text
    assert "退出并保存" in response.text
    assert "relationship-label" in response.text
    assert "relationship-progress" in response.text
    assert "model-auto" in response.text
    assert "model-gaze" in response.text
    assert "model-mesh" in response.text
    assert "model-microphone" in response.text
    assert "model-speech-test" in response.text
    assert "model-reset" in response.text
    assert 'class="admin-entry"' in response.text
    assert 'href="/admin"' in response.text
    assert ">管理</a>" in response.text
    assert "memory-list" not in response.text


def test_live2d_static_script_is_served() -> None:
    response = client.get("/web/app.js")
    styles = client.get("/web/styles.css")
    puppet = client.get("/web/puppet/xiaojing.js")
    engine = client.get("/web/puppet/engine.js")
    model = client.get("/web/models/xiaojing/xiaojing.model.json")
    texture = client.get("/web/models/xiaojing/textures/12-face.png")
    assert response.status_code == 200
    assert styles.status_code == 200
    assert puppet.status_code == 200
    assert engine.status_code == 200
    assert model.status_code == 200
    assert texture.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert styles.headers["cache-control"] == "no-store"
    assert "initLive2D" in response.text
    assert 'import { XiaojingPuppet } from "./puppet/xiaojing.js"' in response.text
    assert 'const MODEL_URL = "/web/models/xiaojing/xiaojing.model.json"' in response.text
    assert "live2dModel.setSpeaking(busy)" in response.text
    assert "live2dModel.react()" in response.text
    assert "syncModelControls" in response.text
    assert "setMicrophoneEnabled" in response.text
    assert "export class XiaojingPuppet" in puppet.text
    assert "setAutoMotion" in puppet.text
    assert "setGazeFollow" in puppet.text
    assert "setMeshVisible" in puppet.text
    assert "setSpeechTest" in puppet.text
    assert "setMicrophoneEnabled" in puppet.text
    assert "getControlState" in puppet.text
    assert "export class PuppetRenderer" in engine.text
    assert model.json()["format"] == "xiaojing-puppet"
    assert model.json()["version"] == 1
    assert len(model.json()["layers"]) == 24
    assert "/v1/auth/session" in response.text
    assert "/v1/auth/status" in response.text
    assert "initializeAuthentication" in response.text
    assert "/v1/session/end" in response.text
    assert "endSessionNow" in response.text
    assert "sendBeacon" in response.text
    assert 'navigator.sendBeacon("/v1/session/end", blob)' in response.text
    assert "if (navigator.sendBeacon && navigator.sendBeacon" in response.text
    assert "keepalive: true" in response.text
    assert "transcript" in response.text
    assert "shutdown_server: shutdownServer" in response.text
    assert "buildEndSessionPayload(reason, true)" in response.text
    assert "buildEndSessionPayload(reason, false)" in response.text
    assert "/v1/relationship-state/" in response.text
    assert "/v1/opening-greeting" in response.text
    assert "appendOpeningGreeting" in response.text
    assert "refreshRelationshipState" in response.text
    assert "SESSION_STORAGE_KEY" in response.text
    assert "loadSessionState" in response.text
    assert "persistSessionState" in response.text
    assert "restoreTranscript" in response.text
    assert "buildCurrentTranscript" in response.text
    assert "CURRENT_TRANSCRIPT_MAX_ITEMS = 24" in response.text
    assert "CURRENT_TRANSCRIPT_MAX_CHARS = 12000" in response.text
    assert "current_transcript: currentTranscript" in response.text
    assert "shouldSkipSilentEndForAdminNavigation" in response.text
    assert "ADMIN_NAVIGATION_KEY" in response.text
    assert "等我一下" in response.text
    assert "/v1/chat/stream" in response.text
    assert "AbortController" in response.text
    assert "consumeSse" in response.text
    assert "stopGenerationEl" in response.text
    assert "StreamingSpeechPlayer" in response.text
    assert "/v1/speech/stream" in response.text
    assert "schedulePcm" in response.text
    assert "speechPlayer.pushText" in response.text
    assert "createTurnId" in response.text
    assert "commitExchange" in response.text
    assert "data.turn_id !== turnId" in response.text
    assert 'appendMessage("user", message, { persist: false })' in response.text
    assert "openingGreeting" in response.text
    assert 'appendMessage("assistant", data.greeting || openingGreeting())' in response.text
    assert "appendOpeningGreeting();" in response.text
    assert "if (!transcript.length)" in response.text
    assert 'appendMessage("assistant", "我在啦。")' not in response.text
    assert "早上好呀。" in response.text
    assert "中午好。" in response.text
    assert "下午好呀。" in response.text
    assert "晚上好。" in response.text
    assert "还没睡啊。" in response.text
    assert ".admin-entry" in styles.text


def test_admin_dashboard_is_served() -> None:
    response = client.get("/admin")

    assert response.status_code == 200
    assert "小景后台管理" in response.text
    assert "admin-auth-form" in response.text
    assert "admin-token-input" in response.text
    assert "归档审阅" in response.text
    assert "AI 复盘" in response.text
    assert "批准并应用" in response.text
    assert "对话归档" in response.text
    assert "归档名" in response.text
    assert "结束时间" in response.text
    assert "记忆系统" in response.text
    assert "小景人格" in response.text
    assert "数据安全" in response.text
    assert 'id="backup-create"' in response.text
    assert 'id="backup-restore"' in response.text
    assert 'id="summary-affinity-detail"' in response.text
    assert 'id="summary-generation"' in response.text
    assert 'id="summary-speech"' in response.text
    assert 'id="review-search"' in response.text
    assert 'id="review-selection-tools"' in response.text
    assert 'id="review-save"' in response.text
    assert "/web/admin.css?v=" in response.text
    assert "/web/admin.js?v=" in response.text


def test_admin_static_assets_are_served() -> None:
    script = client.get("/web/admin.js")
    styles = client.get("/web/admin.css")

    assert script.status_code == 200
    assert styles.status_code == 200
    assert "/v1/admin/dialogue-iteration-status" in script.text
    assert "/v1/auth/session" in script.text
    assert "/v1/auth/status" in script.text
    assert "/v1/auth/logout" in script.text
    assert "/v1/admin/session-archive" in script.text
    assert "/v1/admin/archive-review/analyze" in script.text
    assert "/v1/admin/archive-review/apply" in script.text
    assert 'method: "PUT"' in script.text
    assert "/v1/admin/archive-review-case" in script.text
    assert "/v1/admin/persona-docs" in script.text
    assert "/v1/admin/generation-metrics" in script.text
    assert "/v1/admin/runtime-backups" in script.text
    assert "/v1/memory-systems/" in script.text
    assert "/v1/relationship-state/" in script.text
    assert 'window.location.href = `/?launch=${new Date().toISOString().replace(/\\D/g, "").slice(0, 14)}`' in script.text
    assert "archive_name" in script.text
    assert "ended_at_display" in script.text
    assert "proposal-payload" in script.text
    assert "innerHTML = `" not in script.text
    assert ".review-workbench" in styles.text
    assert ".turn-list" in styles.text
    assert ".admin-shell" in styles.text


def test_runtime_status_is_served() -> None:
    response = client.get("/v1/status")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"
    assert "llm" in data
    assert data["speech"]["provider"] == "gpt-sovits"
    assert set(data["embedding"]) == {"enabled", "provider", "model", "ready", "error"}
    assert "memory_store" in data


def test_opening_greeting_api_uses_beijing_time() -> None:
    response = client.get("/v1/opening-greeting")
    assert response.status_code == 200
    data = response.json()
    assert data["timezone"] == "Asia/Shanghai"
    assert data["period"] in {"早上", "中午", "下午", "晚上", "深夜"}
    assert data["greeting"] in {"早上好呀。", "中午好。", "下午好呀。", "晚上好。", "还没睡啊。"}
    assert data["date"]
    assert data["weekday"]
    assert data["iso_datetime"]


def test_configure_api_key_refreshes_runtime(monkeypatch, tmp_path) -> None:
    key_file = tmp_path / "apikey.txt"
    model_file = tmp_path / "model.txt"
    base_url_file = tmp_path / "base_url.txt"
    monkeypatch.setattr("src.utils.settings.API_KEY_FILE", key_file)
    monkeypatch.setattr("src.utils.settings.MODEL_FILE", model_file)
    monkeypatch.setattr("src.utils.settings.BASE_URL_FILE", base_url_file)
    monkeypatch.setattr("src.api.main.chat_service", main.ChatService())

    response = client.post(
        "/v1/config/api-key",
        json={
            "api_key": "sk-test-local-key",
            "model": "gpt-5.5",
            "base_url": "https://api.sailapi.top",
        },
    )

    assert response.status_code == 200
    assert response.json()["key_detected"] is True
    assert response.json()["model"] == "gpt-5.5"
    assert response.json()["base_url"] == "https://api.sailapi.top/v1"
    assert key_file.read_text(encoding="utf-8") == "sk-test-local-key"
    assert model_file.read_text(encoding="utf-8") == "gpt-5.5"
    assert base_url_file.read_text(encoding="utf-8") == "https://api.sailapi.top/v1"


def test_delete_and_clear_memories(monkeypatch) -> None:
    from src.core.memory.models import MemoryRecord

    service = main.ChatService()
    monkeypatch.setattr("src.api.main.chat_service", service)

    service.repo.add(MemoryRecord("m1", "live2d_test", "preference", "我喜欢轻音乐"))
    service.repo.add(MemoryRecord("m2", "live2d_test", "fact", "我住在杭州"))

    memories = client.get("/v1/memories/live2d_test").json()["memories"]
    assert len(memories) == 2

    delete_response = client.delete(f"/v1/memories/live2d_test/{memories[0]['memory_id']}")
    assert delete_response.status_code == 200
    assert delete_response.json()["deleted"] is True

    clear_response = client.delete("/v1/memories/live2d_test")
    assert clear_response.status_code == 200
    assert clear_response.json()["deleted_count"] == 1
    assert client.get("/v1/memories/live2d_test").json()["memories"] == []
