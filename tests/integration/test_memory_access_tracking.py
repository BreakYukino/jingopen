import json

from src.api.schemas import ChatRequest
from src.core.memory.models import MemoryRecord
from src.services.ingestion.service import ChatService
from src.storage.relational.memory_repo import MemoryRepository
from src.storage.relational.relationship_memory_repo import RelationshipMemoryRepository
from src.storage.relational.retrieval_event_repo import RetrievalEventRepository
from src.storage.relational.session_archive_repo import SessionArchiveRepository


def test_runtime_chat_does_not_mutate_memory_access_count() -> None:
    service = ChatService()
    service.repo.add(MemoryRecord("m1", "u1", "preference", "我喜欢徒步"))
    service.handle_chat(ChatRequest(user_id="u1", session_id="s1", message="我喜欢什么？"))

    memories = service.repo.list_by_user("u1")
    assert memories[0].access_count == 0


def test_runtime_writes_separate_retrieval_event_without_mutating_memory(tmp_path) -> None:
    event_path = tmp_path / "memory_access_events.jsonl"
    repo = MemoryRepository()
    repo.add(MemoryRecord("m1", "u1", "preference", "用户喜欢徒步和咖啡"))
    service = ChatService(
        repo=repo,
        retrieval_event_repo=RetrievalEventRepository(event_path),
        relationship_memory_repo=RelationshipMemoryRepository(tmp_path / "relationship_memories.jsonl"),
        session_archive_repo=SessionArchiveRepository(tmp_path / "session_archives"),
    )

    response = service.handle_chat(
        ChatRequest(user_id="u1", session_id="s1", message="我喜欢什么活动")
    )

    assert repo.list_by_user("u1")[0].access_count == 0
    assert response.retrieval_trace is not None
    assert response.retrieval_trace.query_id
    event = json.loads(event_path.read_text(encoding="utf-8").strip())
    assert event["query_id"] == response.retrieval_trace.query_id
    assert event["selected_memory_ids"] == ["m1"]
    assert "message" not in event


def test_chat_service_warms_retrieval_index_for_existing_users(tmp_path) -> None:
    repo = MemoryRepository()
    repo.add(MemoryRecord("m1", "u1", "preference", "用户喜欢徒步"))

    service = ChatService(
        repo=repo,
        relationship_memory_repo=RelationshipMemoryRepository(tmp_path / "relationship_memories.jsonl"),
        session_archive_repo=SessionArchiveRepository(tmp_path / "session_archives"),
    )

    assert "u1" in service.retrieval_pipeline.retriever._cache
