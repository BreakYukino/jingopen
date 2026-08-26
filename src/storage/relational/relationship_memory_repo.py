import json
from collections import defaultdict
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from threading import RLock

from src.core.relationship_memory.models import (
    RelationshipMemoryRecord,
    relationship_memory_from_dict,
    relationship_memory_to_dict,
)
from src.storage.atomic import atomic_write_text


class RelationshipMemoryRepository:
    def __init__(self, path: Path | str = "data/processed/relationship_memories.jsonl") -> None:
        self.path = Path(path)
        self._by_user: dict[str, list[RelationshipMemoryRecord]] = defaultdict(list)
        self._lock = RLock()
        self._load()

    def list_by_user(self, user_id: str) -> list[RelationshipMemoryRecord]:
        with self._lock:
            return deepcopy(self._by_user[user_id])

    def user_ids(self) -> list[str]:
        with self._lock:
            return list(self._by_user)

    def reload(self) -> None:
        with self._lock:
            self._by_user = defaultdict(list)
            self._load()

    def add(self, memory: RelationshipMemoryRecord) -> None:
        with self._lock:
            self._by_user[memory.user_id].append(memory)
            try:
                self._flush()
            except BaseException:
                self._by_user[memory.user_id].pop()
                raise

    def update(self, memory: RelationshipMemoryRecord) -> None:
        with self._lock:
            items = self._by_user[memory.user_id]
            for idx, old in enumerate(items):
                if old.memory_id == memory.memory_id:
                    items[idx] = memory
                    try:
                        self._flush()
                    except BaseException:
                        items[idx] = old
                        raise
                    return
            items.append(memory)
            try:
                self._flush()
            except BaseException:
                items.pop()
                raise

    def delete(self, user_id: str, memory_id: str) -> bool:
        with self._lock:
            items = self._by_user[user_id]
            before = len(items)
            self._by_user[user_id] = [m for m in items if m.memory_id != memory_id]
            deleted = len(self._by_user[user_id]) < before
            if deleted:
                try:
                    self._flush()
                except BaseException:
                    self._by_user[user_id] = items
                    raise
            return deleted

    def clear_user(self, user_id: str) -> int:
        with self._lock:
            count = len(self._by_user[user_id])
            previous = self._by_user[user_id]
            self._by_user[user_id] = []
            if count:
                try:
                    self._flush()
                except BaseException:
                    self._by_user[user_id] = previous
                    raise
            return count

    def touch(self, user_id: str, memory_id: str) -> None:
        with self._lock:
            for memory in self._by_user[user_id]:
                if memory.memory_id == memory_id:
                    previous_count = memory.mention_count
                    previous_accessed_at = memory.last_accessed_at
                    memory.mention_count += 1
                    memory.last_accessed_at = datetime.now(timezone.utc)
                    try:
                        self._flush()
                    except BaseException:
                        memory.mention_count = previous_count
                        memory.last_accessed_at = previous_accessed_at
                        raise
                    return

    def _load(self) -> None:
        if not self.path.exists():
            return
        for line in self.path.read_text(encoding="utf-8-sig").splitlines():
            if not line.strip():
                continue
            memory = relationship_memory_from_dict(json.loads(line))
            self._by_user[memory.user_id].append(memory)

    def _flush(self) -> None:
        rows = []
        for memories in self._by_user.values():
            rows.extend(json.dumps(relationship_memory_to_dict(memory), ensure_ascii=False) for memory in memories)
        atomic_write_text(self.path, "\n".join(rows) + ("\n" if rows else ""))
