from src.core.affinity.models import RelationshipState
from src.services.ingestion.service import ChatService
from src.storage.relational.affinity_repo import RelationshipStateRepository
from src.storage.relational.dynamic_persona_repo import (
    DynamicPersonaRepository,
    DynamicPersonaRule,
)
from src.storage.relational.jsonl_memory_repo import JsonlMemoryRepository
from src.storage.relational.relationship_memory_repo import RelationshipMemoryRepository
from src.storage.relational.session_archive_repo import SessionArchiveRepository


def test_approved_dynamic_persona_is_injected_into_chat_context(tmp_path) -> None:
    repo = DynamicPersonaRepository(tmp_path / "persona.jsonl")
    repo.add(
        DynamicPersonaRule(
            rule_id="p1",
            user_id="u1",
            content="示例用户想安静待着时，少追问。",
            reason="归档审核",
            source_session_id="s1",
            review_action_id="a1",
        )
    )
    service = ChatService(
        repo=JsonlMemoryRepository(tmp_path / "memories.jsonl"),
        relationship_memory_repo=RelationshipMemoryRepository(tmp_path / "rme.jsonl"),
        affinity_repo=RelationshipStateRepository(tmp_path / "affinity"),
        session_archive_repo=SessionArchiveRepository(tmp_path / "archives"),
        dynamic_persona_repo=repo,
    )

    context = service._relationship_context("u1", RelationshipState(user_id="u1"))

    assert "归档复盘后由用户批准" in context.guidance
    assert "示例用户想安静待着时，少追问" in context.guidance
