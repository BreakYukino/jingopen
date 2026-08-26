import json
from concurrent.futures import ThreadPoolExecutor

import pytest

from src.core.memory.models import MemoryRecord
from src.services.review.archive_review_service import ArchiveReviewService
from src.storage.relational.affinity_repo import RelationshipStateRepository
from src.storage.relational.archive_review_case_repo import ArchiveReviewCaseRepository
from src.storage.relational.dynamic_persona_repo import DynamicPersonaRepository
from src.storage.relational.jsonl_memory_repo import JsonlMemoryRepository
from src.storage.relational.relationship_memory_repo import RelationshipMemoryRepository


class FakeAnalyzer:
    def analyze(self, context):
        assert context["archive"]["session_id"] == "s1"
        return (
            {
                "summary": "AI 自主判断本轮存在四类长期变化",
                "actions": [
                    {
                        "action_type": "ordinary_memory_create",
                        "title": "保存陪伴偏好",
                        "reason": "未来聊天可复用",
                        "evidence": ["陪我发会呆"],
                        "payload": {
                            "kind": "preference",
                            "content": "示例用户有时偏好安静陪伴",
                            "importance": 0.6,
                            "confidence": 0.8,
                            "tags": ["陪伴"],
                        },
                    },
                    {
                        "action_type": "relationship_memory_create",
                        "title": "保存安静陪伴经历",
                        "reason": "形成共同互动方式",
                        "evidence": ["嗯，那我陪你"],
                        "payload": {
                            "kind": "shared_experience",
                            "content": "示例用户曾主动让小景安静陪伴",
                            "importance": 0.65,
                            "confidence": 0.8,
                            "chain_ids": ["quiet_companionship"],
                        },
                    },
                    {
                        "action_type": "relationship_state_update",
                        "title": "更新关系状态",
                        "reason": "主动寻求陪伴体现信任",
                        "evidence": ["陪我发会呆"],
                        "payload": {
                            "affinity": 23,
                            "trust": 25,
                            "stability": 20,
                            "stage": "familiar",
                        },
                    },
                    {
                        "action_type": "persona_rule_create",
                        "title": "安静陪伴时少追问",
                        "reason": "保持自然陪伴",
                        "evidence": ["陪我发会呆"],
                        "payload": {"content": "示例用户想安静待着时，少追问，简短陪着就好。"},
                    },
                ],
            },
            "same-xiaojing-model",
        )


def _review_service(tmp_path):
    archive_root = tmp_path / "archives"
    user_dir = archive_root / "live2d_user"
    user_dir.mkdir(parents=True)
    (user_dir / "s1.json").write_text(
        json.dumps(
            {
                "user_id": "live2d_user",
                "session_id": "s1",
                "turns": [
                    {"role": "user", "content": "陪我发会呆"},
                    {"role": "assistant", "content": "嗯，那我陪你"},
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    ordinary = JsonlMemoryRepository(tmp_path / "ordinary.jsonl")
    relationship = RelationshipMemoryRepository(tmp_path / "relationship.jsonl")
    state_repo = RelationshipStateRepository(tmp_path / "affinity")
    persona = DynamicPersonaRepository(tmp_path / "persona.jsonl")
    case_repo = ArchiveReviewCaseRepository(tmp_path / "cases")
    service = ArchiveReviewService(
        ordinary_memory_repo=ordinary,
        relationship_memory_repo=relationship,
        relationship_state_repo=state_repo,
        dynamic_persona_repo=persona,
        analyzer=FakeAnalyzer(),
        case_repo=case_repo,
        archive_root=archive_root,
        registry_path=tmp_path / "iterations.jsonl",
        backup_root=tmp_path / "backups",
    )
    return service, ordinary, relationship, state_repo, persona, case_repo


def test_review_approval_applies_real_state_once(tmp_path) -> None:
    archive_root = tmp_path / "archives"
    user_dir = archive_root / "live2d_user"
    user_dir.mkdir(parents=True)
    (user_dir / "s1.json").write_text(
        json.dumps(
            {
                "user_id": "live2d_user",
                "session_id": "s1",
                "turns": [
                    {"role": "user", "content": "陪我发会呆"},
                    {"role": "assistant", "content": "嗯，那我陪你"},
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    ordinary = JsonlMemoryRepository(tmp_path / "ordinary.jsonl")
    relationship = RelationshipMemoryRepository(tmp_path / "relationship.jsonl")
    state_repo = RelationshipStateRepository(tmp_path / "affinity")
    persona = DynamicPersonaRepository(tmp_path / "persona.jsonl")
    invalidated = []
    service = ArchiveReviewService(
        ordinary_memory_repo=ordinary,
        relationship_memory_repo=relationship,
        relationship_state_repo=state_repo,
        dynamic_persona_repo=persona,
        analyzer=FakeAnalyzer(),
        case_repo=ArchiveReviewCaseRepository(tmp_path / "cases"),
        archive_root=archive_root,
        registry_path=tmp_path / "iterations.jsonl",
        backup_root=tmp_path / "backups",
        invalidate_user=invalidated.append,
    )

    review_case = service.analyze("live2d_user", "s1")
    draft_actions = [
        {
            "action_id": action["action_id"],
            "title": action["title"],
            "reason": action["reason"],
            "evidence": action["evidence"],
            "payload": action["payload"],
        }
        for action in review_case["actions"]
    ]
    draft_actions[0]["title"] = "保存用户修改后的陪伴偏好"
    draft_actions[0]["payload"]["content"] = "示例用户希望安静陪伴时不要追问"
    review_case = service.update_draft(
        "live2d_user",
        "s1",
        "用户修改后的复盘摘要",
        draft_actions,
    )
    action_ids = [action["action_id"] for action in review_case["actions"]]
    with ThreadPoolExecutor(max_workers=2) as executor:
        applied, repeated = list(
            executor.map(
                lambda _: service.apply("live2d_user", "s1", action_ids),
                range(2),
            )
        )

    assert applied["status"] == "applied"
    assert repeated["status"] == "applied"
    assert len(ordinary.list_by_user("live2d_user")) == 1
    assert ordinary.list_by_user("live2d_user")[0].content == "示例用户希望安静陪伴时不要追问"
    assert len(relationship.list_by_user("live2d_user")) == 1
    state = state_repo.get_state("live2d_user")
    assert (state.affinity, state.trust, state.stability, state.stage) == (23, 25, 20, "familiar")
    assert len(state_repo.list_events("live2d_user")) == 1
    assert len(persona.list_active("live2d_user")) == 1
    assert invalidated == ["live2d_user"]
    registry_rows = (tmp_path / "iterations.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(registry_rows) == 1
    assert json.loads(registry_rows[0])["status"] == "processed"
    assert (tmp_path / "backups" / "live2d_user" / "s1").exists()


def test_review_draft_rejects_invalid_payload_without_overwriting_case(tmp_path) -> None:
    archive_root = tmp_path / "archives"
    user_dir = archive_root / "live2d_user"
    user_dir.mkdir(parents=True)
    (user_dir / "s1.json").write_text(
        json.dumps({"session_id": "s1", "turns": []}),
        encoding="utf-8",
    )
    case_repo = ArchiveReviewCaseRepository(tmp_path / "cases")
    service = ArchiveReviewService(
        ordinary_memory_repo=JsonlMemoryRepository(tmp_path / "ordinary.jsonl"),
        relationship_memory_repo=RelationshipMemoryRepository(tmp_path / "relationship.jsonl"),
        relationship_state_repo=RelationshipStateRepository(tmp_path / "affinity"),
        dynamic_persona_repo=DynamicPersonaRepository(tmp_path / "persona.jsonl"),
        analyzer=FakeAnalyzer(),
        case_repo=case_repo,
        archive_root=archive_root,
    )
    original = service.analyze("live2d_user", "s1")
    drafts = [
        {
            "action_id": action["action_id"],
            "title": action["title"],
            "reason": action["reason"],
            "evidence": action["evidence"],
            "payload": action["payload"],
        }
        for action in original["actions"]
    ]
    drafts[0]["payload"] = {"kind": "preference", "content": ""}

    try:
        service.update_draft("live2d_user", "s1", "invalid", drafts)
    except ValueError as error:
        assert "content" in str(error)
    else:
        raise AssertionError("invalid draft should fail")

    stored = case_repo.get("live2d_user", "s1")
    assert stored is not None
    assert stored.summary == original["summary"]
    assert stored.actions[0].payload == original["actions"][0]["payload"]


def test_apply_failure_rolls_back_every_store_and_can_retry(monkeypatch, tmp_path) -> None:
    service, ordinary, relationship, state_repo, persona, case_repo = _review_service(tmp_path)
    review = service.analyze("live2d_user", "s1")
    action_ids = [action["action_id"] for action in review["actions"]]
    original_add = persona.add

    def fail_persona_add(_rule) -> None:
        raise OSError("persona disk unavailable")

    monkeypatch.setattr(persona, "add", fail_persona_add)
    with pytest.raises(OSError, match="persona disk unavailable"):
        service.apply("live2d_user", "s1", action_ids)

    assert ordinary.list_by_user("live2d_user") == []
    assert relationship.list_by_user("live2d_user") == []
    state = state_repo.get_state("live2d_user")
    assert (state.affinity, state.trust, state.stability, state.stage) == (20, 20, 20, "new")
    assert state_repo.list_events("live2d_user") == []
    assert persona.list_by_user("live2d_user") == []
    assert not (tmp_path / "iterations.jsonl").exists()
    stored = case_repo.get("live2d_user", "s1")
    assert stored is not None
    assert stored.status == "analyzed"
    assert "已自动回滚" in (stored.error or "")
    assert all(not action.applied and action.result is None for action in stored.actions)

    monkeypatch.setattr(persona, "add", original_add)
    retried = service.apply("live2d_user", "s1", action_ids)
    assert retried["status"] == "applied"
    assert len(ordinary.list_by_user("live2d_user")) == 1
    assert len(relationship.list_by_user("live2d_user")) == 1
    assert len(state_repo.list_events("live2d_user")) == 1
    assert len(persona.list_active("live2d_user")) == 1


def test_failure_after_registry_write_restores_registry(monkeypatch, tmp_path) -> None:
    service, ordinary, relationship, state_repo, persona, case_repo = _review_service(tmp_path)
    review = service.analyze("live2d_user", "s1")
    action_ids = [action["action_id"] for action in review["actions"]]
    original_save = case_repo.save
    failed = False

    def fail_final_save(case) -> None:
        nonlocal failed
        if case.status == "applied" and not failed:
            failed = True
            raise OSError("case write failed")
        original_save(case)

    monkeypatch.setattr(case_repo, "save", fail_final_save)
    with pytest.raises(OSError, match="case write failed"):
        service.apply("live2d_user", "s1", action_ids)

    assert ordinary.list_by_user("live2d_user") == []
    assert relationship.list_by_user("live2d_user") == []
    assert state_repo.list_events("live2d_user") == []
    assert persona.list_by_user("live2d_user") == []
    assert not (tmp_path / "iterations.jsonl").exists()


def test_get_case_recovers_interrupted_apply(tmp_path) -> None:
    service, ordinary, _relationship, _state_repo, _persona, case_repo = _review_service(tmp_path)
    service.analyze("live2d_user", "s1")
    case = case_repo.get("live2d_user", "s1")
    assert case is not None
    service._create_backup(case)
    ordinary.add(MemoryRecord("partial", "live2d_user", "fact", "不完整写入"))
    case.status = "applying"
    case.actions[0].applied = True
    case.actions[0].result = {"memory_id": "partial"}
    case_repo.save(case)

    recovered = service.get_case("live2d_user", "s1")

    assert recovered is not None
    assert recovered["status"] == "analyzed"
    assert "已自动恢复" in recovered["error"]
    assert ordinary.list_by_user("live2d_user") == []
    assert all(not action["applied"] and action["result"] is None for action in recovered["actions"])


def test_interrupted_apply_with_missing_manifest_is_marked_failed(tmp_path) -> None:
    service, _ordinary, _relationship, _state_repo, _persona, case_repo = _review_service(tmp_path)
    service.analyze("live2d_user", "s1")
    case = case_repo.get("live2d_user", "s1")
    assert case is not None
    case.status = "applying"
    case_repo.save(case)

    with pytest.raises(RuntimeError, match="自动恢复失败"):
        service.get_case("live2d_user", "s1")

    failed = case_repo.get("live2d_user", "s1")
    assert failed is not None
    assert failed.status == "failed"
    assert "自动恢复失败" in (failed.error or "")


def test_preflight_validation_failure_creates_no_backup_or_writes(tmp_path) -> None:
    service, ordinary, relationship, state_repo, persona, case_repo = _review_service(tmp_path)
    review = service.analyze("live2d_user", "s1")
    case = case_repo.get("live2d_user", "s1")
    assert case is not None
    case.actions[0].payload["content"] = ""
    case_repo.save(case)

    with pytest.raises(ValueError, match="content"):
        service.apply("live2d_user", "s1", [review["actions"][0]["action_id"]])

    assert ordinary.list_by_user("live2d_user") == []
    assert relationship.list_by_user("live2d_user") == []
    assert state_repo.list_events("live2d_user") == []
    assert persona.list_by_user("live2d_user") == []
    assert not (tmp_path / "backups").exists()
