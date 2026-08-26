import sys
from types import ModuleType

import pytest

from src.core.retrieval.embeddings import (
    DEFAULT_CHINESE_EMBEDDING_MODEL,
    FastEmbedChineseEncoder,
    disabled_embedding_status,
    embedding_encoder_from_env,
)


def test_embedding_encoder_environment_configuration(monkeypatch, tmp_path) -> None:
    monkeypatch.delenv("AIMEMORY_EMBEDDING_ENABLED", raising=False)
    assert embedding_encoder_from_env() is None
    assert disabled_embedding_status() == {
        "enabled": False,
        "provider": None,
        "model": None,
        "ready": False,
        "error": None,
    }

    monkeypatch.setenv("AIMEMORY_EMBEDDING_ENABLED", "YES")
    monkeypatch.setenv("AIMEMORY_EMBEDDING_MODEL", "custom-zh")
    monkeypatch.setenv("AIMEMORY_EMBEDDING_CACHE_DIR", str(tmp_path))
    encoder = embedding_encoder_from_env()
    assert isinstance(encoder, FastEmbedChineseEncoder)
    assert encoder.model_name == "custom-zh"
    assert encoder.cache_dir == tmp_path

    monkeypatch.delenv("AIMEMORY_EMBEDDING_MODEL")
    monkeypatch.delenv("AIMEMORY_EMBEDDING_CACHE_DIR")
    assert embedding_encoder_from_env().model_name == DEFAULT_CHINESE_EMBEDDING_MODEL


def test_embedding_encoder_initializes_once_and_converts_vectors(monkeypatch, tmp_path) -> None:
    created = []
    module = ModuleType("fastembed")

    class FakeTextEmbedding:
        def __init__(self, **kwargs):
            created.append(kwargs)

        def embed(self, texts):
            return ((index, index + 0.5) for index, _text in enumerate(texts))

    module.TextEmbedding = FakeTextEmbedding
    monkeypatch.setitem(sys.modules, "fastembed", module)
    encoder = FastEmbedChineseEncoder(cache_dir=tmp_path / "cache")

    assert encoder.encode([]) == []
    assert encoder.status()["ready"] is False
    assert encoder.encode(["你好", "记忆"]) == [[0.0, 0.5], [1.0, 1.5]]
    assert encoder.encode(["再次调用"]) == [[0.0, 0.5]]
    assert len(created) == 1
    assert created[0]["model_name"] == DEFAULT_CHINESE_EMBEDDING_MODEL
    assert encoder.status()["ready"] is True


def test_embedding_encoder_caches_initialization_and_inference_errors(monkeypatch, tmp_path) -> None:
    module = ModuleType("fastembed")

    class BrokenTextEmbedding:
        def __init__(self, **_kwargs):
            raise OSError("model missing")

    module.TextEmbedding = BrokenTextEmbedding
    monkeypatch.setitem(sys.modules, "fastembed", module)
    encoder = FastEmbedChineseEncoder(cache_dir=tmp_path)
    with pytest.raises(RuntimeError, match="initialization failed: model missing"):
        encoder.encode(["文本"])
    with pytest.raises(RuntimeError, match="model missing"):
        encoder.encode(["重试"])
    assert encoder.status()["error"] == "model missing"

    class BrokenModel:
        def embed(self, _texts):
            raise ValueError("inference failed")

    inference_encoder = FastEmbedChineseEncoder()
    inference_encoder._model = BrokenModel()
    with pytest.raises(RuntimeError, match="inference failed"):
        inference_encoder.encode(["文本"])
    status = inference_encoder.status()
    assert status["ready"] is False
    assert status["error"] == "inference failed"
