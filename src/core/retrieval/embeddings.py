from __future__ import annotations

import os
from pathlib import Path
from threading import Lock
from typing import Protocol

DEFAULT_CHINESE_EMBEDDING_MODEL = "BAAI/bge-small-zh-v1.5"


class EmbeddingEncoder(Protocol):
    model_name: str

    def encode(self, texts: list[str]) -> list[list[float]]:
        ...

    def status(self) -> dict[str, object]:
        ...


class FastEmbedChineseEncoder:
    def __init__(
        self,
        model_name: str = DEFAULT_CHINESE_EMBEDDING_MODEL,
        cache_dir: Path | str = "data/models/fastembed",
    ) -> None:
        self.model_name = model_name
        self.cache_dir = Path(cache_dir)
        self._model: object | None = None
        self._error: str | None = None
        self._lock = Lock()

    def encode(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        model = self._ensure_model()
        try:
            return [list(map(float, vector)) for vector in model.embed(texts)]  # type: ignore[attr-defined]
        except Exception as exc:
            self._error = str(exc)
            raise RuntimeError(f"Chinese embedding inference failed: {exc}") from exc

    def status(self) -> dict[str, object]:
        return {
            "enabled": True,
            "provider": "fastembed",
            "model": self.model_name,
            "ready": self._model is not None and self._error is None,
            "error": self._error,
        }

    def _ensure_model(self) -> object:
        if self._error is not None:
            raise RuntimeError(self._error)
        if self._model is not None:
            return self._model
        with self._lock:
            if self._model is not None:
                return self._model
            if self._error is not None:
                raise RuntimeError(self._error)
            try:
                from fastembed import TextEmbedding

                self.cache_dir.mkdir(parents=True, exist_ok=True)
                self._model = TextEmbedding(
                    model_name=self.model_name,
                    cache_dir=str(self.cache_dir),
                )
            except Exception as exc:
                self._error = str(exc)
                raise RuntimeError(f"Chinese embedding initialization failed: {exc}") from exc
        return self._model


def embedding_encoder_from_env() -> EmbeddingEncoder | None:
    if not _as_bool(os.getenv("AIMEMORY_EMBEDDING_ENABLED")):
        return None
    model_name = os.getenv("AIMEMORY_EMBEDDING_MODEL", "").strip()
    cache_dir = os.getenv("AIMEMORY_EMBEDDING_CACHE_DIR", "").strip()
    return FastEmbedChineseEncoder(
        model_name=model_name or DEFAULT_CHINESE_EMBEDDING_MODEL,
        cache_dir=cache_dir or "data/models/fastembed",
    )


def disabled_embedding_status() -> dict[str, object]:
    return {
        "enabled": False,
        "provider": None,
        "model": None,
        "ready": False,
        "error": None,
    }


def _as_bool(value: str | None) -> bool:
    return value is not None and value.lower() in {"1", "true", "yes", "on"}
