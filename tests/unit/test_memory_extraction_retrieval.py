from src.core.memory.extractor import MemoryExtractor
from src.core.memory.models import MemoryRecord
from src.core.retrieval.hybrid import HybridRetriever


def test_extractor_ignores_relationship_probe_as_preference() -> None:
    extractor = MemoryExtractor()

    assert extractor.extract("u1", "你是不是喜欢我") is None
    assert extractor.extract("u1", "你都没说喜欢我") is None
    assert extractor.extract("u1", "我喜不喜欢日本料理") is None


def test_extractor_keeps_user_diet_preference() -> None:
    extractor = MemoryExtractor()

    memory = extractor.extract("u1", "我不太能吃辣")

    assert memory is not None
    assert memory.kind == "preference"
    assert memory.content == "我不太能吃辣"


def test_extractor_ignores_chat_repair_as_fact() -> None:
    extractor = MemoryExtractor()

    assert extractor.extract("u1", "不是你问我是不是确认一下") is None
    assert extractor.extract("u1", "只是确认一下") is None


def test_retriever_runs_for_generic_chat() -> None:
    retriever = HybridRetriever()
    memories = [
        MemoryRecord("m1", "u1", "event", "用户和小景见面时说你好小景"),
        MemoryRecord("m2", "u1", "preference", "我现在不喜欢日本料理了"),
    ]

    result = retriever.retrieve("你好小景", memories)

    assert result
    assert result[0].memory_id == "m1"


def test_retriever_keeps_specific_preference_lookup() -> None:
    retriever = HybridRetriever()
    memories = [
        MemoryRecord("m1", "u1", "preference", "我现在不喜欢日本料理了"),
        MemoryRecord("m2", "u1", "preference", "我喜欢咖啡"),
    ]

    result = retriever.retrieve("我还喜欢日本料理吗", memories)

    assert result
    assert result[0].content == "我现在不喜欢日本料理了"
