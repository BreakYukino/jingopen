from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

ALLOWED_REVIEW_ACTIONS = {
    "ordinary_memory_create",
    "ordinary_memory_supersede",
    "relationship_memory_create",
    "relationship_memory_supersede",
    "relationship_state_update",
    "persona_rule_create",
    "persona_rule_deactivate",
}


@dataclass
class ArchiveReviewAction:
    action_id: str
    action_type: str
    title: str
    reason: str
    evidence: list[str]
    payload: dict[str, Any]
    approved: bool = False
    applied: bool = False
    result: dict[str, Any] | None = None


@dataclass
class ArchiveReviewCase:
    case_id: str
    user_id: str
    session_id: str
    archive_path: str
    archive_hash: str
    status: str
    summary: str
    model: str
    actions: list[ArchiveReviewAction] = field(default_factory=list)
    created_at: str = ""
    updated_at: str = ""
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ArchiveReviewCase":
        return cls(
            case_id=str(data["case_id"]),
            user_id=str(data["user_id"]),
            session_id=str(data["session_id"]),
            archive_path=str(data["archive_path"]),
            archive_hash=str(data["archive_hash"]),
            status=str(data["status"]),
            summary=str(data.get("summary", "")),
            model=str(data.get("model", "")),
            actions=[ArchiveReviewAction(**item) for item in data.get("actions", [])],
            created_at=str(data.get("created_at", "")),
            updated_at=str(data.get("updated_at", "")),
            error=data.get("error"),
        )
