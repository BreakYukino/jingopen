import json

from src.services.review.dialogue_iteration_registry import (
    DialogueIterationRecord,
    append_dialogue_iteration_record,
    build_review_loop_status,
    classify_dialogue_iterations,
)


def test_classifies_processed_and_pending_archives(tmp_path) -> None:
    archive_root = tmp_path / "session_archives"
    user_dir = archive_root / "live2d_user"
    user_dir.mkdir(parents=True)
    _write_archive(user_dir / "s1.json", "live2d_user", "s1")
    _write_archive(user_dir / "s2.json", "live2d_user", "s2")
    registry_path = tmp_path / "dialogue_iterations.jsonl"
    append_dialogue_iteration_record(
        DialogueIterationRecord(
            user_id="live2d_user",
            session_id="s1",
            status="processed",
            archive_path=str(user_dir / "s1.json"),
            commit="abc1234",
        ),
        registry_path=registry_path,
    )

    result = classify_dialogue_iterations(archive_root, registry_path)

    assert [item["session_id"] for item in result["processed"]] == ["s1"]
    assert [item["session_id"] for item in result["pending"]] == ["s2"]
    assert result["stale_records"] == []


def test_no_change_confirmed_counts_as_processed(tmp_path) -> None:
    archive_root = tmp_path / "session_archives"
    user_dir = archive_root / "live2d_user"
    user_dir.mkdir(parents=True)
    _write_archive(user_dir / "s1.json", "live2d_user", "s1")
    registry_path = tmp_path / "dialogue_iterations.jsonl"
    append_dialogue_iteration_record(
        DialogueIterationRecord(
            user_id="live2d_user",
            session_id="s1",
            status="no_change_confirmed",
        ),
        registry_path=registry_path,
    )

    result = classify_dialogue_iterations(archive_root, registry_path)

    assert len(result["processed"]) == 1
    assert result["pending"] == []


def test_review_loop_marks_archive_without_iteration_as_pending(tmp_path) -> None:
    archive_root = tmp_path / "session_archives"
    user_dir = archive_root / "live2d_user"
    user_dir.mkdir(parents=True)
    _write_archive(user_dir / "s1.json", "live2d_user", "s1")

    result = build_review_loop_status(
        archive_root=archive_root,
        registry_path=tmp_path / "dialogue_iterations.jsonl",
        affinity_root=tmp_path / "affinity",
    )

    item = result["pending_dialogue_iteration"][0]
    assert item["session_id"] == "s1"
    assert item["dialogue_iteration"] == "unregistered"
    assert item["archive_name"] == "s1"
    assert item["archive_date"] == "20260618"
    assert item["ended_at_display"] == "2026-06-18 08:00:00"


def test_review_loop_merges_dialogue_iteration_and_affinity_events(tmp_path) -> None:
    archive_root = tmp_path / "session_archives"
    user_dir = archive_root / "live2d_user"
    user_dir.mkdir(parents=True)
    archive_path = user_dir / "s1.json"
    _write_archive(archive_path, "live2d_user", "s1")
    registry_path = tmp_path / "dialogue_iterations.jsonl"
    append_dialogue_iteration_record(
        DialogueIterationRecord(user_id="live2d_user", session_id="s1", status="processed"),
        registry_path=registry_path,
    )
    affinity_root = tmp_path / "affinity"
    affinity_root.mkdir()
    affinity_file = affinity_root / "live2d_user.events.jsonl"
    affinity_file.write_text(
        json.dumps({"user_id": "live2d_user", "session_id": "s1"}, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    result = build_review_loop_status(
        archive_root=archive_root,
        registry_path=registry_path,
        affinity_root=affinity_root,
    )

    item = result["completed"][0]
    assert item["dialogue_iteration"] == "processed"
    assert item["affinity_events"] == 1
    assert result["pending_dialogue_iteration"] == []


def test_review_loop_reports_stale_registry_as_anomaly(tmp_path) -> None:
    registry_path = tmp_path / "dialogue_iterations.jsonl"
    append_dialogue_iteration_record(
        DialogueIterationRecord(user_id="live2d_user", session_id="missing", status="processed"),
        registry_path=registry_path,
    )

    result = build_review_loop_status(
        archive_root=tmp_path / "session_archives",
        registry_path=registry_path,
        affinity_root=tmp_path / "affinity",
    )

    assert result["anomalies"][0]["session_id"] == "missing"


def _write_archive(path, user_id: str, session_id: str) -> None:
    path.write_text(
        json.dumps(
            {
                "user_id": user_id,
                "session_id": session_id,
                "ended_at": "2026-06-18T00:00:00+00:00",
                "message_count": 2,
                "turns": [],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
