import json

from src.services.admin import dashboard as dashboard_module
from src.services.admin.dashboard import AdminDashboardService, _visible_turns
from src.storage.relational.dynamic_persona_repo import (
    DynamicPersonaRepository,
    DynamicPersonaRule,
)


def test_dashboard_enriches_status_and_loads_visible_archive(monkeypatch, tmp_path) -> None:
    archive_path = tmp_path / "session.json"
    archive_path.write_text(
        json.dumps(
            {
                "turns": [
                    {"role": "user", "content": " 你好 ", "created_at": "now"},
                    {"role": "assistant", "content": " "},
                    "invalid",
                ]
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    status = {
        "all": [
            {
                "user_id": "u1",
                "session_id": "s1",
                "archive_path": str(archive_path),
                "archive_name": "session",
                "ended_at": "2026-01-01T00:00:00Z",
                "ended_at_display": "2026-01-01 08:00:00",
                "message_count": 2,
                "dialogue_iteration": "pending",
                "affinity_events": 1,
            }
        ],
        "pending_dialogue_iteration": [],
        "completed": [],
        "anomalies": [],
    }
    monkeypatch.setattr(dashboard_module, "build_review_loop_status", lambda user_id: status)

    class CaseRepo:
        def get(self, user_id, session_id):
            assert (user_id, session_id) == ("u1", "s1")
            return type("Case", (), {"status": "analyzed"})()

    service = AdminDashboardService(review_case_repo=CaseRepo())
    result = service.session_archive("u1", "s1")

    assert result is not None
    assert result["review_case_status"] == "analyzed"
    assert result["turns"] == [
        {"role": "user", "content": "你好", "created_at": "now", "source": None}
    ]
    assert service.session_archive("u1", "missing") is None

    archive_path.write_text("{", encoding="utf-8")
    assert service.session_archive("u1", "s1") is None


def test_dashboard_records_iteration_and_lists_persona_documents(monkeypatch, tmp_path) -> None:
    captured = []
    monkeypatch.setattr(dashboard_module, "append_dialogue_iteration_record", captured.append)
    existing = tmp_path / "persona.md"
    existing.write_text("主人格内容", encoding="utf-8")
    monkeypatch.setattr(dashboard_module, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(
        dashboard_module,
        "PERSONA_DOCS",
        {
            "existing": {"title": "主人格", "path": existing.relative_to(tmp_path)},
            "missing": {"title": "缺失文档", "path": "missing.md"},
        },
    )
    persona = DynamicPersonaRepository(tmp_path / "rules.jsonl")
    persona.add(DynamicPersonaRule("r1", "live2d_user", "少追问", "自然", "s1", "a1"))
    service = AdminDashboardService(dynamic_persona_repo=persona)

    recorded = service.record_dialogue_iteration("u1", "s1", "processed", "a.json", "done")
    docs = service.persona_docs()

    assert recorded == {"recorded": True, "user_id": "u1", "session_id": "s1", "status": "processed"}
    assert captured[0].notes == "done"
    assert docs[0]["exists"] is True and docs[0]["content"] == "主人格内容"
    assert docs[1]["exists"] is False and docs[1]["content"] == ""
    assert docs[2]["id"] == "runtime_persona_rules"
    assert docs[2]["content"] == "- 少追问"


def test_visible_turns_handles_non_lists_and_default_roles() -> None:
    assert _visible_turns({}) == []
    assert _visible_turns([{"content": "system note", "source": "archive"}]) == [
        {"role": "system", "content": "system note", "created_at": None, "source": "archive"}
    ]
