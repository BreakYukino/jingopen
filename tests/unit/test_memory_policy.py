from src.core.memory.models import MemoryRecord
from src.core.memory.policy import MemoryPolicyEngine


def test_add_for_new_memory() -> None:
    engine = MemoryPolicyEngine()
    candidate = MemoryRecord(
        memory_id="m1",
        user_id="u1",
        kind="fact",
        content="我是产品经理",
        score=0.5,
    )
    decision = engine.decide(candidate, existing=[])
    assert decision.action == "add"


def test_none_for_duplicate_memory() -> None:
    engine = MemoryPolicyEngine()
    existing = [MemoryRecord(memory_id="m1", user_id="u1", kind="fact", content="我是产品经理", score=0.5)]
    candidate = MemoryRecord(memory_id="m2", user_id="u1", kind="fact", content="我是产品经理", score=0.5)
    decision = engine.decide(candidate, existing=existing)
    assert decision.action == "none"


def test_delete_on_simple_preference_conflict() -> None:
    engine = MemoryPolicyEngine()
    existing = [MemoryRecord(memory_id="m1", user_id="u1", kind="preference", content="我喜欢咖啡", score=0.6)]
    candidate = MemoryRecord(memory_id="m2", user_id="u1", kind="preference", content="我不喜欢咖啡", score=0.5)
    decision = engine.decide(candidate, existing=existing)
    assert decision.action == "delete"
    assert decision.memory is not None
    assert decision.memory.memory_id == "m1"
