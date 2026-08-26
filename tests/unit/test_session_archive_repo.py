import json
import re

import pytest

import src.storage.relational.session_archive_repo as archive_module
from src.storage.relational.session_archive_repo import SessionArchiveRepository


def test_recent_archives_returns_latest_two_and_filters_turns(tmp_path) -> None:
    repo = SessionArchiveRepository(tmp_path / "session_archives")
    user_dir = tmp_path / "session_archives" / "u1"
    user_dir.mkdir(parents=True)

    archives = [
        {
            "session_id": "current",
            "ended_at": "2026-06-20T12:00:00+00:00",
            "turns": [{"role": "user", "content": "current should be excluded"}],
        },
        {
            "session_id": "old",
            "ended_at": "2026-06-18T12:00:00+00:00",
            "turns": [{"role": "user", "content": "old user"}],
        },
        {
            "session_id": "mid",
            "ended_at": "2026-06-19T12:00:00+00:00",
            "turns": [
                {"role": "system", "content": "system hidden"},
                {"role": "user", "content": "mid user", "created_at": "2026-06-19T11:00:00+00:00"},
                {"role": "assistant", "content": "mid assistant"},
                {"role": "assistant", "content": "   "},
            ],
        },
        {
            "session_id": "new",
            "ended_at": "2026-06-20T11:00:00+00:00",
            "turns": [
                {"role": "assistant", "content": "new assistant"},
                {"role": "tool", "content": "tool hidden"},
                {"role": "user", "content": "new user"},
            ],
        },
    ]
    for archive in archives:
        (user_dir / f"{archive['session_id']}.json").write_text(
            json.dumps(archive, ensure_ascii=False),
            encoding="utf-8",
        )
    (user_dir / "broken.json").write_text("{", encoding="utf-8")

    recent = repo.recent_archives("u1", "current", limit=2)

    assert [archive["session_id"] for archive in recent] == ["new", "mid"]
    assert [turn["role"] for turn in recent[0]["turns"]] == ["assistant", "user"]
    assert [turn["content"] for turn in recent[0]["turns"]] == ["new assistant", "new user"]
    assert [turn["role"] for turn in recent[1]["turns"]] == ["user", "assistant"]
    assert "system hidden" not in json.dumps(recent, ensure_ascii=False)
    assert "tool hidden" not in json.dumps(recent, ensure_ascii=False)


def test_recent_archives_returns_empty_for_missing_user(tmp_path) -> None:
    repo = SessionArchiveRepository(tmp_path / "session_archives")

    assert repo.recent_archives("missing", "current") == []


def test_relevant_archives_returns_only_matching_exchange_fragments(tmp_path) -> None:
    repo = SessionArchiveRepository(tmp_path / "session_archives")
    user_dir = tmp_path / "session_archives" / "u1"
    user_dir.mkdir(parents=True)
    archive = {
        "session_id": "previous",
        "ended_at": "2026-06-20T12:00:00+00:00",
        "turns": [
            {"role": "user", "content": "我今天吃了面条"},
            {"role": "assistant", "content": "听起来不错"},
            {"role": "user", "content": "周末想去天目山徒步"},
            {"role": "assistant", "content": "记得带水"},
            {"role": "user", "content": "回来以后喝咖啡"},
            {"role": "assistant", "content": "好呀"},
        ],
    }
    (user_dir / "previous.json").write_text(json.dumps(archive, ensure_ascii=False), encoding="utf-8")

    result = repo.relevant_archives("u1", "current", "上次说的天目山徒步", "continuity")

    assert len(result) == 1
    assert len(result[0]["turns"]) <= 4
    contents = [turn["content"] for turn in result[0]["turns"]]
    assert "周末想去天目山徒步" in contents
    assert "我今天吃了面条" not in contents
    assert "回来以后喝咖啡" not in contents


def test_continuity_fallback_uses_last_exchange_of_latest_archive(tmp_path) -> None:
    repo = SessionArchiveRepository(tmp_path / "session_archives")
    user_dir = tmp_path / "session_archives" / "u1"
    user_dir.mkdir(parents=True)
    archive = {
        "session_id": "previous",
        "ended_at": "2026-06-20T12:00:00+00:00",
        "turns": [
            {"role": "user", "content": "最早的话题"},
            {"role": "assistant", "content": "早期回复"},
            {"role": "user", "content": "最后的话题"},
            {"role": "assistant", "content": "最后回复"},
        ],
    }
    (user_dir / "previous.json").write_text(json.dumps(archive, ensure_ascii=False), encoding="utf-8")

    result = repo.relevant_archives("u1", "current", "继续刚才的话题", "continuity")

    assert [turn["content"] for turn in result[0]["turns"]] == ["最后的话题", "最后回复"]


def test_generic_greeting_does_not_recall_matching_archive_greeting(tmp_path) -> None:
    repo = SessionArchiveRepository(tmp_path / "session_archives")
    user_dir = tmp_path / "session_archives" / "u1"
    user_dir.mkdir(parents=True)
    archive = {
        "session_id": "previous",
        "ended_at": "2026-06-20T12:00:00+00:00",
        "turns": [
            {"role": "user", "content": "你好小景"},
            {"role": "assistant", "content": "你好呀。"},
        ],
    }
    (user_dir / "previous.json").write_text(json.dumps(archive, ensure_ascii=False), encoding="utf-8")

    assert repo.relevant_archives("u1", "current", "你好小景", "general") == []


def test_archive_retrieval_requires_more_than_common_single_character_overlap(tmp_path) -> None:
    repo = SessionArchiveRepository(tmp_path / "session_archives")
    user_dir = tmp_path / "session_archives" / "u1"
    user_dir.mkdir(parents=True)
    archive = {
        "session_id": "previous",
        "ended_at": "2026-06-20T12:00:00+00:00",
        "turns": [
            {"role": "user", "content": "我今天去图书馆复习"},
            {"role": "assistant", "content": "那你早点休息。"},
        ],
    }
    (user_dir / "previous.json").write_text(json.dumps(archive, ensure_ascii=False), encoding="utf-8")

    assert repo.relevant_archives("u1", "current", "我现在喜欢日本料理吗", "factual") == []


def test_short_distinctive_archive_query_can_match_exact_topic(tmp_path) -> None:
    repo = SessionArchiveRepository(tmp_path / "session_archives")
    user_dir = tmp_path / "session_archives" / "u1"
    user_dir.mkdir(parents=True)
    archive = {
        "session_id": "previous",
        "ended_at": "2026-06-20T12:00:00+00:00",
        "turns": [
            {"role": "user", "content": "我们一起准备过校园展览"},
            {"role": "assistant", "content": "我有点印象。"},
        ],
    }
    (user_dir / "previous.json").write_text(json.dumps(archive, ensure_ascii=False), encoding="utf-8")

    result = repo.relevant_archives("u1", "current", "校园展览", "factual")

    assert [archive["session_id"] for archive in result] == ["previous"]


def test_relevant_current_session_fragments_recalls_older_exchange(tmp_path) -> None:
    repo = SessionArchiveRepository(tmp_path / "archives", tmp_path / "drafts")
    for index in range(15):
        user_message = "面试安排在周五下午" if index == 1 else f"普通聊天第{index}轮"
        repo.append_exchange("u1", "s1", user_message, f"回复第{index}轮")

    result = repo.relevant_current_session_fragments(
        "u1",
        "s1",
        "面试安排改到什么时候了",
        "factual",
        exclude_recent_turns=24,
    )

    assert len(result) == 1
    assert result[0]["context_scope"] == "current_session"
    assert result[0]["session_id"] == "s1"
    assert result[0]["turns"][0]["content"] == "面试安排在周五下午"


def test_current_session_continuity_falls_back_to_nearest_older_exchange(tmp_path) -> None:
    repo = SessionArchiveRepository(tmp_path / "archives", tmp_path / "drafts")
    for index in range(15):
        repo.append_exchange("u1", "s1", f"第{index}轮问题", f"第{index}轮回答")

    result = repo.relevant_current_session_fragments(
        "u1",
        "s1",
        "继续刚才那个话题",
        "continuity",
        exclude_recent_turns=24,
    )

    assert result[0]["turns"][0]["content"] == "第2轮问题"
    assert result[0]["match_score"] == 0.25


def test_current_session_fragments_include_segments_recovered_after_restart(tmp_path) -> None:
    archives = tmp_path / "archives"
    drafts = tmp_path / "drafts"
    first = SessionArchiveRepository(archives, drafts)
    for index in range(13):
        message = "早期约定是周末看电影" if index == 0 else f"重启前第{index}轮"
        first.append_exchange("u1", "s1", message, f"重启前回复{index}")

    recovered = SessionArchiveRepository(archives, drafts)
    recovered.append_exchange("u1", "s1", "重启后继续聊天", "好呀")
    recovered.append_exchange("u1", "s1", "再聊一轮", "嗯嗯")

    result = recovered.relevant_current_session_fragments(
        "u1",
        "s1",
        "周末看电影的约定",
        "factual",
        exclude_recent_turns=24,
    )

    assert result[0]["turns"][0]["content"] == "早期约定是周末看电影"


def test_finalize_skips_frontend_transcript_without_user_message(tmp_path) -> None:
    repo = SessionArchiveRepository(tmp_path / "session_archives")

    result = repo.finalize(
        "u1",
        "only_opened",
        transcript=[
            {"role": "assistant", "content": "晚上好。"},
            {"role": "system", "content": "Live2D loaded"},
        ],
    )

    assert result == {
        "archived": False,
        "session_id": "only_opened",
        "message_count": 0,
        "archive_path": None,
    }
    assert not (tmp_path / "session_archives" / "u1" / "only_opened.json").exists()


def test_finalize_uses_beijing_end_time_for_archive_filename(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(
        "src.storage.relational.session_archive_repo._utc_now",
        lambda: "2026-06-17T07:30:22+00:00",
    )
    repo = SessionArchiveRepository(tmp_path / "session_archives")

    result = repo.finalize(
        "u1",
        "live2d_123",
        transcript=[
            {"role": "user", "content": "hello"},
            {"role": "assistant", "content": "hi"},
        ],
    )

    archive_path = result["archive_path"]
    assert result["archived"] is True
    assert archive_path is not None
    assert archive_path.endswith("20260617_153022.json")
    assert re.search(r"20260617_153022\.json$", archive_path)
    archive = json.loads((tmp_path / "session_archives" / "u1" / "20260617_153022.json").read_text(encoding="utf-8"))
    assert archive["session_id"] == "live2d_123"


def test_append_exchange_persists_complete_incremental_draft(tmp_path) -> None:
    repo = SessionArchiveRepository(tmp_path / "archives", tmp_path / "drafts")

    repo.append_exchange("u1", "s1", "第一问", "第一答")
    repo.append_exchange("u1", "s1", "第二问", "第二答")

    draft_path = tmp_path / "drafts" / "u1" / "s1.json"
    draft = json.loads(draft_path.read_text(encoding="utf-8"))
    assert draft["message_count"] == 4
    assert [turn["content"] for turn in draft["turns"]] == [
        "第一问",
        "第一答",
        "第二问",
        "第二答",
    ]


def test_append_exchange_deduplicates_retried_turn_id(tmp_path) -> None:
    repo = SessionArchiveRepository(tmp_path / "archives", tmp_path / "drafts")

    repo.append_exchange("u1", "s1", "第一问", "第一答", turn_id="turn-1")
    repo.append_exchange("u1", "s1", "重复第一问", "重复第一答", turn_id="turn-1")

    draft = json.loads((tmp_path / "drafts" / "u1" / "s1.json").read_text(encoding="utf-8"))
    assert draft["message_count"] == 2
    assert [turn["content"] for turn in draft["turns"]] == ["第一问", "第一答"]
    assert {turn["turn_id"] for turn in draft["turns"]} == {"turn-1"}
    assert repo.exchange_by_turn_id("u1", "s1", "turn-1") == {
        "user_message": "第一问",
        "assistant_reply": "第一答",
    }


def test_recovered_exchange_turn_id_prevents_retry_after_restart(tmp_path) -> None:
    archives = tmp_path / "archives"
    drafts = tmp_path / "drafts"
    first = SessionArchiveRepository(archives, drafts)
    first.append_exchange("u1", "s1", "断线前消息", "已完成回复", turn_id="turn-1")

    recovered = SessionArchiveRepository(archives, drafts)
    recovered.append_exchange("u1", "s1", "重试消息", "重复回复", turn_id="turn-1")

    assert not (drafts / "u1" / "s1.json").exists()
    archive = json.loads(next((archives / "u1").glob("*.json")).read_text(encoding="utf-8"))
    assert [turn["content"] for turn in archive["turns"]] == ["断线前消息", "已完成回复"]
    assert {turn["turn_id"] for turn in archive["turns"]} == {"turn-1"}
    assert recovered.exchange_by_turn_id("u1", "s1", "turn-1") == {
        "user_message": "断线前消息",
        "assistant_reply": "已完成回复",
    }


def test_draft_write_failure_rolls_back_in_memory_exchange(monkeypatch, tmp_path) -> None:
    repo = SessionArchiveRepository(tmp_path / "archives", tmp_path / "drafts")

    monkeypatch.setattr(archive_module, "atomic_write_text", lambda *_args, **_kwargs: (_ for _ in ()).throw(OSError("disk full")))
    with pytest.raises(OSError, match="disk full"):
        repo.append_exchange("u1", "s1", "不会保留", "不会保留")

    assert repo._turns == {}
    assert not (tmp_path / "drafts" / "u1" / "s1.json").exists()


def test_finalize_failure_keeps_draft_for_retry(monkeypatch, tmp_path) -> None:
    repo = SessionArchiveRepository(tmp_path / "archives", tmp_path / "drafts")
    repo.append_exchange("u1", "s1", "需要保留", "会保留")
    draft_path = tmp_path / "drafts" / "u1" / "s1.json"
    original_write = archive_module.atomic_write_text

    def fail_archive(path, content) -> None:
        if path.parent == tmp_path / "archives" / "u1":
            raise OSError("archive unavailable")
        original_write(path, content)

    monkeypatch.setattr(archive_module, "atomic_write_text", fail_archive)
    with pytest.raises(OSError, match="archive unavailable"):
        repo.finalize("u1", "s1")

    assert draft_path.exists()
    assert ("u1", "s1") in repo._turns

    monkeypatch.setattr(archive_module, "atomic_write_text", original_write)
    result = repo.finalize("u1", "s1")
    assert result["archived"] is True
    assert not draft_path.exists()


def test_new_repository_recovers_leftover_draft_to_archive(tmp_path) -> None:
    first = SessionArchiveRepository(tmp_path / "archives", tmp_path / "drafts")
    first.append_exchange("u1", "s1", "断线前消息", "断线前回复")

    SessionArchiveRepository(tmp_path / "archives", tmp_path / "drafts")

    archives = list((tmp_path / "archives" / "u1").glob("*.json"))
    assert len(archives) == 1
    recovered = json.loads(archives[0].read_text(encoding="utf-8"))
    assert recovered["reason"] == "recovered_after_restart"
    assert [turn["content"] for turn in recovered["turns"]] == ["断线前消息", "断线前回复"]
    assert not (tmp_path / "drafts" / "u1" / "s1.json").exists()


def test_malformed_draft_does_not_break_startup_or_get_deleted(tmp_path) -> None:
    draft_path = tmp_path / "drafts" / "u1" / "broken.json"
    draft_path.parent.mkdir(parents=True)
    draft_path.write_text("{", encoding="utf-8")

    SessionArchiveRepository(tmp_path / "archives", tmp_path / "drafts")

    assert draft_path.exists()
