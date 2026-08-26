import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from src.core.memory.models import MemoryRecord
from src.core.relationship_memory.models import RelationshipMemoryRecord
from src.services.review.archive_review_models import ArchiveReviewCase
from src.storage import atomic
from src.storage.relational.archive_review_case_repo import ArchiveReviewCaseRepository
from src.storage.relational.jsonl_memory_repo import JsonlMemoryRepository
from src.storage.relational.relationship_memory_repo import RelationshipMemoryRepository
from src.storage.relational.session_archive_repo import SessionArchiveRepository


def _memory(index: int) -> MemoryRecord:
    return MemoryRecord(
        memory_id=f"m{index}",
        user_id="u1",
        kind="fact",
        content=f"memory {index}",
    )


def test_atomic_write_preserves_previous_file_when_replace_fails(monkeypatch, tmp_path: Path) -> None:
    path = tmp_path / "state.json"
    path.write_text("old", encoding="utf-8")

    def fail_replace(_source, _target) -> None:
        raise OSError("replace failed")

    monkeypatch.setattr(atomic.os, "replace", fail_replace)

    with pytest.raises(OSError, match="replace failed"):
        atomic.atomic_write_text(path, "new")

    assert path.read_text(encoding="utf-8") == "old"
    assert list(tmp_path.glob(".state.json.*.tmp")) == []


def test_memory_repository_rolls_back_memory_when_flush_fails(monkeypatch, tmp_path: Path) -> None:
    path = tmp_path / "memories.jsonl"
    repo = JsonlMemoryRepository(path)
    repo.add(_memory(1))
    original = path.read_text(encoding="utf-8")

    def fail_write(_path, _content) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(
        "src.storage.relational.jsonl_memory_repo.atomic_write_text",
        fail_write,
    )

    with pytest.raises(OSError, match="disk full"):
        repo.add(_memory(2))

    assert [item.memory_id for item in repo.list_by_user("u1")] == ["m1"]
    assert path.read_text(encoding="utf-8") == original


def test_memory_repository_rolls_back_update_when_flush_fails(monkeypatch, tmp_path: Path) -> None:
    path = tmp_path / "memories.jsonl"
    repo = JsonlMemoryRepository(path)
    repo.add(_memory(1))
    changed = repo.list_by_user("u1")[0]
    changed.content = "changed"

    def fail_write(_path, _content) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(
        "src.storage.relational.jsonl_memory_repo.atomic_write_text",
        fail_write,
    )
    with pytest.raises(OSError, match="disk full"):
        repo.update(changed)

    assert repo.list_by_user("u1")[0].content == "memory 1"
    assert JsonlMemoryRepository(path).list_by_user("u1")[0].content == "memory 1"


def test_memory_repository_serializes_concurrent_writes(tmp_path: Path) -> None:
    path = tmp_path / "memories.jsonl"
    repo = JsonlMemoryRepository(path)

    with ThreadPoolExecutor(max_workers=8) as executor:
        list(executor.map(repo.add, [_memory(index) for index in range(40)]))

    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    assert len(rows) == 40
    assert {row["memory_id"] for row in rows} == {f"m{index}" for index in range(40)}


def test_memory_repository_mutations_persist(tmp_path: Path) -> None:
    path = tmp_path / "memories.jsonl"
    repo = JsonlMemoryRepository(path)
    repo.add(_memory(1))
    replacement = _memory(1)
    replacement.content = "updated"

    repo.update(replacement)
    repo.touch("u1", "m1")
    repo.update(_memory(2))

    reloaded = JsonlMemoryRepository(path)
    assert reloaded.list_by_user("u1")[0].content == "updated"
    assert reloaded.list_by_user("u1")[0].access_count == 1
    assert repo.delete("u1", "missing") is False
    assert repo.delete("u1", "m1") is True
    assert repo.clear_user("u1") == 1
    assert JsonlMemoryRepository(path).list_by_user("u1") == []


def test_relationship_repository_serializes_concurrent_writes(tmp_path: Path) -> None:
    path = tmp_path / "relationship.jsonl"
    repo = RelationshipMemoryRepository(path)
    memories = [
        RelationshipMemoryRecord(
            memory_id=f"r{index}",
            user_id="u1",
            kind="shared_experience",
            content=f"experience {index}",
        )
        for index in range(30)
    ]

    with ThreadPoolExecutor(max_workers=8) as executor:
        list(executor.map(repo.add, memories))

    reloaded = RelationshipMemoryRepository(path)
    assert len(reloaded.list_by_user("u1")) == 30
    reloaded.touch("u1", "r0")
    assert reloaded.list_by_user("u1")[0].mention_count == 1
    assert reloaded.delete("u1", "r1") is True
    assert reloaded.clear_user("u1") == 29


def test_archive_review_case_repository_round_trips_atomically(tmp_path: Path) -> None:
    repo = ArchiveReviewCaseRepository(tmp_path / "cases")
    case = ArchiveReviewCase(
        case_id="u1:s1",
        user_id="u1",
        session_id="s1",
        archive_path="archive.json",
        archive_hash="abc",
        status="analyzed",
        summary="summary",
        model="model",
    )

    assert repo.get("u1", "missing") is None
    repo.save(case)

    assert repo.get("u1", "s1") == case


def test_failed_archive_write_keeps_backend_turns_for_retry(monkeypatch, tmp_path: Path) -> None:
    repo = SessionArchiveRepository(tmp_path / "archives")
    repo.append_exchange("u1", "s1", "hello", "hi")

    def fail_write(_path, _content) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(
        "src.storage.relational.session_archive_repo.atomic_write_text",
        fail_write,
    )
    with pytest.raises(OSError, match="disk full"):
        repo.finalize("u1", "s1")

    monkeypatch.undo()
    result = repo.finalize("u1", "s1")

    assert result["archived"] is True
    assert result["message_count"] == 2
