from __future__ import annotations

import json
from copy import deepcopy
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from threading import RLock

from src.storage.atomic import atomic_write_text


@dataclass
class DynamicPersonaRule:
    rule_id: str
    user_id: str
    content: str
    reason: str
    source_session_id: str
    review_action_id: str
    status: str = "active"
    created_at: str = ""
    updated_at: str = ""


class DynamicPersonaRepository:
    def __init__(self, path: Path | str = "data/processed/runtime_persona_rules.jsonl") -> None:
        self.path = Path(path)
        self._rules: list[DynamicPersonaRule] = []
        self._lock = RLock()
        self._load()

    def list_by_user(self, user_id: str) -> list[DynamicPersonaRule]:
        with self._lock:
            return deepcopy([rule for rule in self._rules if rule.user_id == user_id])

    def list_active(self, user_id: str) -> list[DynamicPersonaRule]:
        return [rule for rule in self.list_by_user(user_id) if rule.status == "active"]

    def reload(self) -> None:
        with self._lock:
            self._rules = []
            self._load()

    def get(self, user_id: str, rule_id: str) -> DynamicPersonaRule | None:
        with self._lock:
            rule = next(
                (rule for rule in self._rules if rule.user_id == user_id and rule.rule_id == rule_id),
                None,
            )
            return deepcopy(rule)

    def get_by_action(self, review_action_id: str) -> DynamicPersonaRule | None:
        with self._lock:
            rule = next(
                (rule for rule in self._rules if rule.review_action_id == review_action_id),
                None,
            )
            return deepcopy(rule)

    def add(self, rule: DynamicPersonaRule) -> None:
        with self._lock:
            existing = self.get_by_action(rule.review_action_id)
            if existing is not None:
                return
            now = datetime.now(timezone.utc).isoformat()
            rule.created_at = rule.created_at or now
            rule.updated_at = rule.updated_at or now
            self._rules.append(rule)
            try:
                self._flush()
            except BaseException:
                self._rules.pop()
                raise

    def deactivate(self, user_id: str, rule_id: str, review_action_id: str) -> bool:
        with self._lock:
            existing_action = self.get_by_action(review_action_id)
            if existing_action is not None:
                return True
            rule = next(
                (
                    item
                    for item in self._rules
                    if item.user_id == user_id and item.rule_id == rule_id
                ),
                None,
            )
            if rule is None:
                return False
            previous_status = rule.status
            previous_updated_at = rule.updated_at
            rule.status = "inactive"
            rule.updated_at = datetime.now(timezone.utc).isoformat()
            self._rules.append(
                DynamicPersonaRule(
                    rule_id=f"deactivation:{review_action_id}",
                    user_id=user_id,
                    content="",
                    reason=f"Deactivate {rule_id}",
                    source_session_id=rule.source_session_id,
                    review_action_id=review_action_id,
                    status="audit",
                    created_at=rule.updated_at,
                    updated_at=rule.updated_at,
                )
            )
            try:
                self._flush()
            except BaseException:
                self._rules.pop()
                rule.status = previous_status
                rule.updated_at = previous_updated_at
                raise
            return True

    def _load(self) -> None:
        if not self.path.exists():
            return
        for line in self.path.read_text(encoding="utf-8-sig").splitlines():
            if line.strip():
                self._rules.append(DynamicPersonaRule(**json.loads(line)))

    def _flush(self) -> None:
        rows = [json.dumps(asdict(rule), ensure_ascii=False) for rule in self._rules]
        atomic_write_text(self.path, "\n".join(rows) + ("\n" if rows else ""))
