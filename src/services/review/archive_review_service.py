from __future__ import annotations

import json
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
from threading import Lock
from typing import Callable

from src.core.affinity.models import relationship_event_to_dict, relationship_state_to_dict
from src.core.memory.models import MemoryRecord, memory_to_dict
from src.core.relationship_memory.models import (
    RelationshipMemoryRecord,
    relationship_memory_to_dict,
)
from src.services.review.archive_review_analyzer import ArchiveReviewAnalyzer
from src.services.review.archive_review_models import ArchiveReviewAction, ArchiveReviewCase
from src.services.review.archive_review_transaction import ArchiveReviewTransactionManager
from src.services.review.dialogue_iteration_registry import (
    DialogueIterationRecord,
    append_dialogue_iteration_record,
)
from src.storage.relational.affinity_repo import RelationshipStateRepository
from src.storage.relational.archive_review_case_repo import ArchiveReviewCaseRepository
from src.storage.relational.dynamic_persona_repo import (
    DynamicPersonaRepository,
    DynamicPersonaRule,
)
from src.storage.relational.relationship_memory_repo import RelationshipMemoryRepository


class ArchiveReviewService:
    def __init__(
        self,
        ordinary_memory_repo,
        relationship_memory_repo: RelationshipMemoryRepository,
        relationship_state_repo: RelationshipStateRepository,
        dynamic_persona_repo: DynamicPersonaRepository,
        analyzer: ArchiveReviewAnalyzer,
        case_repo: ArchiveReviewCaseRepository | None = None,
        archive_root: Path | str = "data/processed/session_archives",
        registry_path: Path | str = "data/processed/dialogue_iterations.jsonl",
        backup_root: Path | str = "data/processed/review_backups",
        invalidate_user: Callable[[str], None] | None = None,
    ) -> None:
        self.ordinary_memory_repo = ordinary_memory_repo
        self.relationship_memory_repo = relationship_memory_repo
        self.relationship_state_repo = relationship_state_repo
        self.dynamic_persona_repo = dynamic_persona_repo
        self.analyzer = analyzer
        self.case_repo = case_repo or ArchiveReviewCaseRepository()
        self.archive_root = Path(archive_root)
        self.registry_path = Path(registry_path)
        self.backup_root = Path(backup_root)
        self.invalidate_user = invalidate_user or (lambda _user_id: None)
        self.transaction_manager = ArchiveReviewTransactionManager(
            ordinary_memory_repo=self.ordinary_memory_repo,
            relationship_memory_repo=self.relationship_memory_repo,
            relationship_state_repo=self.relationship_state_repo,
            dynamic_persona_repo=self.dynamic_persona_repo,
            registry_path=self.registry_path,
            backup_root=self.backup_root,
            invalidate_user=self.invalidate_user,
        )
        self._apply_locks: dict[tuple[str, str], Lock] = {}
        self._apply_locks_guard = Lock()

    def get_case(self, user_id: str, session_id: str) -> dict[str, object] | None:
        with self._apply_lock(user_id, session_id):
            case = self.case_repo.get(user_id, session_id)
            if case is not None and case.status == "applying":
                self._recover_interrupted_apply(case)
            return case.to_dict() if case else None

    def analyze(self, user_id: str, session_id: str) -> dict[str, object]:
        archive_path, archive = self._load_archive(user_id, session_id)
        archive_hash = _file_hash(archive_path)
        existing = self.case_repo.get(user_id, session_id)
        if existing is not None and existing.status == "applied":
            return existing.to_dict()

        state = self.relationship_state_repo.get_state(user_id)
        context = {
            "archive": archive,
            "current_ordinary_memories": [
                memory_to_dict(memory)
                for memory in self.ordinary_memory_repo.list_by_user(user_id)
            ],
            "current_relationship_memories": [
                relationship_memory_to_dict(memory)
                for memory in self.relationship_memory_repo.list_by_user(user_id)
            ],
            "current_relationship_state": relationship_state_to_dict(state),
            "confirmed_relationship_events": [
                relationship_event_to_dict(event)
                for event in self.relationship_state_repo.list_events(user_id)[-20:]
            ],
            "active_dynamic_persona_rules": [
                rule.__dict__ for rule in self.dynamic_persona_repo.list_active(user_id)
            ],
            "base_persona": _read_optional("src/prompts/xiaojing_persona.md"),
            "anti_ai_guideline": _read_optional("docs/小景去AI味回复规范.md"),
        }
        review, model = self.analyzer.analyze(context)
        now = datetime.now(timezone.utc).isoformat()
        actions = [
            ArchiveReviewAction(
                action_id=_action_id(user_id, session_id, index, raw),
                action_type=str(raw["action_type"]),
                title=str(raw["title"]),
                reason=str(raw["reason"]),
                evidence=list(raw["evidence"]),
                payload=dict(raw["payload"]),
            )
            for index, raw in enumerate(review["actions"])
        ]
        case = ArchiveReviewCase(
            case_id=f"{user_id}:{session_id}",
            user_id=user_id,
            session_id=session_id,
            archive_path=str(archive_path),
            archive_hash=archive_hash,
            status="analyzed",
            summary=str(review["summary"]),
            model=model,
            actions=actions,
            created_at=existing.created_at if existing else now,
            updated_at=now,
        )
        self.case_repo.save(case)
        return case.to_dict()

    def apply(
        self,
        user_id: str,
        session_id: str,
        approved_action_ids: list[str],
    ) -> dict[str, object]:
        with self._apply_lock(user_id, session_id):
            return self._apply(user_id, session_id, approved_action_ids)

    def update_draft(
        self,
        user_id: str,
        session_id: str,
        summary: str,
        action_drafts: list[dict[str, object]],
    ) -> dict[str, object]:
        with self._apply_lock(user_id, session_id):
            case = self.case_repo.get(user_id, session_id)
            if case is None:
                raise ValueError("请先运行 AI 复盘")
            if case.status == "applied":
                raise ValueError("已应用的复盘不能再修改")
            if case.status != "analyzed":
                raise ValueError("当前复盘状态不能修改，请重新分析")
            archive_path = Path(case.archive_path)
            if not archive_path.exists() or _file_hash(archive_path) != case.archive_hash:
                case.status = "stale"
                case.error = "归档内容在审核后发生变化，请重新分析"
                self.case_repo.save(case)
                raise ValueError(case.error)

            drafts_by_id = {str(draft.get("action_id", "")): draft for draft in action_drafts}
            known_ids = {action.action_id for action in case.actions}
            if set(drafts_by_id) != known_ids or len(action_drafts) != len(known_ids):
                raise ValueError("复盘动作列表与原分析结果不一致")

            updated_actions = []
            for action in case.actions:
                draft = drafts_by_id[action.action_id]
                updated = ArchiveReviewAction(
                    action_id=action.action_id,
                    action_type=action.action_type,
                    title=_required_text(draft, "title"),
                    reason=str(draft.get("reason", "")).strip(),
                    evidence=_string_list(draft.get("evidence", [])),
                    payload=_required_payload(draft),
                    approved=action.approved,
                )
                self._validate_action(case, updated)
                updated_actions.append(updated)

            case.summary = summary.strip()
            case.actions = updated_actions
            case.updated_at = datetime.now(timezone.utc).isoformat()
            case.error = None
            self.case_repo.save(case)
            return case.to_dict()

    def _apply(
        self,
        user_id: str,
        session_id: str,
        approved_action_ids: list[str],
    ) -> dict[str, object]:
        case = self.case_repo.get(user_id, session_id)
        if case is None:
            raise ValueError("请先运行 AI 复盘")
        if case.status == "applying":
            self._recover_interrupted_apply(case)
        if case.status == "applied":
            return case.to_dict()
        archive_path = Path(case.archive_path)
        if not archive_path.exists() or _file_hash(archive_path) != case.archive_hash:
            case.status = "stale"
            case.error = "归档内容在审核后发生变化，请重新分析"
            self.case_repo.save(case)
            raise ValueError(case.error)

        known_ids = {action.action_id for action in case.actions}
        unknown_ids = set(approved_action_ids).difference(known_ids)
        if unknown_ids:
            raise ValueError(f"包含未知审核动作：{sorted(unknown_ids)}")
        approved = set(approved_action_ids)
        for action in case.actions:
            action.approved = action.action_id in approved

        for action in case.actions:
            if action.approved:
                self._validate_action(case, action)

        self._create_backup(case)
        case.status = "applying"
        case.updated_at = datetime.now(timezone.utc).isoformat()
        self.case_repo.save(case)
        try:
            for action in case.actions:
                if not action.approved or action.applied:
                    continue
                action.result = self._apply_action(case, action)
                action.applied = True
                case.updated_at = datetime.now(timezone.utc).isoformat()
                self.case_repo.save(case)
            self.invalidate_user(user_id)
            applied = [action for action in case.actions if action.applied]
            registry_status = "processed" if applied else "no_change_confirmed"
            if not _registry_contains(self.registry_path, user_id, session_id):
                append_dialogue_iteration_record(
                    DialogueIterationRecord(
                        user_id=user_id,
                        session_id=session_id,
                        status=registry_status,
                        archive_path=case.archive_path,
                        notes=_registry_notes(case, applied),
                    ),
                    registry_path=self.registry_path,
                )
            case.status = "applied"
            case.error = None
            case.updated_at = datetime.now(timezone.utc).isoformat()
            self.case_repo.save(case)
        except Exception as exc:
            rollback_error = self._rollback(case)
            self._reset_action_results(case)
            case.status = "analyzed" if rollback_error is None else "failed"
            case.error = (
                f"应用失败，已自动回滚：{exc}"
                if rollback_error is None
                else f"应用失败且自动回滚失败：{exc}；{rollback_error}"
            )
            case.updated_at = datetime.now(timezone.utc).isoformat()
            self.case_repo.save(case)
            if rollback_error is not None:
                raise RuntimeError(case.error) from exc
            raise
        return case.to_dict()

    def _apply_lock(self, user_id: str, session_id: str) -> Lock:
        key = (user_id, session_id)
        with self._apply_locks_guard:
            return self._apply_locks.setdefault(key, Lock())

    def _apply_action(
        self,
        case: ArchiveReviewCase,
        action: ArchiveReviewAction,
    ) -> dict[str, object]:
        handlers = {
            "ordinary_memory_create": self._ordinary_create,
            "ordinary_memory_supersede": self._ordinary_supersede,
            "relationship_memory_create": self._relationship_create,
            "relationship_memory_supersede": self._relationship_supersede,
            "relationship_state_update": self._relationship_state_update,
            "persona_rule_create": self._persona_create,
            "persona_rule_deactivate": self._persona_deactivate,
        }
        return handlers[action.action_type](case, action)

    def _validate_action(self, case: ArchiveReviewCase, action: ArchiveReviewAction) -> None:
        payload = action.payload
        if action.action_type == "ordinary_memory_create":
            _ordinary_memory(case, action, payload, "validation")
            return
        if action.action_type == "ordinary_memory_supersede":
            target_id = _required_text(payload, "target_memory_id")
            if _find_by_id(self.ordinary_memory_repo.list_by_user(case.user_id), target_id) is None:
                raise ValueError(f"普通记忆不存在：{target_id}")
            replacement = payload.get("replacement")
            if not isinstance(replacement, dict):
                raise ValueError("replacement 必须是对象")
            _ordinary_memory(case, action, replacement, "validation")
            return
        if action.action_type == "relationship_memory_create":
            _relationship_memory(case, action, payload, "validation")
            return
        if action.action_type == "relationship_memory_supersede":
            target_id = _required_text(payload, "target_memory_id")
            if _find_by_id(self.relationship_memory_repo.list_by_user(case.user_id), target_id) is None:
                raise ValueError(f"RME 记忆不存在：{target_id}")
            replacement = payload.get("replacement")
            if not isinstance(replacement, dict):
                raise ValueError("replacement 必须是对象")
            _relationship_memory(case, action, replacement, "validation")
            return
        if action.action_type == "relationship_state_update":
            stage = str(payload.get("stage", ""))
            if stage not in {"new", "familiar", "close", "intimate"}:
                raise ValueError(f"不支持的关系阶段：{stage}")
            for key in ("affinity", "trust", "stability"):
                _percent(payload.get(key))
            return
        if action.action_type == "persona_rule_create":
            _required_text(payload, "content")
            return
        if action.action_type == "persona_rule_deactivate":
            rule_id = _required_text(payload, "target_rule_id")
            if self.dynamic_persona_repo.get(case.user_id, rule_id) is None:
                raise ValueError(f"动态人格规则不存在：{rule_id}")
            return
        raise ValueError(f"不支持的审核动作：{action.action_type}")

    def _ordinary_create(self, case, action) -> dict[str, object]:
        memory_id = f"review_mem_{_short_hash(action.action_id)}"
        existing = _find_by_id(self.ordinary_memory_repo.list_by_user(case.user_id), memory_id)
        if existing is None:
            self.ordinary_memory_repo.add(
                _ordinary_memory(case, action, action.payload, memory_id)
            )
        return {"memory_id": memory_id}

    def _ordinary_supersede(self, case, action) -> dict[str, object]:
        target_id = _required_text(action.payload, "target_memory_id")
        target = _find_by_id(self.ordinary_memory_repo.list_by_user(case.user_id), target_id)
        if target is None:
            raise ValueError(f"普通记忆不存在：{target_id}")
        replacement = action.payload.get("replacement")
        if not isinstance(replacement, dict):
            raise ValueError("replacement 必须是对象")
        memory_id = f"review_mem_{_short_hash(action.action_id)}"
        if _find_by_id(self.ordinary_memory_repo.list_by_user(case.user_id), memory_id) is None:
            memory = _ordinary_memory(case, action, replacement, memory_id)
            memory.supersedes = target_id
            self.ordinary_memory_repo.add(memory)
        target.status = "superseded"
        target.updated_at = datetime.now(timezone.utc)
        self.ordinary_memory_repo.update(target)
        return {"memory_id": memory_id, "superseded": target_id}

    def _relationship_create(self, case, action) -> dict[str, object]:
        memory_id = f"review_rme_{_short_hash(action.action_id)}"
        existing = _find_by_id(self.relationship_memory_repo.list_by_user(case.user_id), memory_id)
        if existing is None:
            memory = _relationship_memory(case, action, action.payload, memory_id)
            state = self.relationship_state_repo.get_state(case.user_id)
            memory.relationship_stage = state.stage
            memory.trust = state.trust
            memory.stability = state.stability
            self.relationship_memory_repo.add(memory)
        return {"memory_id": memory_id}

    def _relationship_supersede(self, case, action) -> dict[str, object]:
        target_id = _required_text(action.payload, "target_memory_id")
        target = _find_by_id(self.relationship_memory_repo.list_by_user(case.user_id), target_id)
        if target is None:
            raise ValueError(f"RME 记忆不存在：{target_id}")
        replacement = action.payload.get("replacement")
        if not isinstance(replacement, dict):
            raise ValueError("replacement 必须是对象")
        memory_id = f"review_rme_{_short_hash(action.action_id)}"
        if _find_by_id(self.relationship_memory_repo.list_by_user(case.user_id), memory_id) is None:
            memory = _relationship_memory(case, action, replacement, memory_id)
            state = self.relationship_state_repo.get_state(case.user_id)
            memory.relationship_stage = state.stage
            memory.trust = state.trust
            memory.stability = state.stability
            memory.supersedes = target_id
            self.relationship_memory_repo.add(memory)
        target.status = "superseded"
        target.updated_at = datetime.now(timezone.utc)
        self.relationship_memory_repo.update(target)
        return {"memory_id": memory_id, "superseded": target_id}

    def _relationship_state_update(self, case, action) -> dict[str, object]:
        current = self.relationship_state_repo.get_state(case.user_id)
        stage = str(action.payload.get("stage", current.stage))
        if stage not in {"new", "familiar", "close", "intimate"}:
            raise ValueError(f"不支持的关系阶段：{stage}")
        event = self.relationship_state_repo.apply_ai_update(
            user_id=case.user_id,
            session_id=case.session_id,
            affinity=_percent(action.payload.get("affinity", current.affinity)),
            trust=_percent(action.payload.get("trust", current.trust)),
            stability=_percent(action.payload.get("stability", current.stability)),
            stage=stage,
            reason=action.reason,
            evidence=action.evidence,
            review_action_id=action.action_id,
        )
        return relationship_event_to_dict(event)

    def _persona_create(self, case, action) -> dict[str, object]:
        rule_id = f"persona_{_short_hash(action.action_id)}"
        self.dynamic_persona_repo.add(
            DynamicPersonaRule(
                rule_id=rule_id,
                user_id=case.user_id,
                content=_required_text(action.payload, "content"),
                reason=action.reason,
                source_session_id=case.session_id,
                review_action_id=action.action_id,
            )
        )
        return {"rule_id": rule_id}

    def _persona_deactivate(self, case, action) -> dict[str, object]:
        rule_id = _required_text(action.payload, "target_rule_id")
        if not self.dynamic_persona_repo.deactivate(case.user_id, rule_id, action.action_id):
            raise ValueError(f"动态人格规则不存在：{rule_id}")
        return {"deactivated_rule_id": rule_id}

    def _load_archive(self, user_id: str, session_id: str) -> tuple[Path, dict[str, object]]:
        user_dir = self.archive_root / _safe_name(user_id)
        for path in user_dir.glob("*.json") if user_dir.exists() else []:
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            if str(data.get("session_id")) == session_id:
                return path, data
        raise ValueError("找不到指定归档")

    def _create_backup(self, case: ArchiveReviewCase) -> None:
        self.transaction_manager.create_backup(case)

    def _rollback(self, case: ArchiveReviewCase) -> str | None:
        return self.transaction_manager.rollback(case)

    def _recover_interrupted_apply(self, case: ArchiveReviewCase) -> None:
        self.transaction_manager.recover_interrupted_apply(case, self.case_repo)

    @staticmethod
    def _reset_action_results(case: ArchiveReviewCase) -> None:
        ArchiveReviewTransactionManager.reset_action_results(case)

    def _transaction_backup_dir(self, case: ArchiveReviewCase) -> Path:
        return self.transaction_manager.backup_dir(case)

    def _transaction_paths(self, case: ArchiveReviewCase) -> dict[str, Path]:
        return self.transaction_manager.paths(case)


def _ordinary_memory(case, action, payload, memory_id: str) -> MemoryRecord:
    kind = str(payload.get("kind", "event"))
    if kind not in {"fact", "preference", "emotion", "event"}:
        raise ValueError(f"不支持的普通记忆类型：{kind}")
    return MemoryRecord(
        memory_id=memory_id,
        user_id=case.user_id,
        kind=kind,  # type: ignore[arg-type]
        content=_required_text(payload, "content"),
        source="system",
        session_id=case.session_id,
        importance=_unit_float(payload.get("importance", 0.5)),
        confidence=_unit_float(payload.get("confidence", 0.5)),
        emotion=_optional_text(payload.get("emotion")),
        entities=_string_list(payload.get("entities", [])),
        tags=[*_string_list(payload.get("tags", [])), "ai_archive_review"],
        evidence=" | ".join(action.evidence) or None,
    )


def _relationship_memory(case, action, payload, memory_id: str) -> RelationshipMemoryRecord:
    kind = str(payload.get("kind", "shared_experience"))
    allowed = {
        "fact", "preference", "emotion", "event",
        "shared_experience", "reflection", "milestone", "boundary",
    }
    if kind not in allowed:
        raise ValueError(f"不支持的 RME 记忆类型：{kind}")
    return RelationshipMemoryRecord(
        memory_id=memory_id,
        user_id=case.user_id,
        kind=kind,  # type: ignore[arg-type]
        content=_required_text(payload, "content"),
        importance_base=_unit_float(payload.get("importance", 0.5)),
        confidence=_unit_float(payload.get("confidence", 0.5)),
        emotion_before=_optional_text(payload.get("emotion_before")),
        emotion_after=_optional_text(payload.get("emotion_after")),
        emotion_intensity=_unit_float(payload.get("emotion_intensity", 0.0)),
        relationship_stage="familiar",
        chain_ids=_string_list(payload.get("chain_ids", [])),
        tags=[*_string_list(payload.get("tags", [])), "ai_archive_review"],
        source="ai_archive_review",
        session_id=case.session_id,
    )


def _find_by_id(items, item_id: str):
    return next((item for item in items if item.memory_id == item_id), None)


def _required_text(data: dict, key: str) -> str:
    value = str(data.get(key, "")).strip()
    if not value:
        raise ValueError(f"缺少必填字段：{key}")
    return value


def _required_payload(data: dict[str, object]) -> dict[str, object]:
    payload = data.get("payload")
    if not isinstance(payload, dict):
        raise ValueError("payload 必须是对象")
    return payload


def _optional_text(value: object) -> str | None:
    text = str(value).strip() if value is not None else ""
    return text or None


def _string_list(value: object) -> list[str]:
    return [str(item) for item in value] if isinstance(value, list) else []


def _unit_float(value: object) -> float:
    try:
        return max(0.0, min(1.0, float(value)))
    except (TypeError, ValueError) as exc:
        raise ValueError(f"必须是 0 到 1 之间的数字：{value}") from exc


def _percent(value: object) -> int:
    try:
        return max(0, min(100, int(value)))
    except (TypeError, ValueError) as exc:
        raise ValueError(f"必须是 0 到 100 之间的整数：{value}") from exc


def _action_id(user_id: str, session_id: str, index: int, raw: dict) -> str:
    content = json.dumps(raw, ensure_ascii=False, sort_keys=True)
    digest = sha256(f"{user_id}:{session_id}:{index}:{content}".encode("utf-8")).hexdigest()[:16]
    return f"review_action_{digest}"


def _short_hash(value: str) -> str:
    return sha256(value.encode("utf-8")).hexdigest()[:16]


def _file_hash(path: Path) -> str:
    return sha256(path.read_bytes()).hexdigest()


def _read_optional(path: Path | str) -> str:
    target = Path(path)
    return target.read_text(encoding="utf-8") if target.exists() else ""


def _safe_name(value: str) -> str:
    safe = "".join(ch if ch.isalnum() or ch in "._-" else "_" for ch in value)
    return safe.strip("._") or "unknown"


def _registry_notes(case: ArchiveReviewCase, actions: list[ArchiveReviewAction]) -> str:
    if not actions:
        return f"同模型 AI 复盘后确认无需修改。{case.summary}".strip()
    titles = "、".join(action.title for action in actions)
    return f"同模型 AI 复盘并经用户批准后已应用：{titles}。{case.summary}".strip()


def _registry_contains(path: Path, user_id: str, session_id: str) -> bool:
    if not path.exists():
        return False
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        if not line.strip():
            continue
        data = json.loads(line)
        if data.get("user_id") == user_id and data.get("session_id") == session_id:
            return True
    return False
