from src.core.affinity.models import RelationshipState
from src.core.relationship_memory.engine import RelationshipMemoryEngine
from src.core.relationship_memory.models import RelationshipMemoryRecord
from src.storage.relational.relationship_memory_repo import RelationshipMemoryRepository


def test_same_tired_query_reranks_by_relationship_stage() -> None:
    engine = RelationshipMemoryEngine()
    memories = [
        RelationshipMemoryRecord(
            memory_id="boundary",
            user_id="u1",
            kind="reflection",
            content="刚认识阶段，用户说累时不要假装很懂他，先低侵入地接住。",
            importance_base=0.82,
            emotion_before="疲惫",
            emotion_after="被尊重",
            emotion_intensity=0.65,
            relationship_stage="new",
            tags=["累", "边界", "低侵入"],
        ),
        RelationshipMemoryRecord(
            memory_id="close_comfort",
            user_id="u1",
            kind="shared_experience",
            content="用户复习到很累时，小景曾陪他聊了一会儿，后来用户说这样会安心。",
            importance_base=0.88,
            emotion_before="疲惫",
            emotion_after="安心",
            emotion_intensity=0.85,
            mention_count=3,
            relationship_stage="close",
            chain_ids=["comfort_chain"],
            tags=["累", "陪伴", "安心"],
        ),
    ]

    new_top = engine.rerank("今天有点累", memories, RelationshipState("u1", affinity=20), top_k=1)[0]
    close_top = engine.rerank("今天有点累", memories, RelationshipState("u1", affinity=70), top_k=1)[0]

    assert new_top.memory_id == "boundary"
    assert close_top.memory_id == "close_comfort"


def test_intimate_first_date_query_prefers_shared_experience() -> None:
    engine = RelationshipMemoryEngine()
    memories = [
        RelationshipMemoryRecord(
            memory_id="first_date",
            user_id="u1",
            kind="shared_experience",
            content="第一次约会时，用户和小景在路口见面后一起买奶茶，这是关系里的重要共同经历。",
            importance_base=0.92,
            emotion_before="紧张",
            emotion_after="亲近",
            emotion_intensity=0.9,
            mention_count=4,
            relationship_stage="close",
            chain_ids=["first_date_chain"],
            tags=["约会", "第一次", "奶茶", "共同经历"],
        ),
        RelationshipMemoryRecord(
            memory_id="date_fact",
            user_id="u1",
            kind="fact",
            content="用户曾经提到过约会。",
            importance_base=0.45,
            emotion_intensity=0.1,
            relationship_stage="familiar",
            tags=["约会"],
        ),
    ]

    top = engine.rerank(
        "你还记不记得我第一次和你出来约会的时候",
        memories,
        RelationshipState("u1", affinity=92, trust=88, stability=84),
        top_k=1,
    )[0]

    assert top.memory_id == "first_date"
    assert top.kind == "shared_experience"


def test_relationship_memory_repository_roundtrip(tmp_path) -> None:
    path = tmp_path / "relationship_memories.jsonl"
    repo = RelationshipMemoryRepository(path)
    repo.add(
        RelationshipMemoryRecord(
            memory_id="reflection_1",
            user_id="u1",
            kind="reflection",
            content="用户难过时，先接住情绪，不要长篇说教。",
            emotion_before="难过",
            emotion_after="稳定",
            emotion_intensity=0.8,
            relationship_stage="close",
            trust=70,
            stability=65,
            chain_ids=["comfort_chain"],
            tags=["难过", "安慰"],
        )
    )

    loaded = RelationshipMemoryRepository(path).list_by_user("u1")

    assert len(loaded) == 1
    assert loaded[0].kind == "reflection"
    assert loaded[0].emotion_before == "难过"
    assert loaded[0].emotion_after == "稳定"
    assert loaded[0].relationship_stage == "close"
    assert loaded[0].trust == 70
    assert loaded[0].stability == 65
    assert loaded[0].chain_ids == ["comfort_chain"]
