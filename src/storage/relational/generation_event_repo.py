from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock
from uuid import uuid4


class GenerationEventRepository:
    """Content-free operational metrics for model generation calls."""

    def __init__(self, path: Path | str = "data/processed/generation_events.jsonl") -> None:
        self.path = Path(path)
        self._lock = Lock()

    def record(self, event: dict[str, object]) -> str:
        generation_id = f"generation_{uuid4().hex}"
        payload = {
            "generation_id": generation_id,
            "created_at": datetime.now(timezone.utc).isoformat(),
            **event,
        }
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(payload, ensure_ascii=False) + "\n")
        return generation_id

    def recent(self, limit: int = 50) -> list[dict[str, object]]:
        if not self.path.exists():
            return []
        events: list[dict[str, object]] = []
        try:
            lines = self.path.read_text(encoding="utf-8").splitlines()
        except OSError:
            return []
        for line in lines[-max(1, min(limit, 500)) :]:
            try:
                item = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(item, dict):
                events.append(item)
        return events

    def summary(self, limit: int = 100) -> dict[str, object]:
        events = self.recent(limit)
        outcome_counts: dict[str, int] = {}
        route_counts: dict[str, int] = {}
        for event in events:
            outcome = str(event.get("outcome") or "unknown")
            route = str(event.get("route") or "unknown")
            outcome_counts[outcome] = outcome_counts.get(outcome, 0) + 1
            route_counts[route] = route_counts.get(route, 0) + 1
        return {
            "sample_size": len(events),
            "outcomes": outcome_counts,
            "routes": route_counts,
            "average_first_token_ms": _average(events, "first_token_ms"),
            "average_duration_ms": _average(events, "duration_ms"),
            "latest": list(reversed(events[-10:])),
        }


def _average(events: list[dict[str, object]], field: str) -> float | None:
    values = [float(event[field]) for event in events if isinstance(event.get(field), (int, float))]
    if not values:
        return None
    return round(sum(values) / len(values), 3)
