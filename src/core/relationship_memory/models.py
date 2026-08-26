from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Literal

from src.core.memory.models import MemoryStatus

RelationshipMemoryKind = Literal[
    "fact",
    "preference",
    "emotion",
    "event",
    "shared_experience",
    "reflection",
    "milestone",
    "boundary",
]


@dataclass
class RelationshipMemoryRecord:
    memory_id: str
    user_id: str
    kind: RelationshipMemoryKind
    content: str
    importance_base: float = 0.5
    emotion_before: str | None = None
    emotion_after: str | None = None
    emotion_intensity: float = 0.0
    mention_count: int = 0
    relationship_stage: str = "familiar"
    trust: int = 20
    stability: int = 20
    chain_ids: list[str] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)
    source: str = "dialogue"
    session_id: str | None = None
    score: float = 0.0
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    last_accessed_at: datetime | None = None
    status: MemoryStatus = "active"
    confidence: float = 0.5
    expires_at: datetime | None = None
    supersedes: str | None = None


def relationship_memory_to_dict(memory: RelationshipMemoryRecord) -> dict:
    return {
        "memory_id": memory.memory_id,
        "user_id": memory.user_id,
        "kind": memory.kind,
        "content": memory.content,
        "importance_base": memory.importance_base,
        "emotion_before": memory.emotion_before,
        "emotion_after": memory.emotion_after,
        "emotion_intensity": memory.emotion_intensity,
        "mention_count": memory.mention_count,
        "relationship_stage": memory.relationship_stage,
        "trust": memory.trust,
        "stability": memory.stability,
        "chain_ids": memory.chain_ids,
        "tags": memory.tags,
        "source": memory.source,
        "session_id": memory.session_id,
        "score": memory.score,
        "created_at": memory.created_at.isoformat(),
        "updated_at": memory.updated_at.isoformat(),
        "last_accessed_at": memory.last_accessed_at.isoformat() if memory.last_accessed_at else None,
        "status": memory.status,
        "confidence": memory.confidence,
        "expires_at": memory.expires_at.isoformat() if memory.expires_at else None,
        "supersedes": memory.supersedes,
    }


def relationship_memory_from_dict(data: dict) -> RelationshipMemoryRecord:
    return RelationshipMemoryRecord(
        memory_id=str(data["memory_id"]),
        user_id=str(data["user_id"]),
        kind=data["kind"],
        content=str(data["content"]),
        importance_base=float(data.get("importance_base", 0.5)),
        emotion_before=data.get("emotion_before"),
        emotion_after=data.get("emotion_after"),
        emotion_intensity=float(data.get("emotion_intensity", 0.0)),
        mention_count=int(data.get("mention_count", data.get("access_count", 0))),
        relationship_stage=str(data.get("relationship_stage", "familiar")),
        trust=int(data.get("trust", 20)),
        stability=int(data.get("stability", 20)),
        chain_ids=list(data.get("chain_ids", [])),
        tags=list(data.get("tags", [])),
        source=str(data.get("source", "dialogue")),
        session_id=data.get("session_id"),
        score=float(data.get("score", 0.0)),
        created_at=_parse_datetime(data.get("created_at")),
        updated_at=_parse_datetime(data.get("updated_at")),
        last_accessed_at=_parse_datetime(data.get("last_accessed_at")),
        status=data.get("status", "active"),
        confidence=float(data.get("confidence", 0.5)),
        expires_at=_parse_optional_datetime(data.get("expires_at")),
        supersedes=data.get("supersedes"),
    )


def _parse_datetime(value: str | None) -> datetime:
    if not value:
        return datetime.now(timezone.utc)
    return datetime.fromisoformat(value)


def _parse_optional_datetime(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None
