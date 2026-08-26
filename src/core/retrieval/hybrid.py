from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass

from src.core.memory.models import MemoryRecord
from src.core.retrieval.embeddings import EmbeddingEncoder, disabled_embedding_status


@dataclass(frozen=True)
class QueryAnalysis:
    needs_memory: bool
    intent: str
    reason: str


@dataclass(frozen=True)
class ScoredCandidate:
    memory: MemoryRecord
    relevance: float
    route_scores: dict[str, float]
    rrf_score: float


@dataclass(frozen=True)
class _Features:
    memory: MemoryRecord
    words: list[str]
    word_counts: Counter[str]
    bigrams: list[str]
    bigram_counts: Counter[str]
    metadata_terms: set[str]


@dataclass(frozen=True)
class _Index:
    features: list[_Features]
    word_doc_freq: Counter[str]
    bigram_doc_freq: Counter[str]
    avg_word_len: float
    avg_bigram_len: float
    tfidf_idf: dict[str, float]
    tfidf_norms: dict[str, float]


class QueryAnalyzer:
    def analyze(self, query: str) -> QueryAnalysis:
        text = _normalize(query)
        if not text:
            return QueryAnalysis(False, "none", "empty_query")
        if any(token in text for token in ("刚才", "继续", "接着", "上次说", "之前说", "前面说")):
            return QueryAnalysis(True, "continuity", "continuity_signal")
        if any(token in text for token in ("不要", "别再", "禁忌", "边界", "隐私", "不能提", "不想聊")):
            return QueryAnalysis(True, "boundary", "boundary_signal")
        if any(token in text for token in ("难过", "焦虑", "害怕", "累", "疲惫", "开心", "烦", "压力", "失眠", "安心")):
            return QueryAnalysis(True, "emotional", "emotion_signal")
        if any(token in text for token in ("我们", "一起", "第一次", "纪念", "约会", "共同", "你还记得")):
            return QueryAnalysis(True, "relational", "relationship_signal")
        if any(token in text for token in ("什么", "哪里", "哪儿", "哪个", "谁", "多少", "喜欢", "不喜欢", "记得", "以前")):
            return QueryAnalysis(True, "factual", "fact_lookup_signal")
        return QueryAnalysis(True, "general", "always_retrieve")


class HybridRetriever:
    """In-memory lexical, metadata and optional Chinese embedding retriever."""

    MIN_EMBEDDING_SIMILARITY = 0.35
    EMBEDDING_RELATIVE_CUTOFF = 0.9

    def __init__(self, embedding_encoder: EmbeddingEncoder | None = None) -> None:
        self._cache: dict[str, tuple[tuple[tuple[str, str, str], ...], _Index]] = {}
        self._embedding_cache: dict[
            str,
            tuple[tuple[tuple[str, str, str], ...], dict[str, list[float]]],
        ] = {}
        self.query_analyzer = QueryAnalyzer()
        self.embedding_encoder = embedding_encoder

    def retrieve(self, query: str, memories: list[MemoryRecord], top_k: int = 5) -> list[MemoryRecord]:
        return [candidate.memory for candidate in self.retrieve_scored(query, memories, top_k=top_k)]

    def retrieve_scored(
        self,
        query: str,
        memories: list[MemoryRecord],
        top_k: int = 20,
    ) -> list[ScoredCandidate]:
        if not self.query_analyzer.analyze(query).needs_memory or not memories:
            return []

        index = self._index_for(memories)
        route_scores = {
            "bm25_word": _bm25(query, index, "word"),
            "bm25_char": _bm25(query, index, "char"),
            "tfidf": _tfidf(query, index),
            "metadata": _metadata(query, index),
        }
        embedding_scores = self._embedding_scores(query, memories)
        if embedding_scores:
            route_scores["embedding"] = embedding_scores
        rankings = {
            name: _rank_positive(scores)
            for name, scores in route_scores.items()
        }
        rrf = _rrf(rankings)
        if not rrf:
            return []

        normalized = {name: _normalize_scores(scores) for name, scores in route_scores.items()}
        features_by_id = {feature.memory.memory_id: feature for feature in index.features}
        query_words = set(_word_tokens(query))
        query_bigrams = set(_char_bigrams(query))
        candidates = []
        for memory_id, rrf_score in rrf.items():
            parts = {name: scores.get(memory_id, 0.0) for name, scores in normalized.items()}
            feature = features_by_id[memory_id]
            word_coverage = len(query_words.intersection(feature.word_counts)) / max(1, len(query_words))
            char_coverage = len(query_bigrams.intersection(feature.bigram_counts)) / max(1, len(query_bigrams))
            metadata_signal = min(1.0, route_scores["metadata"].get(memory_id, 0.0))
            lexical_relevance = (
                word_coverage * 0.15
                + char_coverage * 0.35
                + route_scores["tfidf"].get(memory_id, 0.0) * 0.25
                + metadata_signal * 0.25
            )
            if embedding_scores:
                relevance = lexical_relevance * 0.7 + parts.get("embedding", 0.0) * 0.3
            else:
                relevance = lexical_relevance
            parts["word_coverage"] = word_coverage
            parts["char_coverage"] = char_coverage
            candidates.append(
                ScoredCandidate(
                    memory=feature.memory,
                    relevance=min(1.0, relevance),
                    route_scores=parts,
                    rrf_score=rrf_score,
                )
            )
        candidates.sort(key=lambda item: (item.rrf_score, item.relevance), reverse=True)
        return candidates[:top_k]

    def _index_for(self, memories: list[MemoryRecord]) -> _Index:
        user_id = memories[0].user_id
        fingerprint = _memory_fingerprint(memories)
        cached = self._cache.get(user_id)
        if cached and cached[0] == fingerprint:
            return cached[1]
        index = _build_index(memories)
        self._cache[user_id] = (fingerprint, index)
        return index

    def prepare(self, memories: list[MemoryRecord]) -> None:
        if memories:
            self._index_for(memories)
            try:
                self._document_embeddings(memories)
            except Exception:
                pass

    def invalidate(self, user_id: str) -> None:
        self._cache.pop(user_id, None)
        self._embedding_cache.pop(user_id, None)

    @property
    def embedding_status(self) -> dict[str, object]:
        if self.embedding_encoder is None:
            return disabled_embedding_status()
        return self.embedding_encoder.status()

    def _embedding_scores(
        self,
        query: str,
        memories: list[MemoryRecord],
    ) -> dict[str, float]:
        if self.embedding_encoder is None:
            return {}
        try:
            document_vectors = self._document_embeddings(memories)
            query_vectors = self.embedding_encoder.encode([query])
            if not query_vectors:
                return {}
            query_vector = query_vectors[0]
            similarities = {
                memory_id: _cosine_similarity(query_vector, vector)
                for memory_id, vector in document_vectors.items()
            }
            best = max(similarities.values(), default=0.0)
            cutoff = max(
                self.MIN_EMBEDDING_SIMILARITY,
                best * self.EMBEDDING_RELATIVE_CUTOFF,
            )
            return {
                memory_id: similarity
                for memory_id, similarity in similarities.items()
                if similarity >= cutoff
            }
        except Exception:
            return {}

    def _document_embeddings(self, memories: list[MemoryRecord]) -> dict[str, list[float]]:
        if self.embedding_encoder is None or not memories:
            return {}
        user_id = memories[0].user_id
        fingerprint = _memory_fingerprint(memories)
        cached = self._embedding_cache.get(user_id)
        if cached and cached[0] == fingerprint:
            return cached[1]
        vectors = self.embedding_encoder.encode([memory.content for memory in memories])
        if len(vectors) != len(memories):
            raise RuntimeError("Embedding encoder returned an unexpected vector count")
        by_id = {
            memory.memory_id: vector
            for memory, vector in zip(memories, vectors)
        }
        self._embedding_cache[user_id] = (fingerprint, by_id)
        return by_id


def _build_index(memories: list[MemoryRecord]) -> _Index:
    features = []
    for memory in memories:
        words = _word_tokens(memory.content)
        bigrams = _char_bigrams(memory.content)
        metadata = set(_word_tokens(" ".join([*memory.tags, *memory.entities, memory.kind])))
        metadata.update(tag.lower() for tag in memory.tags)
        features.append(
            _Features(memory, words, Counter(words), bigrams, Counter(bigrams), metadata)
        )
    word_df = Counter(term for feature in features for term in set(feature.words))
    bigram_df = Counter(term for feature in features for term in set(feature.bigrams))
    idf = {
        term: math.log((len(features) + 1) / (frequency + 1)) + 1.0
        for term, frequency in word_df.items()
    }
    norms = {
        feature.memory.memory_id: _tfidf_norm(feature.word_counts, idf)
        for feature in features
    }
    return _Index(
        features=features,
        word_doc_freq=word_df,
        bigram_doc_freq=bigram_df,
        avg_word_len=sum(len(feature.words) for feature in features) / max(1, len(features)),
        avg_bigram_len=sum(len(feature.bigrams) for feature in features) / max(1, len(features)),
        tfidf_idf=idf,
        tfidf_norms=norms,
    )


def _memory_fingerprint(memories: list[MemoryRecord]) -> tuple[tuple[str, str, str], ...]:
    return tuple(
        sorted((memory.memory_id, memory.content, "|".join(memory.tags)) for memory in memories)
    )


def _cosine_similarity(left: list[float], right: list[float]) -> float:
    if not left or len(left) != len(right):
        return 0.0
    dot = sum(a * b for a, b in zip(left, right))
    left_norm = math.sqrt(sum(value * value for value in left))
    right_norm = math.sqrt(sum(value * value for value in right))
    denominator = left_norm * right_norm
    return dot / denominator if denominator else 0.0


def _bm25(query: str, index: _Index, mode: str) -> dict[str, float]:
    query_terms = _word_tokens(query) if mode == "word" else _char_bigrams(query)
    doc_freq = index.word_doc_freq if mode == "word" else index.bigram_doc_freq
    avg_len = index.avg_word_len if mode == "word" else index.avg_bigram_len
    result = {}
    for feature in index.features:
        counts = feature.word_counts if mode == "word" else feature.bigram_counts
        doc_len = len(feature.words) if mode == "word" else len(feature.bigrams)
        score = 0.0
        for term in query_terms:
            if term not in counts:
                continue
            idf = math.log((len(index.features) - doc_freq[term] + 0.5) / (doc_freq[term] + 0.5) + 1)
            tf = counts[term]
            score += idf * (tf * 2.5) / (tf + 1.5 * (0.25 + 0.75 * doc_len / max(avg_len, 1e-9)))
        result[feature.memory.memory_id] = score
    return result


def _tfidf(query: str, index: _Index) -> dict[str, float]:
    query_counts = Counter(_word_tokens(query))
    query_norm = _tfidf_norm(query_counts, index.tfidf_idf)
    result = {}
    for feature in index.features:
        dot = 0.0
        for term, count in query_counts.items():
            if term not in feature.word_counts:
                continue
            idf = index.tfidf_idf.get(term, 0.0)
            dot += (1 + math.log(count)) * idf * (1 + math.log(feature.word_counts[term])) * idf
        denominator = query_norm * index.tfidf_norms.get(feature.memory.memory_id, 0.0)
        result[feature.memory.memory_id] = dot / denominator if denominator else 0.0
    return result


def _metadata(query: str, index: _Index) -> dict[str, float]:
    terms = {
        term
        for term in _word_tokens(query)
        if len(term) > 1 or term.isascii()
    }
    query_lower = query.lower()
    result = {}
    for feature in index.features:
        exact_tags = sum(1 for tag in feature.memory.tags if tag.lower() in query_lower)
        exact_entities = sum(1 for entity in feature.memory.entities if entity.lower() in query_lower)
        overlap = len(terms.intersection(feature.metadata_terms))
        searchable = " ".join([feature.memory.content, *feature.memory.tags]).lower()
        concept_overlap = sum(
            1
            for variants in _CONCEPTS
            if any(variant in query_lower for variant in variants)
            and any(variant in searchable for variant in variants)
        )
        result[feature.memory.memory_id] = float(
            overlap + exact_tags * 2 + exact_entities * 2 + concept_overlap * 2
        )
    return result


def _rrf(rankings: dict[str, list[str]], k: int = 60) -> dict[str, float]:
    scores: dict[str, float] = defaultdict(float)
    for ranking in rankings.values():
        for rank, memory_id in enumerate(ranking, start=1):
            scores[memory_id] += 1.0 / (k + rank)
    return dict(scores)


def _rank_positive(scores: dict[str, float]) -> list[str]:
    return [key for key, score in sorted(scores.items(), key=lambda item: item[1], reverse=True) if score > 0]


def _normalize_scores(scores: dict[str, float]) -> dict[str, float]:
    maximum = max(scores.values(), default=0.0)
    if maximum <= 0:
        return {}
    return {key: value / maximum for key, value in scores.items() if value > 0}


def _tfidf_norm(counts: Counter[str], idf: dict[str, float]) -> float:
    return math.sqrt(
        sum(((1 + math.log(count)) * idf.get(term, 0.0)) ** 2 for term, count in counts.items())
    )


def _word_tokens(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+(?:'[a-z]+)?|[\u4e00-\u9fff]", text.lower())


def _char_bigrams(text: str) -> list[str]:
    normalized = re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", text.lower())
    if len(normalized) <= 1:
        return [normalized] if normalized else []
    return [normalized[index : index + 2] for index in range(len(normalized) - 1)]


def _normalize(text: str) -> str:
    return re.sub(r"[\s，。！？、,.!?]+", "", text.lower())


_CONCEPTS = (
    {"累", "疲惫", "疲劳", "熬夜", "撑不住", "休息"},
    {"难过", "伤心", "低落", "委屈"},
    {"焦虑", "紧张", "压力", "担心", "害怕"},
    {"开心", "高兴", "快乐", "安心"},
    {"考试", "考研", "复习", "备考"},
    {"约会", "见面", "第一次"},
    {"电影", "影片", "看电影"},
)
