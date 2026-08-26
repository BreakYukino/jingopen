from datetime import datetime, timedelta, timezone

from src.core.affinity.models import RelationshipState
from src.core.memory.models import MemoryRecord
from src.core.relationship_memory.models import RelationshipMemoryRecord
from src.core.retrieval.hybrid import HybridRetriever, QueryAnalyzer
from src.core.retrieval.pipeline import MemoryRetrievalPipeline


class FakeEmbeddingEncoder:
    model_name = "fake-chinese-embedding"

    def __init__(self, vectors: dict[str, list[float]]) -> None:
        self.vectors = vectors
        self.calls: list[list[str]] = []

    def encode(self, texts: list[str]) -> list[list[float]]:
        self.calls.append(texts)
        return [self.vectors[text] for text in texts]

    def status(self) -> dict[str, object]:
        return {"enabled": True, "model": self.model_name, "ready": True, "error": None}


class FailingEmbeddingEncoder:
    model_name = "failing-embedding"

    def encode(self, texts: list[str]) -> list[list[float]]:
        raise RuntimeError("model unavailable")

    def status(self) -> dict[str, object]:
        return {"enabled": True, "model": self.model_name, "ready": False, "error": "model unavailable"}


def test_query_analyzer_retrieves_for_generic_chat() -> None:
    analyzer = QueryAnalyzer()

    result = analyzer.analyze("你好小景")

    assert result.needs_memory is True
    assert result.intent == "general"
    assert result.reason == "always_retrieve"


def test_hybrid_retriever_fuses_routes_without_duplicate_memories() -> None:
    memories = [
        MemoryRecord("coffee", "u1", "preference", "用户喜欢手冲咖啡", tags=["咖啡"]),
        MemoryRecord("hiking", "u1", "preference", "用户周末喜欢徒步", tags=["户外"]),
    ]
    candidates = HybridRetriever().retrieve_scored("我喜欢什么咖啡", memories, top_k=10)

    assert candidates[0].memory.memory_id == "coffee"
    assert candidates[0].rrf_score > 0
    assert candidates[0].route_scores["bm25_char"] > 0
    assert candidates[0].route_scores["tfidf"] > 0
    assert len({item.memory.memory_id for item in candidates}) == len(candidates)


def test_hybrid_retriever_can_recall_chinese_semantic_match_from_embedding() -> None:
    memories = [
        MemoryRecord("coffee", "u1", "preference", "用户喜欢手冲咖啡"),
        MemoryRecord("hiking", "u1", "preference", "用户周末喜欢徒步"),
    ]
    encoder = FakeEmbeddingEncoder(
        {
            "用户喜欢手冲咖啡": [1.0, 0.0],
            "用户周末喜欢徒步": [0.0, 1.0],
            "我想喝点提神的饮品": [1.0, 0.0],
        }
    )
    retriever = HybridRetriever(embedding_encoder=encoder)

    candidates = retriever.retrieve_scored("我想喝点提神的饮品", memories)
    retriever.retrieve_scored("我想喝点提神的饮品", memories)

    assert candidates[0].memory.memory_id == "coffee"
    assert candidates[0].route_scores["embedding"] == 1.0
    document_calls = [call for call in encoder.calls if len(call) == 2]
    assert len(document_calls) == 1


def test_hybrid_retriever_falls_back_to_lexical_routes_when_embedding_fails() -> None:
    memories = [
        MemoryRecord("coffee", "u1", "preference", "用户喜欢手冲咖啡", tags=["咖啡"]),
        MemoryRecord("hiking", "u1", "preference", "用户周末喜欢徒步", tags=["户外"]),
    ]
    retriever = HybridRetriever(embedding_encoder=FailingEmbeddingEncoder())

    candidates = retriever.retrieve_scored("我喜欢什么咖啡", memories)

    assert candidates[0].memory.memory_id == "coffee"
    assert "embedding" not in candidates[0].route_scores


def test_pipeline_can_return_no_memory_for_unrelated_specific_query() -> None:
    pipeline = MemoryRetrievalPipeline()
    result = pipeline.retrieve(
        "量子计算机如何纠错",
        [MemoryRecord("coffee", "u1", "preference", "用户喜欢手冲咖啡")],
        [],
        RelationshipState("u1", affinity=50),
    )

    assert result.memories == []
    assert result.trace.selected_memory_ids == []


def test_pipeline_does_not_treat_single_chinese_metadata_character_as_match() -> None:
    result = MemoryRetrievalPipeline().retrieve(
        "我现在还喜欢日本料理吗",
        [
            MemoryRecord(
                "japanese",
                "u1",
                "preference",
                "我现在不喜欢日本料理了",
                entities=["日本料理"],
            )
        ],
        [
            RelationshipMemoryRecord(
                "unrelated_reflection",
                "u1",
                "reflection",
                "用户累的时候不要让他过度逼迫自己",
                relationship_stage="familiar",
                tags=["自我压力"],
            )
        ],
        RelationshipState("u1", affinity=45),
    )

    assert result.trace.selected_memory_ids == ["japanese"]


def test_pipeline_filters_inactive_expired_superseded_and_stage_out_of_bounds() -> None:
    now = datetime.now(timezone.utc)
    ordinary = [
        MemoryRecord("inactive", "u1", "fact", "用户喜欢咖啡", status="deleted"),
        MemoryRecord("expired", "u1", "fact", "用户喜欢咖啡", expires_at=now - timedelta(days=1)),
        MemoryRecord("old", "u1", "preference", "用户以前喜欢速溶咖啡"),
        MemoryRecord("new", "u1", "preference", "用户现在喜欢手冲咖啡", supersedes="old"),
        MemoryRecord(
            "future_shared",
            "u1",
            "event",
            "一起喝咖啡的亲密纪念日",
            tags=["shared_experience", "relationship_stage:close"],
        ),
    ]
    relationship = [
        RelationshipMemoryRecord(
            "future_milestone",
            "u1",
            "milestone",
            "一起喝咖啡的亲密纪念日",
            relationship_stage="close",
        )
    ]

    result = MemoryRetrievalPipeline().retrieve(
        "我现在喜欢什么咖啡",
        ordinary,
        relationship,
        RelationshipState("u1", affinity=20),
    )

    assert [memory.memory_id for memory in result.memories] == ["new"]
    reasons = {item.memory_id: item.reason for item in result.trace.filtered}
    assert reasons["inactive"] == "status_deleted"
    assert reasons["expired"] == "expired"
    assert reasons["old"] == "superseded"
    assert reasons["future_shared"] == "relationship_stage_out_of_bounds"
    assert reasons["future_milestone"] == "relationship_stage_out_of_bounds"


def test_pipeline_applies_reflection_and_dynamic_top_k_quotas() -> None:
    relationship = [
        RelationshipMemoryRecord(
            f"reflection_{index}",
            "u1",
            "reflection",
            f"用户累的时候先接住情绪，回应策略{index}",
            relationship_stage="familiar",
            tags=["累", "情绪"],
        )
        for index in range(3)
    ]
    relationship.extend(
        RelationshipMemoryRecord(
            f"emotion_{index}",
            "u1",
            "emotion",
            f"用户复习很累，压力情绪记录{index}",
            relationship_stage="familiar",
            tags=["累", "压力"],
        )
        for index in range(4)
    )
    relationship.extend(
        RelationshipMemoryRecord(
            f"fact_{index}",
            "u1",
            "fact",
            f"用户复习压力很大，事实记录{index}",
            relationship_stage="familiar",
            tags=["复习", "压力"],
        )
        for index in range(2)
    )

    result = MemoryRetrievalPipeline().retrieve(
        "今天复习很累压力很大",
        [],
        relationship,
        RelationshipState("u1", affinity=45),
    )

    assert len(result.memories) == 3
    assert sum(memory.kind == "reflection" for memory in result.memories) <= 1
    assert any(item.reason == "kind_quota" for item in result.trace.filtered)
    assert any(item.reason == "dynamic_top_k" for item in result.trace.filtered)


def test_pipeline_expands_one_hop_relationship_chain() -> None:
    relationship = [
        RelationshipMemoryRecord(
            "date",
            "u1",
            "shared_experience",
            "第一次约会时一起买了奶茶",
            relationship_stage="close",
            chain_ids=["first_date"],
            tags=["约会", "奶茶"],
        ),
        RelationshipMemoryRecord(
            "crossing",
            "u1",
            "shared_experience",
            "后来在路口过马路时两个人都有点紧张",
            relationship_stage="close",
            chain_ids=["first_date"],
        ),
        RelationshipMemoryRecord(
            "unrelated",
            "u1",
            "event",
            "一次完全无关的考试记录",
            relationship_stage="close",
            chain_ids=["exam"],
        ),
    ]

    result = MemoryRetrievalPipeline().retrieve(
        "你还记得第一次约会买奶茶吗",
        [],
        relationship,
        RelationshipState("u1", affinity=70),
    )

    assert "date" in result.trace.selected_memory_ids
    assert "crossing" in result.trace.selected_memory_ids
    crossing_trace = next(item for item in result.trace.candidates if item.memory_id == "crossing")
    assert crossing_trace.route_scores["chain_expansion"] == 1.0
    assert "unrelated" not in result.trace.selected_memory_ids
