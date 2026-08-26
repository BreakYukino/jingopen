import json
import os
from datetime import datetime, timezone
from pathlib import Path
from threading import RLock

from src.core.affinity.models import (
    RelationshipEvent,
    RelationshipState,
    relationship_event_from_dict,
    relationship_event_to_dict,
    relationship_state_from_dict,
    relationship_state_to_dict,
)
from src.storage.atomic import atomic_write_text


class RelationshipStateRepository:
    def __init__(self, root_dir: Path | str = "data/processed/affinity") -> None:
        self.root_dir = Path(root_dir)
        self._lock = RLock()

    def get_state(self, user_id: str) -> RelationshipState:
        with self._lock:
            path = self._state_path(user_id)
            if not path.exists():
                return RelationshipState(user_id=user_id, affinity=20, trust=20, stability=20)
            return relationship_state_from_dict(json.loads(path.read_text(encoding="utf-8")))

    def apply_delta(
        self,
        user_id: str,
        session_id: str,
        delta: int,
        reason: str,
        matched_rules: list[str],
        source: str = "manual_dialogue_iteration",
        message: str | None = None,
        reply: str | None = None,
    ) -> RelationshipEvent:
        with self._lock:
            state = self.get_state(user_id)
            if state.last_session_id != session_id:
                state.session_net_delta = 0

            limited_delta = _limit_delta(delta, state.session_net_delta)
            affinity_before = state.affinity
            affinity_after = max(0, min(100, affinity_before + limited_delta))
            actual_delta = affinity_after - affinity_before

            state.affinity = affinity_after
            state.trust = max(0, min(100, state.trust + actual_delta))
            state.stability = max(0, min(100, state.stability + actual_delta))
            state.updated_at = datetime.now(timezone.utc)
            state.last_session_id = session_id
            state.session_net_delta = state.session_net_delta + actual_delta

            event = RelationshipEvent(
                user_id=user_id,
                session_id=session_id,
                delta=actual_delta,
                affinity_before=affinity_before,
                affinity_after=affinity_after,
                reason=reason,
                matched_rules=matched_rules,
                source=source,
                message=message,
                reply=reply,
            )
            self._write_state(state)
            self._append_event(event)
            return event

    def apply_ai_update(
        self,
        user_id: str,
        session_id: str,
        affinity: int,
        trust: int,
        stability: int,
        stage: str | None,
        reason: str,
        evidence: list[str],
        review_action_id: str,
    ) -> RelationshipEvent:
        with self._lock:
            existing = self.event_by_review_action(review_action_id)
            if existing is not None:
                return existing

            state = self.get_state(user_id)
            affinity_before = state.affinity
            trust_before = state.trust
            stability_before = state.stability
            stage_before = state.stage
            state.affinity = _clamp_percent(affinity)
            state.trust = _clamp_percent(trust)
            state.stability = _clamp_percent(stability)
            state.stage_override = stage if stage in {"new", "familiar", "close", "intimate"} else None
            state.updated_at = datetime.now(timezone.utc)
            state.last_session_id = session_id
            state.session_net_delta = state.affinity - affinity_before

            event = RelationshipEvent(
                user_id=user_id,
                session_id=session_id,
                delta=state.affinity - affinity_before,
                affinity_before=affinity_before,
                affinity_after=state.affinity,
                trust_before=trust_before,
                trust_after=state.trust,
                stability_before=stability_before,
                stability_after=state.stability,
                stage_before=stage_before,
                stage_after=state.stage,
                reason=reason,
                matched_rules=[],
                source="ai_archive_review",
                review_action_id=review_action_id,
                evidence=evidence,
            )
            self._write_state(state)
            self._append_event(event)
            return event

    def event_by_review_action(self, review_action_id: str) -> RelationshipEvent | None:
        with self._lock:
            if not review_action_id:
                return None
            for event in self._load_events():
                if event.review_action_id == review_action_id:
                    return event
            return None

    def list_events(self, user_id: str) -> list[RelationshipEvent]:
        with self._lock:
            path = self._events_path(user_id)
            if not path.exists():
                return []
            return [
                relationship_event_from_dict(json.loads(line))
                for line in path.read_text(encoding="utf-8-sig").splitlines()
                if line.strip()
            ]

    def _write_state(self, state: RelationshipState) -> None:
        path = self._state_path(state.user_id)
        atomic_write_text(
            path,
            json.dumps(relationship_state_to_dict(state), ensure_ascii=False, indent=2),
        )

    def _append_event(self, event: RelationshipEvent) -> None:
        path = self._events_path(event.user_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(relationship_event_to_dict(event), ensure_ascii=False) + "\n")
            f.flush()
            os.fsync(f.fileno())

    def _load_events(self) -> list[RelationshipEvent]:
        events: list[RelationshipEvent] = []
        if not self.root_dir.exists():
            return events
        for path in self.root_dir.glob("*.events.jsonl"):
            for line in path.read_text(encoding="utf-8-sig").splitlines():
                if line.strip():
                    events.append(relationship_event_from_dict(json.loads(line)))
        return events

    def _state_path(self, user_id: str) -> Path:
        return self.root_dir / f"{_safe_name(user_id)}.json"

    def _events_path(self, user_id: str) -> Path:
        return self.root_dir / f"{_safe_name(user_id)}.events.jsonl"


def _limit_delta(delta: int, session_net_delta: int) -> int:
    delta = max(-2, min(2, delta))
    if delta > 0:
        return min(delta, max(0, 5 - session_net_delta))
    if delta < 0:
        return max(delta, min(0, -5 - session_net_delta))
    return 0


def _clamp_percent(value: int) -> int:
    return max(0, min(100, int(value)))


def _safe_name(value: str) -> str:
    safe = "".join(ch if ch.isalnum() or ch in "._-" else "_" for ch in value)
    return safe.strip("._") or "unknown"


# Backward-compatible repository name. The stored state now represents relationship state.
AffinityRepository = RelationshipStateRepository
