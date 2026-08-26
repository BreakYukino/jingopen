import json
import re
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest
from starlette.testclient import TestClient

from src.api import main
from src.api.main import app
from src.services.admin.runtime_backup import RuntimeBackupService
from src.services.ingestion.service import ChatService
from src.storage.relational.affinity_repo import AffinityRepository
from src.storage.relational.generation_event_repo import GenerationEventRepository
from src.storage.relational.jsonl_memory_repo import JsonlMemoryRepository
from src.storage.relational.relationship_memory_repo import RelationshipMemoryRepository
from src.storage.relational.retrieval_event_repo import RetrievalEventRepository
from src.storage.relational.session_archive_repo import SessionArchiveRepository

TEST_ADMIN_TOKEN = "test-admin-token-" + "a" * 48
client = TestClient(app, headers={"X-AImemory-Admin-Token": TEST_ADMIN_TOKEN})


@pytest.fixture(autouse=True)
def isolate_runtime_chat_service(monkeypatch, tmp_path) -> None:
    service = ChatService(
        repo=JsonlMemoryRepository(tmp_path / "web_memories.jsonl"),
        affinity_repo=AffinityRepository(tmp_path / "affinity"),
        relationship_memory_repo=RelationshipMemoryRepository(tmp_path / "relationship_memories.jsonl"),
        session_archive_repo=SessionArchiveRepository(
            archive_dir=tmp_path / "session_archives",
        ),
    )
    monkeypatch.setattr(main, "chat_service", service)


def test_health() -> None:
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"


def test_speech_stream_proxies_pcm_and_preserves_turn_id(monkeypatch) -> None:
    class FakeStream:
        closed = False
        sample_rate = 24000
        audio_format = "s16le"
        upstream_request_id = "upstream-1"

        def iter_bytes(self):
            yield b"\x01\x00"
            yield b"\x02\x00"

        def close(self):
            self.closed = True

    stream = FakeStream()

    class FakeSpeechService:
        settings = SimpleNamespace(sample_rate=24000)
        status = {"provider": "gpt-sovits", "enabled": True, "configured": True}

        def open_stream(self, text, turn_id, attempt):
            assert text == "你好。"
            assert turn_id == "turn-speech-1"
            assert attempt == 0
            return stream

    monkeypatch.setattr(main, "speech_service", FakeSpeechService())

    response = client.post(
        "/v1/speech/stream",
        json={"text": "你好。", "turn_id": "turn-speech-1"},
    )

    assert response.status_code == 200
    assert response.content == b"\x01\x00\x02\x00"
    assert response.headers["content-type"].startswith("application/octet-stream")
    assert response.headers["x-audio-sample-rate"] == "24000"
    assert response.headers["x-audio-format"] == "s16le"
    assert response.headers["x-turn-id"] == "turn-speech-1"
    assert response.headers["x-upstream-request-id"] == "upstream-1"
    assert stream.closed is True


@pytest.mark.parametrize(
    ("error", "status_code"),
    [
        (main.SpeechNotConfiguredError("not configured"), 503),
        (main.SpeechBusyError("busy"), 409),
        (main.SpeechUnavailableError("private failure"), 502),
    ],
)
def test_speech_stream_maps_service_errors(monkeypatch, error, status_code) -> None:
    class FailingSpeechService:
        settings = SimpleNamespace(sample_rate=32000)

        def open_stream(self, text, turn_id, attempt):
            raise error

    monkeypatch.setattr(main, "speech_service", FailingSpeechService())

    response = client.post("/v1/speech/stream", json={"text": "你好。"})

    assert response.status_code == status_code
    if status_code == 502:
        assert "private failure" not in response.text


def test_invalid_speech_config_degrades_without_breaking_app(monkeypatch) -> None:
    def fail_to_load():
        raise ValueError("private path and prompt")

    monkeypatch.setattr(main, "load_speech_settings", fail_to_load)

    service = main.build_speech_service()

    assert service.status["enabled"] is False
    assert service.status["configured"] is False
    assert service.status["last_error"] == "Invalid voice configuration: ValueError"


def test_chat_reads_memory_but_does_not_write_during_runtime() -> None:
    payload = {
        "user_id": "u100",
        "session_id": "s1",
        "message": "我喜欢徒步和咖啡",
    }
    chat_resp = client.post("/v1/chat", json=payload)
    assert chat_resp.status_code == 200
    data = chat_resp.json()
    assert data["decision"]["action"] == "none"
    assert data["decision"]["reason"] == "archive_review_only"

    list_resp = client.get("/v1/memories/u100")
    assert list_resp.status_code == 200
    list_data = list_resp.json()
    assert list_data["user_id"] == "u100"
    assert list_data["memories"] == []


def test_stream_chat_emits_sse_deltas_done_metadata_and_persists_exchange(
    monkeypatch, tmp_path
) -> None:
    class StreamingGenerator:
        def generate(self, *args, **kwargs):
            raise AssertionError("stream endpoint must use stream_generate")

        def stream_generate(self, *args, **kwargs):
            yield "你"
            yield "好"

    archive_repo = SessionArchiveRepository(tmp_path / "session_archives")
    generation_event_repo = GenerationEventRepository(tmp_path / "generation_events.jsonl")
    service = ChatService(
        generator=StreamingGenerator(),
        affinity_repo=AffinityRepository(tmp_path / "affinity"),
        relationship_memory_repo=RelationshipMemoryRepository(
            tmp_path / "relationship_memories.jsonl"
        ),
        session_archive_repo=archive_repo,
        generation_event_repo=generation_event_repo,
    )
    monkeypatch.setattr(main, "chat_service", service)

    response = client.post(
        "/v1/chat/stream",
        json={
            "user_id": "stream-user",
            "session_id": "stream-session",
            "turn_id": "turn-stream-1",
            "message": "你好",
        },
    )

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert 'event: delta\ndata: {"text":"你"}' in response.text
    assert 'event: delta\ndata: {"text":"好"}' in response.text
    assert "event: done" in response.text
    done_line = next(
        line for line in response.text.splitlines() if line.startswith("data:") and '"reply"' in line
    )
    done = json.loads(done_line.removeprefix("data: "))
    assert done["turn_id"] == "turn-stream-1"
    assert done["reply"] == "你好"
    assert done["decision"]["reason"] == "archive_review_only"
    draft = next((tmp_path / "session_drafts").rglob("*.json"))
    saved = json.loads(draft.read_text(encoding="utf-8"))
    assert [turn["content"] for turn in saved["turns"]] == ["你好", "你好"]
    assert {turn["turn_id"] for turn in saved["turns"]} == {"turn-stream-1"}
    metric = generation_event_repo.recent()[0]
    assert metric["turn_id"] == "turn-stream-1"
    assert metric["outcome"] == "success"
    assert metric["streaming"] is True
    assert metric["output_chars"] == 2
    assert "你好" not in json.dumps(metric, ensure_ascii=False)


def test_stream_chat_does_not_persist_incomplete_reply(tmp_path) -> None:
    class InterruptedGenerator:
        def generate(self, *args, **kwargs):
            raise AssertionError

        def stream_generate(self, *args, **kwargs):
            yield "半截"
            raise RuntimeError("upstream disconnected")

    service = ChatService(
        generator=InterruptedGenerator(),
        affinity_repo=AffinityRepository(tmp_path / "affinity"),
        relationship_memory_repo=RelationshipMemoryRepository(
            tmp_path / "relationship_memories.jsonl"
        ),
        session_archive_repo=SessionArchiveRepository(tmp_path / "session_archives"),
    )

    events = service.stream_chat(
        main.ChatRequest(user_id="stream-user", session_id="interrupted", message="你好")
    )
    assert next(events).delta == "半截"
    with pytest.raises(RuntimeError, match="upstream disconnected"):
        next(events)
    assert not (tmp_path / "session_drafts").exists()


def test_stream_chat_replays_completed_turn_id_without_regenerating(monkeypatch, tmp_path) -> None:
    class CountingGenerator:
        def __init__(self) -> None:
            self.calls = 0

        def stream_generate(self, *args, **kwargs):
            self.calls += 1
            yield "只生成一次"

    generator = CountingGenerator()
    archive_repo = SessionArchiveRepository(tmp_path / "session_archives")
    service = ChatService(
        generator=generator,
        affinity_repo=AffinityRepository(tmp_path / "affinity"),
        relationship_memory_repo=RelationshipMemoryRepository(
            tmp_path / "relationship_memories.jsonl"
        ),
        session_archive_repo=archive_repo,
    )
    monkeypatch.setattr(main, "chat_service", service)
    payload = {
        "user_id": "stream-user",
        "session_id": "retry-session",
        "turn_id": "stable-turn-id",
        "message": "请回复",
    }

    first = client.post("/v1/chat/stream", json=payload)
    second = client.post("/v1/chat/stream", json=payload)

    assert first.status_code == 200
    assert second.status_code == 200
    assert generator.calls == 1
    assert "idempotent_replay" in second.text
    draft = json.loads(next((tmp_path / "session_drafts").rglob("*.json")).read_text(encoding="utf-8"))
    assert draft["message_count"] == 2


def test_stream_chat_consumer_cancellation_does_not_persist_partial_reply(tmp_path) -> None:
    class CancellableGenerator:
        def generate(self, *args, **kwargs):
            raise AssertionError

        def stream_generate(self, *args, **kwargs):
            yield "半截"
            yield "不应保存"

    generation_event_repo = GenerationEventRepository(tmp_path / "generation_events.jsonl")
    service = ChatService(
        generator=CancellableGenerator(),
        affinity_repo=AffinityRepository(tmp_path / "affinity"),
        relationship_memory_repo=RelationshipMemoryRepository(
            tmp_path / "relationship_memories.jsonl"
        ),
        session_archive_repo=SessionArchiveRepository(tmp_path / "session_archives"),
        generation_event_repo=generation_event_repo,
    )
    events = service.stream_chat(
        main.ChatRequest(user_id="stream-user", session_id="cancelled", message="你好")
    )

    assert next(events).delta == "半截"
    events.close()

    assert not (tmp_path / "session_drafts").exists()
    assert generation_event_repo.recent()[0]["outcome"] == "cancelled"


def test_admin_generation_metrics_returns_content_free_summary(monkeypatch, tmp_path) -> None:
    repo = GenerationEventRepository(tmp_path / "generation_events.jsonl")
    repo.record(
        {
            "route": "responses",
            "outcome": "success",
            "first_token_ms": 12.5,
            "duration_ms": 25.0,
            "output_chars": 8,
        }
    )
    monkeypatch.setattr(main, "generation_event_repo", repo)

    response = client.get("/v1/admin/generation-metrics?limit=10")

    assert response.status_code == 200
    data = response.json()
    assert data["sample_size"] == 1
    assert data["outcomes"] == {"success": 1}
    assert data["routes"] == {"responses": 1}
    assert data["average_first_token_ms"] == 12.5


def test_admin_runtime_backup_create_validate_list_and_restore(monkeypatch, tmp_path) -> None:
    data_root = tmp_path / "processed"
    data_root.mkdir()
    runtime_file = data_root / "web_memories.jsonl"
    runtime_file.write_text("before", encoding="utf-8")
    service = RuntimeBackupService(data_root, tmp_path / "backups")
    monkeypatch.setattr(main, "runtime_backup_service", service)
    monkeypatch.setattr(main, "schedule_server_shutdown", lambda delay_seconds=0.5: None)

    created_response = client.post("/v1/admin/runtime-backups")
    assert created_response.status_code == 200
    backup_name = created_response.json()["backup_name"]

    listed = client.get("/v1/admin/runtime-backups").json()["backups"]
    assert listed[0]["backup_name"] == backup_name
    assert listed[0]["valid"] is True
    assert client.get(f"/v1/admin/runtime-backups/validate/{backup_name}").json()["valid"] is True
    download = client.get(f"/v1/admin/runtime-backups/download/{backup_name}")
    assert download.status_code == 200
    assert download.headers["content-type"] == "application/zip"

    runtime_file.write_text("after", encoding="utf-8")
    restore = client.post(
        "/v1/admin/runtime-backups/restore",
        json={"backup_name": backup_name, "confirmed": True},
    )
    assert restore.status_code == 200
    assert restore.json()["restart_required"] is True
    assert runtime_file.read_text(encoding="utf-8") == "before"


def test_admin_runtime_restore_requires_confirmation(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(
        main,
        "runtime_backup_service",
        RuntimeBackupService(tmp_path / "processed", tmp_path / "backups"),
    )

    response = client.post(
        "/v1/admin/runtime-backups/restore",
        json={"backup_name": "missing.zip", "confirmed": False},
    )

    assert response.status_code == 400
    assert "明确确认" in response.json()["detail"]


def test_chat_endpoints_reject_concurrent_request_for_same_session(monkeypatch, tmp_path) -> None:
    started = threading.Event()
    release = threading.Event()

    class BlockingGenerator:
        def generate(self, *args, **kwargs):
            return "另一会话完成"

        def stream_generate(self, message, *args, **kwargs):
            if message == "第一条":
                started.set()
                assert release.wait(timeout=5)
            yield "完成"

    service = ChatService(
        generator=BlockingGenerator(),
        affinity_repo=AffinityRepository(tmp_path / "affinity"),
        relationship_memory_repo=RelationshipMemoryRepository(
            tmp_path / "relationship_memories.jsonl"
        ),
        session_archive_repo=SessionArchiveRepository(tmp_path / "session_archives"),
    )
    monkeypatch.setattr(main, "chat_service", service)
    result = {}

    def first_request() -> None:
        with TestClient(app, headers={"X-AImemory-Admin-Token": TEST_ADMIN_TOKEN}) as first_client:
            result["response"] = first_client.post(
                "/v1/chat/stream",
                json={"user_id": "same-user", "session_id": "same-session", "message": "第一条"},
            )

    thread = threading.Thread(target=first_request)
    thread.start()
    assert started.wait(timeout=5)
    try:
        conflicting = client.post(
            "/v1/chat",
            json={"user_id": "same-user", "session_id": "same-session", "message": "第二条"},
        )
        independent = client.post(
            "/v1/chat",
            json={"user_id": "same-user", "session_id": "other-session", "message": "另一会话"},
        )
    finally:
        release.set()
        thread.join(timeout=5)

    assert conflicting.status_code == 409
    assert independent.status_code == 200
    assert independent.json()["reply"] == "另一会话完成"
    assert result["response"].status_code == 200


def test_frontend_chat_endpoint_uses_auditable_retrieval_pipeline(monkeypatch, tmp_path) -> None:
    from src.core.memory.models import MemoryRecord

    memory_repo = JsonlMemoryRepository(tmp_path / "web_memories.jsonl")
    memory_repo.add(MemoryRecord("coffee", "live2d_test", "preference", "用户喜欢手冲咖啡"))
    event_path = tmp_path / "retrieval_events.jsonl"
    service = ChatService(
        repo=memory_repo,
        affinity_repo=AffinityRepository(tmp_path / "affinity"),
        relationship_memory_repo=RelationshipMemoryRepository(tmp_path / "relationship_memories.jsonl"),
        session_archive_repo=SessionArchiveRepository(tmp_path / "session_archives"),
        retrieval_event_repo=RetrievalEventRepository(event_path),
    )
    monkeypatch.setattr(main, "chat_service", service)

    response = client.post(
        "/v1/chat",
        json={
            "user_id": "live2d_test",
            "session_id": "browser_session",
            "message": "我喜欢什么咖啡？",
            "current_transcript": [],
        },
    )

    assert response.status_code == 200
    data = response.json()
    assert [item["memory_id"] for item in data["retrieved_memories"]] == ["coffee"]
    trace = data["retrieval_trace"]
    assert trace["intent"] == "factual"
    assert trace["selected_memory_ids"] == ["coffee"]
    assert trace["candidates"][0]["route_scores"]["bm25_char"] > 0
    assert trace["candidates"][0]["rme_scores"]["total"] > 0
    event = json.loads(event_path.read_text(encoding="utf-8").strip())
    assert event["query_id"] == trace["query_id"]


def test_chat_generator_only_skips_memory_pipeline(monkeypatch, tmp_path) -> None:
    class CapturingGenerator:
        def __init__(self) -> None:
            self.calls = []

        def generate(
            self,
            message,
            memories,
            affinity_context=None,
            recent_archives=None,
            time_context=None,
            current_transcript=None,
        ):
            self.calls.append(
                {
                    "message": message,
                    "memories": memories,
                    "affinity_context": affinity_context,
                    "recent_archives": recent_archives,
                    "time_context": time_context,
                    "current_transcript": current_transcript,
                }
            )
            return "generator reply"

    generator = CapturingGenerator()
    memory_path = tmp_path / "memories.jsonl"
    relationship_memory_path = tmp_path / "relationship_memories.jsonl"
    retrieval_event_path = tmp_path / "retrieval_events.jsonl"
    service = ChatService(
        repo=JsonlMemoryRepository(memory_path),
        generator=generator,
        affinity_repo=AffinityRepository(tmp_path / "affinity"),
        relationship_memory_repo=RelationshipMemoryRepository(relationship_memory_path),
        retrieval_event_repo=RetrievalEventRepository(retrieval_event_path),
        session_archive_repo=SessionArchiveRepository(
            archive_dir=tmp_path / "session_archives",
        ),
    )
    monkeypatch.setattr(main, "chat_service", service)

    response = client.post(
        "/v1/chat",
        json={
            "user_id": "research_generator_only",
            "session_id": "generator_only_session",
            "message": "请只作为大模型生成器回复",
            "current_transcript": [{"role": "user", "content": "前文"}],
            "generator_only": True,
        },
    )

    assert response.status_code == 200
    data = response.json()
    assert data["reply"] == "generator reply"
    assert data["decision"]["action"] == "none"
    assert data["decision"]["reason"] == "generator_only"
    assert data["retrieved_memories"] == []
    assert generator.calls[0]["memories"] == []
    assert generator.calls[0]["affinity_context"] is None
    assert generator.calls[0]["recent_archives"] == []
    assert generator.calls[0]["current_transcript"] == [{"role": "user", "content": "前文"}]
    assert not memory_path.exists()
    assert not relationship_memory_path.exists()
    assert not retrieval_event_path.exists()
    assert not (tmp_path / "session_archives" / "research_generator_only").exists()


def test_memory_systems_api_separates_ordinary_and_rme_memories(monkeypatch, tmp_path) -> None:
    from src.core.memory.models import MemoryRecord
    from src.core.relationship_memory.models import RelationshipMemoryRecord

    memory_path = tmp_path / "web_memories.jsonl"
    relationship_memory_path = tmp_path / "relationship_memories.jsonl"
    repo = JsonlMemoryRepository(memory_path)
    relationship_repo = RelationshipMemoryRepository(relationship_memory_path)
    repo.add(MemoryRecord("ordinary_1", "live2d_test", "preference", "用户喜欢咖啡"))
    relationship_repo.add(
        RelationshipMemoryRecord(
            memory_id="rme_1",
            user_id="live2d_test",
            kind="reflection",
            content="用户低落时不要长篇说教，先短句接住。",
        )
    )
    service = ChatService(
        repo=repo,
        affinity_repo=AffinityRepository(tmp_path / "affinity"),
        relationship_memory_repo=relationship_repo,
        session_archive_repo=SessionArchiveRepository(archive_dir=tmp_path / "session_archives"),
    )
    monkeypatch.setattr(main, "chat_service", service)

    response = client.get("/v1/memory-systems/live2d_test")

    assert response.status_code == 200
    data = response.json()
    assert data["ordinary_memories"][0]["memory_id"] == "ordinary_1"
    assert data["relationship_memories"][0]["memory_id"] == "rme_1"


def test_session_end_archives_transcript_for_manual_iteration(monkeypatch, tmp_path) -> None:
    service = ChatService(
        repo=JsonlMemoryRepository(tmp_path / "memories.jsonl"),
        affinity_repo=AffinityRepository(tmp_path / "affinity"),
        relationship_memory_repo=RelationshipMemoryRepository(tmp_path / "relationship_memories.jsonl"),
        session_archive_repo=SessionArchiveRepository(
            archive_dir=tmp_path / "session_archives",
        ),
    )
    monkeypatch.setattr(main, "chat_service", service)

    chat_resp = client.post(
        "/v1/chat",
        json={
            "user_id": "live2d_test",
            "session_id": "session_exit_test",
            "message": "今天和小景聊到了校园展览",
        },
    )
    assert chat_resp.status_code == 200

    end_resp = client.post(
        "/v1/session/end",
        json={
            "user_id": "live2d_test",
            "session_id": "session_exit_test",
            "reason": "test_exit",
        },
    )

    assert end_resp.status_code == 200
    data = end_resp.json()
    assert data["archived"] is True
    assert data["message_count"] == 2
    assert set(data) == {"archived", "session_id", "message_count", "archive_path"}
    archive_path = Path(data["archive_path"])
    assert archive_path.exists()
    assert re.match(r"\d{8}_\d{6}(?:_.+)?\.json", archive_path.name)
    assert not (tmp_path / "session_reviews.jsonl").exists()
    assert "今天和小景聊到了校园展览" in archive_path.read_text(encoding="utf-8")


def test_session_end_prefers_frontend_full_transcript(monkeypatch, tmp_path) -> None:
    service = ChatService(
        repo=JsonlMemoryRepository(tmp_path / "memories.jsonl"),
        affinity_repo=AffinityRepository(tmp_path / "affinity"),
        relationship_memory_repo=RelationshipMemoryRepository(tmp_path / "relationship_memories.jsonl"),
        session_archive_repo=SessionArchiveRepository(
            archive_dir=tmp_path / "session_archives",
        ),
    )
    monkeypatch.setattr(main, "chat_service", service)

    response = client.post(
        "/v1/session/end",
        json={
            "user_id": "live2d_test",
            "session_id": "frontend_full",
            "reason": "manual_exit",
            "transcript": [
                {"role": "system", "content": "Live2D 聊天伴侣已启动。"},
                {"role": "user", "content": "你好"},
                {"role": "assistant", "content": "我是小景啊。"},
                {"role": "system", "content": "API Key 已保存。"},
            ],
        },
    )

    assert response.status_code == 200
    data = response.json()
    assert data["archived"] is True
    assert data["message_count"] == 4
    archive_path = Path(data["archive_path"])
    assert re.match(r"\d{8}_\d{6}(?:_.+)?\.json", archive_path.name)
    archive_text = archive_path.read_text(encoding="utf-8")
    assert "Live2D 聊天伴侣已启动。" in archive_text
    assert "API Key 已保存。" in archive_text
    assert "frontend_transcript" in archive_text


def test_generic_chat_runs_retrieval_and_passes_time_context(monkeypatch, tmp_path) -> None:
    class CapturingGenerator:
        def __init__(self) -> None:
            self.calls = []

        def generate(
            self,
            message,
            memories,
            affinity_context=None,
            recent_archives=None,
            time_context=None,
            current_transcript=None,
        ):
            self.calls.append(
                {
                    "message": message,
                    "memories": memories,
                    "affinity_context": affinity_context,
                    "recent_archives": recent_archives,
                    "time_context": time_context,
                    "current_transcript": current_transcript,
                }
            )
            return "ok"

    memory_path = tmp_path / "web_memories.jsonl"
    archive_dir = tmp_path / "session_archives"
    user_dir = archive_dir / "live2d_test"
    user_dir.mkdir(parents=True)
    prior_archive = {
        "user_id": "live2d_test",
        "session_id": "prior_session",
        "ended_at": "2026-06-20T08:00:00+08:00",
        "turns": [
            {"role": "system", "content": "hidden system"},
            {"role": "user", "content": "上一轮我说想接着聊"},
            {"role": "assistant", "content": "那我记着这个话题。"},
        ],
    }
    (user_dir / "prior_session.json").write_text(
        json.dumps(prior_archive, ensure_ascii=False),
        encoding="utf-8",
    )
    (user_dir / "current_session.json").write_text(
        json.dumps(
            {
                "user_id": "live2d_test",
                "session_id": "current_session",
                "ended_at": "2026-06-20T09:00:00+08:00",
                "turns": [{"role": "user", "content": "current should be excluded"}],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    generator = CapturingGenerator()
    service = ChatService(
        repo=JsonlMemoryRepository(memory_path),
        generator=generator,
        affinity_repo=AffinityRepository(tmp_path / "affinity"),
        relationship_memory_repo=RelationshipMemoryRepository(tmp_path / "relationship_memories.jsonl"),
        session_archive_repo=SessionArchiveRepository(archive_dir=archive_dir),
    )
    monkeypatch.setattr(main, "chat_service", service)

    response = client.post(
        "/v1/chat",
        json={
            "user_id": "live2d_test",
            "session_id": "current_session",
            "message": "你好",
            "current_transcript": [{"role": "assistant", "content": "下午好呀。"}],
        },
    )

    assert response.status_code == 200
    assert generator.calls
    call = generator.calls[0]
    assert call["time_context"].timezone == "Asia/Shanghai"
    assert call["recent_archives"] == []
    assert call["current_transcript"] == [{"role": "assistant", "content": "下午好呀。"}]
    assert not memory_path.exists() or "上一轮我说想接着聊" not in memory_path.read_text(encoding="utf-8")


def test_long_chat_injects_relevant_older_current_session_fragment(monkeypatch, tmp_path) -> None:
    class CapturingGenerator:
        def __init__(self) -> None:
            self.calls = []

        def stream_generate(
            self,
            message,
            memories,
            affinity_context=None,
            recent_archives=None,
            time_context=None,
            current_transcript=None,
        ):
            self.calls.append(
                {
                    "recent_archives": recent_archives,
                    "current_transcript": current_transcript,
                }
            )
            yield "记得，是周五下午。"

    archive_repo = SessionArchiveRepository(tmp_path / "session_archives")
    for index in range(15):
        message = "面试安排在周五下午" if index == 0 else f"普通聊天第{index}轮"
        archive_repo.append_exchange("long-user", "long-session", message, f"回复第{index}轮")
    generator = CapturingGenerator()
    service = ChatService(
        generator=generator,
        affinity_repo=AffinityRepository(tmp_path / "affinity"),
        relationship_memory_repo=RelationshipMemoryRepository(
            tmp_path / "relationship_memories.jsonl"
        ),
        session_archive_repo=archive_repo,
    )
    monkeypatch.setattr(main, "chat_service", service)

    response = client.post(
        "/v1/chat/stream",
        json={
            "user_id": "long-user",
            "session_id": "long-session",
            "message": "面试安排是在什么时候？",
            "current_transcript": [
                {"role": "user", "content": f"最近消息{index}"} for index in range(24)
            ],
        },
    )

    assert response.status_code == 200
    assert "event: done" in response.text
    done_line = next(
        line for line in response.text.splitlines() if line.startswith("data:") and '"reply"' in line
    )
    done = json.loads(done_line.removeprefix("data: "))
    assert done["retrieval_trace"]["archive_session_ids"] == []
    fragments = generator.calls[0]["recent_archives"]
    assert fragments[0]["context_scope"] == "current_session"
    assert fragments[0]["turns"][0]["content"] == "面试安排在周五下午"


def test_chat_does_not_update_affinity_by_local_rules(monkeypatch, tmp_path) -> None:
    affinity_dir = tmp_path / "affinity"
    service = ChatService(
        repo=JsonlMemoryRepository(tmp_path / "memories.jsonl"),
        affinity_repo=AffinityRepository(affinity_dir),
        relationship_memory_repo=RelationshipMemoryRepository(tmp_path / "relationship_memories.jsonl"),
        session_archive_repo=SessionArchiveRepository(
            archive_dir=tmp_path / "session_archives",
        ),
    )
    monkeypatch.setattr(main, "chat_service", service)

    response = client.post(
        "/v1/chat",
        json={
            "user_id": "live2d_test",
            "session_id": "no_local_affinity",
            "message": "我又想起我们一起准备校园展览",
        },
    )

    assert response.status_code == 200
    assert not (affinity_dir / "live2d_test.json").exists()
    assert not (affinity_dir / "live2d_test.events.jsonl").exists()


def test_manual_session_end_can_request_server_shutdown(monkeypatch, tmp_path) -> None:
    service = ChatService(
        repo=JsonlMemoryRepository(tmp_path / "memories.jsonl"),
        affinity_repo=AffinityRepository(tmp_path / "affinity"),
        relationship_memory_repo=RelationshipMemoryRepository(tmp_path / "relationship_memories.jsonl"),
        session_archive_repo=SessionArchiveRepository(
            archive_dir=tmp_path / "session_archives",
        ),
    )
    shutdown_requested = {"value": False}
    monkeypatch.setattr(main, "chat_service", service)
    monkeypatch.setattr(main, "schedule_server_shutdown", lambda: shutdown_requested.update(value=True))

    response = client.post(
        "/v1/session/end",
        json={
            "user_id": "live2d_test",
            "session_id": "shutdown_session",
            "reason": "manual_exit",
            "shutdown_server": True,
            "transcript": [{"role": "assistant", "content": "我在啦。"}],
        },
    )

    assert response.status_code == 200
    assert response.json()["archived"] is False
    assert response.json()["message_count"] == 0
    assert not (tmp_path / "session_archives" / "live2d_test" / "shutdown_session.json").exists()
    assert shutdown_requested["value"] is True


def test_relationship_state_api_does_not_expose_debug_details(monkeypatch, tmp_path) -> None:
    affinity_dir = tmp_path / "affinity"
    service = ChatService(
        repo=JsonlMemoryRepository(tmp_path / "memories.jsonl"),
        affinity_repo=AffinityRepository(affinity_dir),
        relationship_memory_repo=RelationshipMemoryRepository(tmp_path / "relationship_memories.jsonl"),
        session_archive_repo=SessionArchiveRepository(
            archive_dir=tmp_path / "session_archives",
        ),
    )
    monkeypatch.setattr(main, "chat_service", service)

    chat_resp = client.post(
        "/v1/chat",
        json={
            "user_id": "live2d_test",
            "session_id": "affinity_session",
            "message": "我又想起我们一起准备校园展览",
        },
    )
    assert chat_resp.status_code == 200
    assert "affinity" not in chat_resp.json()

    response = client.get("/v1/relationship-state/live2d_test")
    assert response.status_code == 200
    data = response.json()
    assert set(data) == {"user_id", "stage", "label", "affinity", "trust", "stability"}
    assert data["stage"] == "new"
    assert data["label"] == "熟人安全"
    assert data["affinity"] == 20
    assert data["trust"] == 20
    assert data["stability"] == 20
    assert not (affinity_dir / "live2d_test.events.jsonl").exists()

    status = client.get("/v1/status").json()
    assert "affinity" not in status


def test_legacy_affinity_endpoint_returns_relationship_state(monkeypatch, tmp_path) -> None:
    service = ChatService(
        repo=JsonlMemoryRepository(tmp_path / "memories.jsonl"),
        affinity_repo=AffinityRepository(tmp_path / "affinity"),
        relationship_memory_repo=RelationshipMemoryRepository(tmp_path / "relationship_memories.jsonl"),
        session_archive_repo=SessionArchiveRepository(
            archive_dir=tmp_path / "session_archives",
        ),
    )
    monkeypatch.setattr(main, "chat_service", service)

    response = client.get("/v1/affinity/live2d_test")

    assert response.status_code == 200
    data = response.json()
    assert data["stage"] == "new"
    assert data["affinity"] == 20


def test_admin_dialogue_iteration_status_api_returns_dashboard_groups(monkeypatch) -> None:
    class StubAdminService:
        def dialogue_iteration_status(self, user_id: str = "live2d_user") -> dict[str, object]:
            return {
                "all": [{"user_id": user_id, "session_id": "s1"}],
                "pending_dialogue_iteration": [{"session_id": "s1"}],
                "completed": [],
                "anomalies": [],
            }

        def persona_docs(self) -> list[dict[str, object]]:
            return []

    monkeypatch.setattr(main, "admin_service", StubAdminService())

    response = client.get("/v1/admin/dialogue-iteration-status?user_id=live2d_user")

    assert response.status_code == 200
    data = response.json()
    assert set(data) == {
        "all",
        "pending_dialogue_iteration",
        "completed",
        "anomalies",
    }
    assert data["pending_dialogue_iteration"][0]["session_id"] == "s1"


def test_admin_archive_review_analyze_and_apply_endpoints(monkeypatch) -> None:
    class StubReviewService:
        def get_case(self, user_id: str, session_id: str):
            return {
                "case_id": f"{user_id}:{session_id}",
                "user_id": user_id,
                "session_id": session_id,
                "status": "analyzed",
                "actions": [],
            }

        def analyze(self, user_id: str, session_id: str):
            return {**self.get_case(user_id, session_id), "model": "same-model"}

        def update_draft(self, user_id: str, session_id: str, summary: str, actions: list[dict]):
            assert summary == "edited summary"
            assert actions[0]["payload"] == {"content": "edited"}
            return {**self.get_case(user_id, session_id), "summary": summary, "actions": actions}

        def apply(self, user_id: str, session_id: str, approved_action_ids: list[str]):
            assert approved_action_ids == ["a1"]
            return {**self.get_case(user_id, session_id), "status": "applied"}

    monkeypatch.setattr(main, "archive_review_service", StubReviewService())

    case_response = client.get(
        "/v1/admin/archive-review-case?user_id=live2d_user&session_id=s1"
    )
    analyze_response = client.post(
        "/v1/admin/archive-review/analyze",
        json={"user_id": "live2d_user", "session_id": "s1"},
    )
    apply_response = client.post(
        "/v1/admin/archive-review/apply",
        json={
            "user_id": "live2d_user",
            "session_id": "s1",
            "approved_action_ids": ["a1"],
        },
    )
    update_response = client.put(
        "/v1/admin/archive-review-case",
        json={
            "user_id": "live2d_user",
            "session_id": "s1",
            "summary": "edited summary",
            "actions": [
                {
                    "action_id": "a1",
                    "title": "edited title",
                    "reason": "edited reason",
                    "evidence": ["edited evidence"],
                    "payload": {"content": "edited"},
                }
            ],
        },
    )

    assert case_response.status_code == 200
    assert analyze_response.status_code == 200
    assert analyze_response.json()["model"] == "same-model"
    assert apply_response.status_code == 200
    assert apply_response.json()["status"] == "applied"
    assert update_response.status_code == 200
    assert update_response.json()["summary"] == "edited summary"


def test_admin_archive_review_update_returns_validation_error(monkeypatch) -> None:
    class InvalidDraftService:
        def update_draft(self, *_args, **_kwargs):
            raise ValueError("payload 必须是对象")

    monkeypatch.setattr(main, "archive_review_service", InvalidDraftService())

    response = client.put(
        "/v1/admin/archive-review-case",
        json={
            "user_id": "live2d_user",
            "session_id": "s1",
            "summary": "summary",
            "actions": [],
        },
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "payload 必须是对象"


def test_admin_session_archive_api_returns_turns(monkeypatch) -> None:
    class StubAdminService:
        def session_archive(self, user_id: str, session_id: str) -> dict[str, object]:
            return {
                "user_id": user_id,
                "session_id": session_id,
                "archive_name": "20260704_120000",
                "archive_path": "data/processed/session_archives/live2d_user/20260704_120000.json",
                "ended_at": "2026-07-04T04:00:00+00:00",
                "ended_at_display": "2026-07-04 12:00:00",
                "message_count": 2,
                "dialogue_iteration": "unregistered",
                "affinity_events": 0,
                "turns": [
                    {"role": "user", "content": "你好小景", "created_at": "2026-07-04T04:00:00Z"},
                    {"role": "assistant", "content": "我在呀。", "created_at": "2026-07-04T04:00:01Z"},
                ],
            }

        def dialogue_iteration_status(self, user_id: str = "live2d_user") -> dict[str, object]:
            return {}

        def persona_docs(self) -> list[dict[str, object]]:
            return []

    monkeypatch.setattr(main, "admin_service", StubAdminService())

    response = client.get("/v1/admin/session-archive?user_id=live2d_user&session_id=s1")

    assert response.status_code == 200
    data = response.json()
    assert data["session_id"] == "s1"
    assert data["turns"][0]["content"] == "你好小景"


def test_admin_dialogue_iteration_record_api_records_review(monkeypatch) -> None:
    recorded = {}

    class StubAdminService:
        def record_dialogue_iteration(self, **kwargs) -> dict[str, object]:
            recorded.update(kwargs)
            return {
                "recorded": True,
                "user_id": kwargs["user_id"],
                "session_id": kwargs["session_id"],
                "status": kwargs["status"],
            }

        def dialogue_iteration_status(self, user_id: str = "live2d_user") -> dict[str, object]:
            return {}

        def persona_docs(self) -> list[dict[str, object]]:
            return []

    monkeypatch.setattr(main, "admin_service", StubAdminService())

    response = client.post(
        "/v1/admin/dialogue-iteration-record",
        json={
            "user_id": "live2d_user",
            "session_id": "s1",
            "status": "processed",
            "archive_path": "data/processed/session_archives/live2d_user/s1.json",
            "notes": "AI味：已处理",
        },
    )

    assert response.status_code == 200
    assert response.json()["recorded"] is True
    assert recorded["notes"] == "AI味：已处理"


def test_admin_persona_docs_api_returns_read_only_documents(monkeypatch) -> None:
    class StubAdminService:
        def dialogue_iteration_status(self, user_id: str = "live2d_user") -> dict[str, object]:
            return {}

        def persona_docs(self) -> list[dict[str, object]]:
            return [
                {
                    "id": "runtime_persona",
                    "title": "运行时人格",
                    "path": "src/prompts/xiaojing_persona.md",
                    "exists": True,
                    "content": "只读预览",
                }
            ]

    monkeypatch.setattr(main, "admin_service", StubAdminService())

    response = client.get("/v1/admin/persona-docs")

    assert response.status_code == 200
    data = response.json()
    assert data["documents"][0]["id"] == "runtime_persona"
    assert data["documents"][0]["content"] == "只读预览"
