from __future__ import annotations

import json
from pathlib import Path

from src.services.review.dialogue_iteration_registry import (
    DialogueIterationRecord,
    append_dialogue_iteration_record,
    build_review_loop_status,
)
from src.storage.relational.archive_review_case_repo import ArchiveReviewCaseRepository
from src.storage.relational.dynamic_persona_repo import DynamicPersonaRepository

PROJECT_ROOT = Path(__file__).resolve().parents[3]

PERSONA_DOCS = {
    "runtime_persona": {
        "title": "运行时人格",
        "path": Path("src/prompts/xiaojing_persona.md"),
    },
    "persona_observation": {
        "title": "人格观察",
        "path": Path("docs/小景同学人格观察.md"),
    },
    "special_memories": {
        "title": "特别经历记忆",
        "path": Path("docs/小景特别经历记忆.md"),
    },
}


class AdminDashboardService:
    def __init__(
        self,
        dynamic_persona_repo: DynamicPersonaRepository | None = None,
        review_case_repo: ArchiveReviewCaseRepository | None = None,
    ) -> None:
        self.dynamic_persona_repo = dynamic_persona_repo
        self.review_case_repo = review_case_repo

    def dialogue_iteration_status(self, user_id: str = "live2d_user") -> dict[str, object]:
        status = build_review_loop_status(user_id=user_id)
        if self.review_case_repo is not None:
            for item in status["all"]:
                case = self.review_case_repo.get(str(item["user_id"]), str(item["session_id"]))
                item["review_case_status"] = case.status if case else None
        return status

    def session_archive(self, user_id: str, session_id: str) -> dict[str, object] | None:
        status = self.dialogue_iteration_status(user_id=user_id)
        all_archives = status["all"]
        archive = next(
            (
                item
                for item in all_archives
                if item.get("user_id") == user_id and item.get("session_id") == session_id
            ),
            None,
        )
        if archive is None:
            return None

        archive_path = Path(str(archive["archive_path"]))
        try:
            archive_data = json.loads(archive_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None

        return {
            "user_id": user_id,
            "session_id": session_id,
            "archive_name": str(archive.get("archive_name") or archive_path.stem),
            "archive_path": str(archive_path),
            "ended_at": archive.get("ended_at"),
            "ended_at_display": archive.get("ended_at_display"),
            "message_count": int(archive.get("message_count") or 0),
            "dialogue_iteration": str(archive.get("dialogue_iteration") or "unregistered"),
            "affinity_events": int(archive.get("affinity_events") or 0),
            "review_case_status": archive.get("review_case_status"),
            "turns": _visible_turns(archive_data.get("turns", [])),
        }

    def record_dialogue_iteration(
        self,
        user_id: str,
        session_id: str,
        status: str,
        archive_path: str | None,
        notes: str | None,
    ) -> dict[str, object]:
        append_dialogue_iteration_record(
            DialogueIterationRecord(
                user_id=user_id,
                session_id=session_id,
                status=status,  # type: ignore[arg-type]
                archive_path=archive_path,
                notes=notes,
            )
        )
        return {
            "recorded": True,
            "user_id": user_id,
            "session_id": session_id,
            "status": status,
        }

    def persona_docs(self) -> list[dict[str, object]]:
        docs = []
        for doc_id, meta in PERSONA_DOCS.items():
            relative_path = Path(meta["path"])
            path = PROJECT_ROOT / relative_path
            docs.append(
                {
                    "id": doc_id,
                    "title": meta["title"],
                    "path": str(relative_path),
                    "exists": path.exists(),
                    "content": path.read_text(encoding="utf-8") if path.exists() else "",
                }
            )
        if self.dynamic_persona_repo is not None:
            rules = self.dynamic_persona_repo.list_active("live2d_user")
            docs.append(
                {
                    "id": "runtime_persona_rules",
                    "title": "已批准的动态人格规则",
                    "path": str(self.dynamic_persona_repo.path),
                    "exists": bool(rules),
                    "content": "\n".join(f"- {rule.content}" for rule in rules),
                }
            )
        return docs


def _visible_turns(value: object) -> list[dict[str, object]]:
    if not isinstance(value, list):
        return []
    turns: list[dict[str, object]] = []
    for item in value:
        if not isinstance(item, dict):
            continue
        role = str(item.get("role", "")).strip() or "system"
        content = str(item.get("content", "")).strip()
        if not content:
            continue
        turns.append(
            {
                "role": role,
                "content": content,
                "created_at": item.get("created_at"),
                "source": item.get("source"),
            }
        )
    return turns
