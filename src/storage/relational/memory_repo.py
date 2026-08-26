from collections import defaultdict
from datetime import datetime, timezone

from src.core.memory.models import MemoryRecord


class MemoryRepository:
    """
    In-memory repository used by isolated service instances and tests.
    Swap with PostgreSQL implementation in later phases.
    """

    def __init__(self) -> None:
        self._by_user: dict[str, list[MemoryRecord]] = defaultdict(list)

    def list_by_user(self, user_id: str) -> list[MemoryRecord]:
        return list(self._by_user[user_id])

    def user_ids(self) -> list[str]:
        return list(self._by_user)

    def add(self, memory: MemoryRecord) -> None:
        self._by_user[memory.user_id].append(memory)

    def update(self, memory: MemoryRecord) -> None:
        items = self._by_user[memory.user_id]
        for idx, old in enumerate(items):
            if old.memory_id == memory.memory_id:
                items[idx] = memory
                return
        items.append(memory)

    def delete(self, user_id: str, memory_id: str) -> bool:
        items = self._by_user[user_id]
        before = len(items)
        self._by_user[user_id] = [m for m in items if m.memory_id != memory_id]
        return len(self._by_user[user_id]) < before

    def clear_user(self, user_id: str) -> int:
        count = len(self._by_user[user_id])
        self._by_user[user_id] = []
        return count

    def touch(self, user_id: str, memory_id: str) -> None:
        for memory in self._by_user[user_id]:
            if memory.memory_id == memory_id:
                memory.access_count += 1
                memory.last_accessed_at = datetime.now(timezone.utc)
                return
