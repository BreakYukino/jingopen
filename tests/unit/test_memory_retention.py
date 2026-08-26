from datetime import datetime, timedelta, timezone

from src.core.memory.models import MemoryRecord
from src.core.memory.retention import MemoryRetentionScorer, RetentionConfig


def test_retention_score_prefers_recent_important_memory() -> None:
    now = datetime(2026, 1, 31, tzinfo=timezone.utc)
    scorer = MemoryRetentionScorer(RetentionConfig(threshold=0.4))
    recent = MemoryRecord(
        memory_id="recent",
        user_id="u1",
        kind="preference",
        content="我喜欢简洁回答",
        importance=0.9,
        access_count=3,
        updated_at=now - timedelta(days=1),
    )
    stale = MemoryRecord(
        memory_id="stale",
        user_id="u1",
        kind="event",
        content="临时闲聊",
        importance=0.1,
        access_count=0,
        updated_at=now - timedelta(days=120),
    )

    assert scorer.score(recent, now) > scorer.score(stale, now)
    assert scorer.forgetting_candidates([recent, stale], now) == [stale]


def test_emotion_memory_gets_retention_boost() -> None:
    now = datetime(2026, 1, 31, tzinfo=timezone.utc)
    scorer = MemoryRetentionScorer()
    emotion = MemoryRecord(
        memory_id="emotion",
        user_id="u1",
        kind="emotion",
        content="雨天容易低落",
        updated_at=now - timedelta(days=45),
    )
    event = MemoryRecord(
        memory_id="event",
        user_id="u1",
        kind="event",
        content="一次普通闲聊",
        updated_at=now - timedelta(days=45),
    )

    assert scorer.score(emotion, now) > scorer.score(event, now)
