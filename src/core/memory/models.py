from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Literal

MemoryKind = Literal["fact", "preference", "emotion", "event"]
MemoryAction = Literal["add", "update", "delete", "none"]
MemoryStatus = Literal["active", "superseded", "deleted"]
MemorySource = Literal["dialogue", "profile", "system", "external"]


@dataclass
class MemoryRecord:
    memory_id: str
    user_id: str
    kind: MemoryKind
    content: str
    score: float = 0.0
    status: MemoryStatus = "active"
    source: MemorySource = "dialogue"
    session_id: str | None = None
    importance: float = 0.5
    confidence: float = 0.5
    emotion: str | None = None
    entities: list[str] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)
    evidence: str | None = None
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    last_accessed_at: datetime | None = None
    access_count: int = 0
    expires_at: datetime | None = None
    supersedes: str | None = None


@dataclass
class Decision:
    action: MemoryAction
    reason: str
    memory: MemoryRecord | None = None


def memory_to_dict(memory: MemoryRecord) -> dict:
    data = {
        "memory_id": memory.memory_id,
        "user_id": memory.user_id,
        "kind": memory.kind,
        "content": memory.content,
        "score": memory.score,
        "status": memory.status,
        "source": memory.source,
        "session_id": memory.session_id,
        "importance": memory.importance,
        "confidence": memory.confidence,
        "emotion": memory.emotion,
        "entities": memory.entities,
        "tags": memory.tags,
        "evidence": memory.evidence,
        "created_at": memory.created_at.isoformat(),
        "updated_at": memory.updated_at.isoformat(),
        "last_accessed_at": memory.last_accessed_at.isoformat() if memory.last_accessed_at else None,
        "access_count": memory.access_count,
        "expires_at": memory.expires_at.isoformat() if memory.expires_at else None,
        "supersedes": memory.supersedes,
    }
    return data


def memory_from_dict(data: dict) -> MemoryRecord:
    return MemoryRecord(
        memory_id=data["memory_id"],
        user_id=data["user_id"],
        kind=data["kind"],
        content=data["content"],
        score=data.get("score", 0.0),
        status=data.get("status", "active"),
        source=data.get("source", "dialogue"),
        session_id=data.get("session_id"),
        importance=data.get("importance", 0.5),
        confidence=data.get("confidence", 0.5),
        emotion=data.get("emotion"),
        entities=list(data.get("entities", [])),
        tags=list(data.get("tags", [])),
        evidence=data.get("evidence"),
        created_at=_parse_datetime(data.get("created_at")),
        updated_at=_parse_datetime(data.get("updated_at")),
        last_accessed_at=_parse_optional_datetime(data.get("last_accessed_at")),
        access_count=data.get("access_count", 0),
        expires_at=_parse_optional_datetime(data.get("expires_at")),
        supersedes=data.get("supersedes"),
    )


def _parse_datetime(value: str | None) -> datetime:
    if not value:
        return datetime.now(timezone.utc)
    return datetime.fromisoformat(value)


def _parse_optional_datetime(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None
