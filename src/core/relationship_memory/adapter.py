from src.core.affinity.models import RelationshipState
from src.core.memory.models import MemoryRecord
from src.core.relationship_memory.models import RelationshipMemoryKind, RelationshipMemoryRecord


class RelationshipMemoryAdapter:
    def from_memory_record(
        self,
        memory: MemoryRecord,
        relationship_state: RelationshipState,
    ) -> RelationshipMemoryRecord:
        kind = _relationship_kind(memory)
        emotion_before, emotion_after = _emotion_arc(memory)
        return RelationshipMemoryRecord(
            memory_id=memory.memory_id,
            user_id=memory.user_id,
            kind=kind,
            content=memory.content,
            importance_base=memory.importance,
            emotion_before=emotion_before,
            emotion_after=emotion_after,
            emotion_intensity=_emotion_intensity(memory),
            mention_count=memory.access_count,
            relationship_stage=_relationship_stage(memory, relationship_state),
            trust=relationship_state.trust,
            stability=relationship_state.stability,
            chain_ids=_chain_ids(memory),
            tags=list(memory.tags),
            source=memory.source,
            session_id=memory.session_id,
            score=memory.score,
            created_at=memory.created_at,
            updated_at=memory.updated_at,
            last_accessed_at=memory.last_accessed_at,
            status=memory.status,
            confidence=memory.confidence,
            expires_at=memory.expires_at,
            supersedes=memory.supersedes,
        )


def _relationship_kind(memory: MemoryRecord) -> RelationshipMemoryKind:
    tags = set(memory.tags)
    for kind in ("shared_experience", "reflection", "milestone", "boundary"):
        if kind in tags:
            return kind  # type: ignore[return-value]
    return memory.kind


def _relationship_stage(memory: MemoryRecord, relationship_state: RelationshipState) -> str:
    for tag in memory.tags:
        if tag.startswith("relationship_stage:"):
            return tag.split(":", 1)[1] or relationship_state.stage
    return relationship_state.stage


def _chain_ids(memory: MemoryRecord) -> list[str]:
    chain_ids = []
    for tag in memory.tags:
        if tag.startswith("relationship_chain:"):
            chain_id = tag.split(":", 1)[1]
            if chain_id:
                chain_ids.append(chain_id)
    return chain_ids


def _emotion_arc(memory: MemoryRecord) -> tuple[str | None, str | None]:
    before = None
    after = None
    for tag in memory.tags:
        if tag.startswith("emotion_before:"):
            before = tag.split(":", 1)[1] or None
        if tag.startswith("emotion_after:"):
            after = tag.split(":", 1)[1] or None
    if memory.emotion and before is None:
        before = memory.emotion
    return before, after


def _emotion_intensity(memory: MemoryRecord) -> float:
    for tag in memory.tags:
        if tag.startswith("emotion_intensity:"):
            try:
                return max(0.0, min(1.0, float(tag.split(":", 1)[1])))
            except ValueError:
                return 0.5
    return 0.65 if memory.kind == "emotion" or memory.emotion else 0.2
