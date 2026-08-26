from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock
from uuid import uuid4


class SpeechEventRepository:
    """Content-free operational metrics for local speech synthesis."""

    def __init__(self, path: Path | str = "data/processed/speech_events.jsonl") -> None:
        self.path = Path(path)
        self._lock = Lock()

    def record(self, event: dict[str, object]) -> str:
        event_id = f"speech_{uuid4().hex}"
        payload = {
            "speech_event_id": event_id,
            "created_at": datetime.now(timezone.utc).isoformat(),
            **event,
        }
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(payload, ensure_ascii=False) + "\n")
        return event_id

    def recent(self, limit: int = 100) -> list[dict[str, object]]:
        if not self.path.exists():
            return []
        try:
            lines = self.path.read_text(encoding="utf-8").splitlines()
        except OSError:
            return []
        events: list[dict[str, object]] = []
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
        outcomes: dict[str, int] = {}
        for event in events:
            outcome = str(event.get("outcome") or "unknown")
            outcomes[outcome] = outcomes.get(outcome, 0) + 1
        first_audio_values = _numeric_values(events, "first_audio_ms")
        return {
            "sample_size": len(events),
            "outcomes": outcomes,
            "average_first_audio_ms": _average(first_audio_values),
            "p50_first_audio_ms": _percentile(first_audio_values, 0.50),
            "p95_first_audio_ms": _percentile(first_audio_values, 0.95),
            "average_duration_ms": _average(_numeric_values(events, "duration_ms")),
            "latest": list(reversed(events[-10:])),
        }


def _numeric_values(events: list[dict[str, object]], field: str) -> list[float]:
    return [float(event[field]) for event in events if isinstance(event.get(field), (int, float))]


def _average(values: list[float]) -> float | None:
    if not values:
        return None
    return round(sum(values) / len(values), 3)


def _percentile(values: list[float], quantile: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = round((len(ordered) - 1) * quantile)
    return round(ordered[index], 3)
