from __future__ import annotations

import json
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from src.services.review.archive_review_models import ArchiveReviewCase
from src.storage.atomic import atomic_write_text
from src.storage.relational.archive_review_case_repo import ArchiveReviewCaseRepository


class ArchiveReviewTransactionManager:
    """Owns snapshots, rollback, and interrupted-apply recovery."""

    def __init__(
        self,
        ordinary_memory_repo,
        relationship_memory_repo,
        relationship_state_repo,
        dynamic_persona_repo,
        registry_path: Path,
        backup_root: Path,
        invalidate_user: Callable[[str], None],
    ) -> None:
        self.ordinary_memory_repo = ordinary_memory_repo
        self.relationship_memory_repo = relationship_memory_repo
        self.relationship_state_repo = relationship_state_repo
        self.dynamic_persona_repo = dynamic_persona_repo
        self.registry_path = registry_path
        self.backup_root = backup_root
        self.invalidate_user = invalidate_user

    def create_backup(self, case: ArchiveReviewCase) -> None:
        destination = self.backup_dir(case)
        manifest_path = destination / "manifest.json"
        if destination.exists():
            shutil.rmtree(destination)
        destination.mkdir(parents=True, exist_ok=True)
        files: dict[str, dict[str, bool]] = {}
        for key, path in self.paths(case).items():
            existed = path.exists()
            files[key] = {"existed": existed}
            if existed:
                shutil.copy2(path, destination / f"{key}.snapshot")
        atomic_write_text(
            manifest_path,
            json.dumps({"files": files}, ensure_ascii=False, indent=2),
        )

    def rollback(self, case: ArchiveReviewCase) -> str | None:
        try:
            destination = self.backup_dir(case)
            manifest = json.loads((destination / "manifest.json").read_text(encoding="utf-8"))
            files = manifest.get("files", {})
            if not isinstance(files, dict):
                raise ValueError("事务快照清单损坏")
            for key, path in self.paths(case).items():
                metadata = files.get(key)
                if not isinstance(metadata, dict):
                    raise ValueError(f"事务快照缺少文件项：{key}")
                if metadata.get("existed"):
                    snapshot = destination / f"{key}.snapshot"
                    atomic_write_text(path, snapshot.read_text(encoding="utf-8"))
                else:
                    path.unlink(missing_ok=True)
            self.ordinary_memory_repo.reload()
            self.relationship_memory_repo.reload()
            self.dynamic_persona_repo.reload()
            self.invalidate_user(case.user_id)
            return None
        except Exception as exc:
            return str(exc)

    def recover_interrupted_apply(
        self,
        case: ArchiveReviewCase,
        case_repo: ArchiveReviewCaseRepository,
    ) -> None:
        rollback_error = self.rollback(case)
        self.reset_action_results(case)
        case.status = "analyzed" if rollback_error is None else "failed"
        case.error = (
            "检测到上次应用被中断，已自动恢复应用前状态"
            if rollback_error is None
            else f"检测到上次应用被中断，但自动恢复失败：{rollback_error}"
        )
        case.updated_at = datetime.now(timezone.utc).isoformat()
        case_repo.save(case)
        if rollback_error is not None:
            raise RuntimeError(case.error)

    @staticmethod
    def reset_action_results(case: ArchiveReviewCase) -> None:
        for action in case.actions:
            action.applied = False
            action.result = None

    def backup_dir(self, case: ArchiveReviewCase) -> Path:
        return (
            self.backup_root
            / _safe_name(case.user_id)
            / _safe_name(case.session_id)
            / "transaction"
        )

    def paths(self, case: ArchiveReviewCase) -> dict[str, Path]:
        safe_user = _safe_name(case.user_id)
        return {
            "ordinary_memories": Path(self.ordinary_memory_repo.path),
            "relationship_memories": Path(self.relationship_memory_repo.path),
            "dynamic_persona": Path(self.dynamic_persona_repo.path),
            "relationship_state": self.relationship_state_repo.root_dir / f"{safe_user}.json",
            "relationship_events": (
                self.relationship_state_repo.root_dir / f"{safe_user}.events.jsonl"
            ),
            "dialogue_registry": self.registry_path,
        }


def _safe_name(value: str) -> str:
    safe = re.sub(r"[^A-Za-z0-9_.-]", "_", value)
    return safe or "unknown"
