from __future__ import annotations

import json
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock
from uuid import uuid4

from src.core.retrieval.pipeline import RetrievalTrace


class RetrievalEventRepository:
    """Append-only operational audit log, separate from reviewed memories."""

    def __init__(self, path: Path | str = "data/processed/memory_access_events.jsonl") -> None:
        self.path = Path(path)
        self._lock = Lock()

    def record(
        self,
        user_id: str,
        session_id: str,
        trace: RetrievalTrace,
    ) -> str:
        query_id = f"retrieval_{uuid4().hex}"
        event = {
            "query_id": query_id,
            "user_id": user_id,
            "session_id": session_id,
            "intent": trace.intent,
            "gate_reason": trace.gate_reason,
            "candidates": [asdict(candidate) for candidate in trace.candidates],
            "filtered": [asdict(item) for item in trace.filtered],
            "selected_memory_ids": trace.selected_memory_ids,
            "archive_session_ids": trace.archive_session_ids,
            "latency_ms": trace.latency_ms,
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(event, ensure_ascii=False) + "\n")
        return query_id
