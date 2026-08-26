from __future__ import annotations

import json
from pathlib import Path
from threading import RLock

from src.services.review.archive_review_models import ArchiveReviewCase
from src.storage.atomic import atomic_write_text


class ArchiveReviewCaseRepository:
    def __init__(self, root_dir: Path | str = "data/processed/review_cases") -> None:
        self.root_dir = Path(root_dir)
        self._lock = RLock()

    def get(self, user_id: str, session_id: str) -> ArchiveReviewCase | None:
        with self._lock:
            path = self._path(user_id, session_id)
            if not path.exists():
                return None
            return ArchiveReviewCase.from_dict(json.loads(path.read_text(encoding="utf-8")))

    def save(self, case: ArchiveReviewCase) -> None:
        with self._lock:
            path = self._path(case.user_id, case.session_id)
            atomic_write_text(
                path,
                json.dumps(case.to_dict(), ensure_ascii=False, indent=2),
            )

    def _path(self, user_id: str, session_id: str) -> Path:
        return self.root_dir / _safe_name(user_id) / f"{_safe_name(session_id)}.json"


def _safe_name(value: str) -> str:
    safe = "".join(ch if ch.isalnum() or ch in "._-" else "_" for ch in value)
    return safe.strip("._") or "unknown"
