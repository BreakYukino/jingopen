from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from time import perf_counter

from src.core.affinity.models import RelationshipState
from src.core.memory.models import MemoryRecord
from src.core.relationship_memory.adapter import RelationshipMemoryAdapter
from src.core.relationship_memory.engine import RelationshipMemoryEngine
from src.core.relationship_memory.models import RelationshipMemoryRecord
from src.core.retrieval.hybrid import HybridRetriever, QueryAnalysis, ScoredCandidate


@dataclass(frozen=True)
class CandidateTrace:
    memory_id: str
    relevance: float
    relationship_score: float
    final_score: float
    route_scores: dict[str, float] = field(default_factory=dict)
    rme_scores: dict[str, float] = field(default_factory=dict)


@dataclass(frozen=True)
class FilterTrace:
    memory_id: str
    reason: str


@dataclass(frozen=True)
class RetrievalTrace:
    intent: str
    gate_reason: str
    candidates: list[CandidateTrace]
    filtered: list[FilterTrace]
    selected_memory_ids: list[str]
    archive_session_ids: list[str] = field(default_factory=list)
    latency_ms: float = 0.0


@dataclass(frozen=True)
class RetrievalOutcome:
    memories: list[RelationshipMemoryRecord]
    analysis: QueryAnalysis
    trace: RetrievalTrace


class MemoryRetrievalPipeline:
    MIN_RELEVANCE = 0.2
    _STAGE_ORDER = {"new": 0, "familiar": 1, "close": 2, "intimate": 3}

    def __init__(
        self,
        retriever: HybridRetriever | None = None,
        relationship_engine: RelationshipMemoryEngine | None = None,
        adapter: RelationshipMemoryAdapter | None = None,
    ) -> None:
        self.retriever = retriever or HybridRetriever()
        self.relationship_engine = relationship_engine or RelationshipMemoryEngine()
        self.adapter = adapter or RelationshipMemoryAdapter()

    def retrieve(
        self,
        query: str,
        ordinary_memories: list[MemoryRecord],
        relationship_memories: list[RelationshipMemoryRecord],
        relationship_state: RelationshipState,
    ) -> RetrievalOutcome:
        started = perf_counter()
        analysis = self.retriever.query_analyzer.analyze(query)
        eligible, filtered = self._eligible_memories(
            ordinary_memories, relationship_memories, relationship_state
        )

        if not analysis.needs_memory:
            return self._empty(analysis, filtered, started)

        compatible = [self._to_compatible(memory) for memory in eligible]
        scored = self.retriever.retrieve_scored(query, compatible, top_k=20)
        relevant = [candidate for candidate in scored if candidate.relevance >= self.MIN_RELEVANCE]
        relevant = self._expand_relationship_chains(relevant, eligible)
        expanded_ids = {
            candidate.memory.memory_id
            for candidate in relevant
            if candidate.route_scores.get("chain_expansion", 0) > 0
        }
        filtered.extend(
            FilterTrace(candidate.memory.memory_id, "below_relevance_threshold")
            for candidate in scored
            if candidate.relevance < self.MIN_RELEVANCE and candidate.memory.memory_id not in expanded_ids
        )
        if not relevant:
            return self._empty(analysis, filtered, started)

        by_id = {memory.memory_id: memory for memory in eligible}
        rme_candidates = [by_id[candidate.memory.memory_id] for candidate in relevant]
        rme_scored = self.relationship_engine.score(query, rme_candidates, relationship_state)
        rme_by_id = {memory.memory_id: parts for memory, parts in rme_scored}
        max_rme = max((parts["total"] for parts in rme_by_id.values()), default=1.0) or 1.0

        ranked: list[tuple[float, RelationshipMemoryRecord, CandidateTrace]] = []
        for candidate in relevant:
            memory = by_id[candidate.memory.memory_id]
            parts = rme_by_id[memory.memory_id]
            relationship_score = max(0.0, parts["total"] / max_rme)
            final_score = candidate.relevance * 0.55 + relationship_score * 0.45
            memory.score = final_score
            ranked.append(
                (
                    final_score,
                    memory,
                    CandidateTrace(
                        memory_id=memory.memory_id,
                        relevance=round(candidate.relevance, 6),
                        relationship_score=round(relationship_score, 6),
                        final_score=round(final_score, 6),
                        route_scores={key: round(value, 6) for key, value in candidate.route_scores.items()},
                        rme_scores={key: round(value, 6) for key, value in parts.items()},
                    ),
                )
            )
        ranked.sort(key=lambda item: item[0], reverse=True)
        selected, quota_filtered = self._apply_quotas(ranked, analysis.intent)
        filtered.extend(quota_filtered)
        selected_ids = [memory.memory_id for memory in selected]
        traces = [trace for _, _, trace in ranked]
        return RetrievalOutcome(
            memories=selected,
            analysis=analysis,
            trace=RetrievalTrace(
                intent=analysis.intent,
                gate_reason=analysis.reason,
                candidates=traces,
                filtered=filtered,
                selected_memory_ids=selected_ids,
                latency_ms=round((perf_counter() - started) * 1000, 3),
            ),
        )

    def warm_user(
        self,
        ordinary_memories: list[MemoryRecord],
        relationship_memories: list[RelationshipMemoryRecord],
        relationship_state: RelationshipState,
    ) -> None:
        eligible, _ = self._eligible_memories(
            ordinary_memories, relationship_memories, relationship_state
        )
        self.retriever.prepare([self._to_compatible(memory) for memory in eligible])

    def _expand_relationship_chains(
        self,
        relevant: list[ScoredCandidate],
        eligible: list[RelationshipMemoryRecord],
    ) -> list[ScoredCandidate]:
        seed_ids = {candidate.memory.memory_id for candidate in relevant}
        by_id = {memory.memory_id: memory for memory in eligible}
        active_chains = {
            chain_id
            for memory_id in seed_ids
            for chain_id in by_id[memory_id].chain_ids
        }
        if not active_chains:
            return relevant
        expanded = list(relevant)
        for memory in eligible:
            if memory.memory_id in seed_ids or not active_chains.intersection(memory.chain_ids):
                continue
            compatible = self._to_compatible(memory)
            expanded.append(
                ScoredCandidate(
                    memory=compatible,
                    relevance=self.MIN_RELEVANCE,
                    route_scores={"chain_expansion": 1.0},
                    rrf_score=0.0,
                )
            )
            if len(expanded) >= 20:
                break
        return expanded

    def _eligible_memories(
        self,
        ordinary: list[MemoryRecord],
        relationship: list[RelationshipMemoryRecord],
        state: RelationshipState,
    ) -> tuple[list[RelationshipMemoryRecord], list[FilterTrace]]:
        filtered: list[FilterTrace] = []
        now = datetime.now(timezone.utc)
        superseded_ids = {
            memory.supersedes
            for memory in ordinary
            if memory.status == "active" and memory.supersedes
        }
        relationship_ids = {memory.memory_id for memory in relationship}
        relationship_superseded_ids = {
            memory.supersedes
            for memory in relationship
            if memory.status == "active" and memory.supersedes
        }
        eligible: list[RelationshipMemoryRecord] = []
        for memory in ordinary:
            reason = None
            if memory.memory_id in relationship_ids:
                reason = "shadowed_by_relationship_memory"
            elif memory.status != "active":
                reason = f"status_{memory.status}"
            elif memory.expires_at and _as_utc(memory.expires_at) <= now:
                reason = "expired"
            elif memory.memory_id in superseded_ids:
                reason = "superseded"
            if reason:
                filtered.append(FilterTrace(memory.memory_id, reason))
            else:
                adapted = self.adapter.from_memory_record(memory, state)
                if self._relationship_out_of_bounds(adapted, state):
                    filtered.append(FilterTrace(memory.memory_id, "relationship_stage_out_of_bounds"))
                else:
                    eligible.append(adapted)

        for memory in relationship:
            reason = None
            if memory.status != "active":
                reason = f"status_{memory.status}"
            elif memory.expires_at and _as_utc(memory.expires_at) <= now:
                reason = "expired"
            elif memory.memory_id in relationship_superseded_ids:
                reason = "superseded"
            elif self._relationship_out_of_bounds(memory, state):
                reason = "relationship_stage_out_of_bounds"
            if reason:
                filtered.append(FilterTrace(memory.memory_id, reason))
            else:
                eligible.append(memory)
        return eligible, filtered

    def _relationship_out_of_bounds(
        self, memory: RelationshipMemoryRecord, state: RelationshipState
    ) -> bool:
        if memory.kind in {"boundary", "reflection", "fact", "preference", "emotion"}:
            return False
        memory_stage = self._STAGE_ORDER.get(memory.relationship_stage, 1)
        current_stage = self._STAGE_ORDER.get(state.stage, 0)
        return memory_stage > current_stage

    def _apply_quotas(
        self,
        ranked: list[tuple[float, RelationshipMemoryRecord, CandidateTrace]],
        intent: str,
    ) -> tuple[list[RelationshipMemoryRecord], list[FilterTrace]]:
        limits = {
            "factual": 3,
            "emotional": 3,
            "relational": 5,
            "continuity": 3,
            "boundary": 3,
            "general": 2,
        }
        limit = limits.get(intent, 2)
        selected: list[RelationshipMemoryRecord] = []
        filtered: list[FilterTrace] = []
        kind_counts: dict[str, int] = {}
        chain_counts: dict[str, int] = {}
        for _, memory, _ in ranked:
            kind_limit = 1 if memory.kind == "reflection" else 2 if memory.kind in {"shared_experience", "milestone"} else limit
            if kind_counts.get(memory.kind, 0) >= kind_limit:
                filtered.append(FilterTrace(memory.memory_id, "kind_quota"))
                continue
            if any(chain_counts.get(chain_id, 0) >= 2 for chain_id in memory.chain_ids):
                filtered.append(FilterTrace(memory.memory_id, "chain_quota"))
                continue
            if len(selected) >= limit:
                filtered.append(FilterTrace(memory.memory_id, "dynamic_top_k"))
                continue
            selected.append(memory)
            kind_counts[memory.kind] = kind_counts.get(memory.kind, 0) + 1
            for chain_id in memory.chain_ids:
                chain_counts[chain_id] = chain_counts.get(chain_id, 0) + 1
        return selected, filtered

    @staticmethod
    def _to_compatible(memory: RelationshipMemoryRecord) -> MemoryRecord:
        kind = memory.kind if memory.kind in {"fact", "preference", "emotion", "event"} else "event"
        return MemoryRecord(
            memory_id=memory.memory_id,
            user_id=memory.user_id,
            kind=kind,  # type: ignore[arg-type]
            content=memory.content,
            tags=[memory.kind, *memory.tags],
            entities=list(memory.chain_ids),
        )

    @staticmethod
    def _empty(
        analysis: QueryAnalysis,
        filtered: list[FilterTrace],
        started: float,
    ) -> RetrievalOutcome:
        return RetrievalOutcome(
            memories=[],
            analysis=analysis,
            trace=RetrievalTrace(
                intent=analysis.intent,
                gate_reason=analysis.reason,
                candidates=[],
                filtered=filtered,
                selected_memory_ids=[],
                latency_ms=round((perf_counter() - started) * 1000, 3),
            ),
        )


def _as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)
