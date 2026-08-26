import math
from dataclasses import dataclass
from datetime import datetime, timezone

from src.core.memory.models import MemoryRecord


@dataclass(frozen=True)
class RetentionConfig:
    recency_weight: float = 0.35
    frequency_weight: float = 0.25
    importance_weight: float = 0.25
    emotion_weight: float = 0.15
    half_life_days: float = 30.0
    threshold: float = 0.35


class MemoryRetentionScorer:
    def __init__(self, config: RetentionConfig | None = None) -> None:
        self.config = config or RetentionConfig()

    def score(self, memory: MemoryRecord, now: datetime | None = None) -> float:
        current = now or datetime.now(timezone.utc)
        recency = self._recency(memory, current)
        frequency = min(math.log1p(memory.access_count) / math.log1p(10), 1.0)
        importance = self._clip(memory.importance)
        emotion = 1.0 if memory.emotion or memory.kind == "emotion" else 0.0
        value = (
            self.config.recency_weight * recency
            + self.config.frequency_weight * frequency
            + self.config.importance_weight * importance
            + self.config.emotion_weight * emotion
        )
        return round(self._clip(value), 4)

    def forgetting_candidates(
        self,
        memories: list[MemoryRecord],
        now: datetime | None = None,
        threshold: float | None = None,
    ) -> list[MemoryRecord]:
        cutoff = self.config.threshold if threshold is None else threshold
        return [memory for memory in memories if self.score(memory, now) < cutoff]

    def _recency(self, memory: MemoryRecord, now: datetime) -> float:
        age_days = max((now - memory.updated_at).total_seconds() / 86400, 0.0)
        return math.exp(-age_days / self.config.half_life_days)

    @staticmethod
    def _clip(value: float) -> float:
        return max(0.0, min(1.0, value))
