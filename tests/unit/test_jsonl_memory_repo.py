from pathlib import Path

from src.core.memory.models import MemoryRecord
from src.storage.relational.jsonl_memory_repo import JsonlMemoryRepository


def test_jsonl_memory_repository_persists_records(tmp_path: Path) -> None:
    path = tmp_path / "memories.jsonl"
    repo = JsonlMemoryRepository(path)
    repo.add(
        MemoryRecord(
            memory_id="m1",
            user_id="u1",
            kind="preference",
            content="我喜欢先给结论的回答",
            score=0.8,
        )
    )

    reloaded = JsonlMemoryRepository(path)
    memories = reloaded.list_by_user("u1")

    assert len(memories) == 1
    assert memories[0].memory_id == "m1"
    assert memories[0].content == "我喜欢先给结论的回答"
    assert memories[0].expires_at is None
    assert memories[0].last_accessed_at is None


def test_jsonl_memory_repository_loads_utf8_bom_file(tmp_path: Path) -> None:
    path = tmp_path / "memories.jsonl"
    row = (
        '{"memory_id":"m1","user_id":"u1","kind":"preference",'
        '"content":"我喜欢咖啡","score":0.5}'
    )
    path.write_text(row + "\n", encoding="utf-8-sig")

    repo = JsonlMemoryRepository(path)

    assert repo.list_by_user("u1")[0].content == "我喜欢咖啡"


def test_jsonl_memory_repository_writes_utf8_chinese(tmp_path: Path) -> None:
    path = tmp_path / "memories.jsonl"
    repo = JsonlMemoryRepository(path)

    repo.add(
        MemoryRecord(
            memory_id="m1",
            user_id="u1",
            kind="preference",
            content="我不太能吃辣",
            evidence="我不太能吃辣",
            entities=["饮食", "辣"],
            tags=["user_preference", "diet"],
        )
    )

    text = path.read_text(encoding="utf-8")
    assert "我不太能吃辣" in text
    assert "????" not in text

    reloaded = JsonlMemoryRepository(path)
    memory = reloaded.list_by_user("u1")[0]
    assert memory.content == "我不太能吃辣"
    assert memory.entities == ["饮食", "辣"]


def test_jsonl_memory_repository_clears_user_records(tmp_path: Path) -> None:
    path = tmp_path / "memories.jsonl"
    repo = JsonlMemoryRepository(path)
    repo.add(
        MemoryRecord(
            memory_id="m1",
            user_id="u1",
            kind="preference",
            content="我喜欢轻音乐",
        )
    )
    repo.add(
        MemoryRecord(
            memory_id="m2",
            user_id="u2",
            kind="fact",
            content="我住在杭州",
        )
    )

    deleted_count = repo.clear_user("u1")
    reloaded = JsonlMemoryRepository(path)

    assert deleted_count == 1
    assert reloaded.list_by_user("u1") == []
    assert len(reloaded.list_by_user("u2")) == 1
