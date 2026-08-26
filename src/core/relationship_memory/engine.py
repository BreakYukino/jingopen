import math
import re

from src.core.affinity.models import RelationshipState
from src.core.relationship_memory.models import RelationshipMemoryRecord


class RelationshipMemoryEngine:
    def rerank(
        self,
        query: str,
        candidates: list[RelationshipMemoryRecord],
        relationship_state: RelationshipState,
        top_k: int = 5,
    ) -> list[RelationshipMemoryRecord]:
        scored = self.score(query, candidates, relationship_state)
        return [memory for memory, _parts in scored[:top_k]]

    def score(
        self,
        query: str,
        candidates: list[RelationshipMemoryRecord],
        relationship_state: RelationshipState,
    ) -> list[tuple[RelationshipMemoryRecord, dict[str, float]]]:
        chain_seed_scores = self._chain_seed_scores(query, candidates)
        scored = []
        for memory in candidates:
            parts = {
                "semantic": _semantic_score(query, memory),
                "relationship": _relationship_fit(memory, relationship_state),
                "emotion": _emotional_fit(query, memory),
                "shared": _shared_experience_boost(memory, relationship_state),
                "reflection": _reflection_boost(query, memory, relationship_state),
                "kind": _kind_fit(query, memory),
                "chain": _chain_boost(memory, chain_seed_scores),
                "importance_evolution": _importance_evolution(memory, relationship_state, chain_seed_scores),
                "forgetting_resistance": _forgetting_resistance(memory),
            }
            parts["retention"] = _retention(
                parts["importance_evolution"],
                parts["forgetting_resistance"],
                memory,
                relationship_state,
            )
            parts["total"] = (
                parts["semantic"] * 1.0
                + parts["relationship"] * 0.9
                + parts["emotion"] * 0.9
                + parts["shared"] * 0.7
                + parts["reflection"] * 0.9
                + parts["kind"] * 0.8
                + parts["chain"] * 0.5
                + parts["importance_evolution"] * 0.35
                + parts["forgetting_resistance"] * 0.25
                + parts["retention"] * 0.6
            )
            memory.score = parts["total"]
            scored.append((memory, parts))
        scored.sort(key=lambda item: item[1]["total"], reverse=True)
        return scored

    def _chain_seed_scores(self, query: str, candidates: list[RelationshipMemoryRecord]) -> dict[str, float]:
        scores: dict[str, float] = {}
        for memory in candidates:
            score = _semantic_score(query, memory) + _emotional_fit(query, memory)
            if score <= 0:
                continue
            for chain_id in memory.chain_ids:
                scores[chain_id] = max(scores.get(chain_id, 0.0), score)
        return scores


def _semantic_score(query: str, memory: RelationshipMemoryRecord) -> float:
    query_terms = _terms(query)
    memory_terms = _terms(memory.content) | set(memory.tags)
    if not query_terms or not memory_terms:
        return 0.0
    overlap = len(query_terms.intersection(memory_terms))
    return min(1.0, overlap / max(1, len(query_terms)) + overlap / max(1, len(memory_terms)) * 0.5)


def _relationship_fit(memory: RelationshipMemoryRecord, state: RelationshipState) -> float:
    if memory.relationship_stage == state.stage:
        return 1.0
    if state.stage == "intimate" and memory.relationship_stage in {"close", "familiar"}:
        return 0.75
    if state.stage == "close" and memory.relationship_stage == "familiar":
        return 0.65
    if state.stage == "familiar" and memory.relationship_stage in {"new", "close"}:
        return 0.45
    if state.stage == "new" and memory.relationship_stage != "new":
        return -0.35
    return 0.2


def _emotional_fit(query: str, memory: RelationshipMemoryRecord) -> float:
    query_emotions = _emotion_terms(query)
    memory_emotions = {item for item in (memory.emotion_before, memory.emotion_after) if item}
    memory_emotions.update(memory.tags)
    if not query_emotions:
        return memory.emotion_intensity * 0.15
    overlap = query_emotions.intersection(memory_emotions)
    kind_bonus = 0.25 if memory.kind == "emotion" else 0.0
    return min(1.0, len(overlap) * 0.65 + memory.emotion_intensity * 0.35 + kind_bonus)


def _shared_experience_boost(memory: RelationshipMemoryRecord, state: RelationshipState) -> float:
    if memory.kind not in {"shared_experience", "milestone"}:
        return 0.0
    stage_weight = {"new": -0.25, "familiar": 0.45, "close": 0.85, "intimate": 1.0}.get(state.stage, 0.0)
    return stage_weight * (0.6 + (state.affinity / 100) * 0.4)


def _reflection_boost(query: str, memory: RelationshipMemoryRecord, state: RelationshipState) -> float:
    if memory.kind != "reflection":
        return 0.0
    if state.stage == "new":
        return 0.9
    if _emotion_terms(query) and _event_terms(query):
        return 0.45
    if _emotion_terms(query):
        return 0.7
    return 0.35


def _kind_fit(query: str, memory: RelationshipMemoryRecord) -> float:
    has_emotion = bool(_emotion_terms(query))
    has_event = bool(_event_terms(query))
    if has_emotion and has_event and memory.kind == "emotion":
        return 0.7
    if has_emotion and not has_event and memory.kind == "reflection":
        return 0.5
    if has_event and memory.kind in {"shared_experience", "milestone"}:
        return 0.35
    return 0.0


def _chain_boost(memory: RelationshipMemoryRecord, chain_seed_scores: dict[str, float]) -> float:
    if not memory.chain_ids:
        return 0.0
    return max((chain_seed_scores.get(chain_id, 0.0) for chain_id in memory.chain_ids), default=0.0)


def _importance_evolution(
    memory: RelationshipMemoryRecord,
    state: RelationshipState,
    chain_seed_scores: dict[str, float],
) -> float:
    mention_gain = min(0.25, math.log1p(memory.mention_count) * 0.08)
    stage_gain = max(0.0, _relationship_fit(memory, state)) * 0.12
    chain_gain = max((chain_seed_scores.get(chain_id, 0.0) for chain_id in memory.chain_ids), default=0.0) * 0.08
    close_shared_gain = 0.12 if state.stage in {"close", "intimate"} and memory.kind in {"shared_experience", "milestone"} else 0.0
    return min(1.0, memory.importance_base + mention_gain + stage_gain + chain_gain + close_shared_gain)


def _forgetting_resistance(memory: RelationshipMemoryRecord) -> float:
    mention = min(1.0, math.log1p(memory.mention_count) / 2.0)
    emotional_anchor = memory.emotion_intensity
    milestone_anchor = 1.0 if memory.kind in {"milestone", "shared_experience", "reflection"} else 0.0
    return min(1.0, memory.importance_base * 0.45 + emotional_anchor * 0.3 + mention * 0.15 + milestone_anchor * 0.1)


def _retention(
    importance_evolution: float,
    forgetting_resistance: float,
    memory: RelationshipMemoryRecord,
    state: RelationshipState,
) -> float:
    mention = math.log1p(memory.mention_count) / 2.0
    stage = max(0.0, _relationship_fit(memory, state))
    return min(
        1.0,
        importance_evolution * 0.4
        + forgetting_resistance * 0.35
        + memory.emotion_intensity * 0.1
        + mention * 0.1
        + stage * 0.05,
    )


def _terms(text: str) -> set[str]:
    terms = set(re.findall(r"[a-z0-9]+|[\u4e00-\u9fff]{1,4}", text.lower()))
    expanded = set(terms)
    for key, values in _SYNONYMS.items():
        if key in text or key in terms:
            expanded.update(values)
        if any(value in text or value in terms for value in values):
            expanded.add(key)
    return expanded


def _emotion_terms(text: str) -> set[str]:
    return _terms(text).intersection(_EMOTION_WORDS)


def _event_terms(text: str) -> set[str]:
    return _terms(text).intersection(_EVENT_WORDS)


_SYNONYMS = {
    "累": {"疲惫", "疲劳", "休息", "熬夜", "撑不住"},
    "疲惫": {"累", "疲劳", "休息", "熬夜", "撑不住"},
    "紧张": {"焦虑", "考试", "压力", "慌"},
    "焦虑": {"紧张", "考试", "压力", "慌"},
    "难过": {"伤心", "低落", "安慰", "陪伴"},
    "低落": {"难过", "伤心", "安慰", "陪伴"},
    "电影": {"看电影", "影片", "科幻", "电影票"},
    "安慰": {"陪伴", "接住", "关心", "安心", "安全感"},
    "安心": {"陪伴", "接住", "关心", "安慰", "安全感"},
    "约会": {"见面", "第一次", "路口", "奶茶"},
    "生日": {"纪念日", "礼物", "零点", "被记得"},
    "冲突": {"道歉", "修复", "生气", "冷淡"},
    "开题": {"科研", "报告", "导师", "实践"},
}

_EMOTION_WORDS = {
    "累",
    "疲惫",
    "疲劳",
    "撑不住",
    "紧张",
    "焦虑",
    "压力",
    "慌",
    "开心",
    "安心",
    "难过",
    "低落",
    "伤心",
    "失落",
    "烦",
    "烦躁",
    "害怕",
    "被理解",
    "被陪伴",
    "安全感",
}

_EVENT_WORDS = {
    "考试",
    "电影",
    "生日",
    "旅行",
    "礼物",
    "纪念日",
    "约会",
    "见面",
    "第一次",
    "报告",
    "科研",
    "开题",
    "冲突",
}
