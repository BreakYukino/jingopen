from dataclasses import dataclass, replace
from time import perf_counter
from typing import Iterator, Literal, cast

from src.api.schemas import (
    ChatRequest,
    ChatResponse,
    MemoryDecision,
    MemoryItem,
    MemoryListResponse,
    MemorySystemResponse,
    RelationshipStateResponse,
    RetrievalTraceItem,
)
from src.core.affinity.models import RelationshipContext, RelationshipState
from src.core.memory.models import MemoryKind, MemoryRecord
from src.core.relationship_memory.models import RelationshipMemoryRecord
from src.core.retrieval.embeddings import embedding_encoder_from_env
from src.core.retrieval.hybrid import HybridRetriever
from src.core.retrieval.pipeline import MemoryRetrievalPipeline, RetrievalTrace
from src.services.generation.generator import (
    CURRENT_TRANSCRIPT_MAX_ITEMS,
    OpenAICompatibleReplyGenerator,
    ReplyGenerator,
    TimeContext,
)
from src.storage.relational.affinity_repo import AffinityRepository
from src.storage.relational.dynamic_persona_repo import DynamicPersonaRepository
from src.storage.relational.generation_event_repo import GenerationEventRepository
from src.storage.relational.memory_repo import MemoryRepository
from src.storage.relational.relationship_memory_repo import RelationshipMemoryRepository
from src.storage.relational.retrieval_event_repo import RetrievalEventRepository
from src.storage.relational.session_archive_repo import SessionArchiveRepository
from src.utils.settings import load_llm_settings


@dataclass(frozen=True)
class ChatStreamEvent:
    kind: Literal["delta", "done"]
    delta: str = ""
    response: ChatResponse | None = None


@dataclass(frozen=True)
class _PreparedChat:
    request: ChatRequest
    memories: list[MemoryRecord]
    relationship_context: RelationshipContext | None
    recent_archives: list[dict[str, object]]
    time_context: TimeContext
    decision_reason: str
    retrieval_trace: RetrievalTraceItem | None
    persist_exchange: bool


class ChatService:
    def __init__(
        self,
        repo: MemoryRepository | None = None,
        generator: ReplyGenerator | None = None,
        session_archive_repo: SessionArchiveRepository | None = None,
        affinity_repo: AffinityRepository | None = None,
        relationship_memory_repo: RelationshipMemoryRepository | None = None,
        retrieval_event_repo: RetrievalEventRepository | None = None,
        dynamic_persona_repo: DynamicPersonaRepository | None = None,
        generation_event_repo: GenerationEventRepository | None = None,
    ) -> None:
        self.repo = repo or MemoryRepository()
        self.relationship_memory_repo = relationship_memory_repo or RelationshipMemoryRepository()
        self.session_archive_repo = session_archive_repo or SessionArchiveRepository()
        self.affinity_repo = affinity_repo or AffinityRepository()
        self.dynamic_persona_repo = dynamic_persona_repo or DynamicPersonaRepository()
        self.generation_event_repo = generation_event_repo
        self.retrieval_pipeline = MemoryRetrievalPipeline(
            retriever=HybridRetriever(embedding_encoder=embedding_encoder_from_env())
        )
        self.retrieval_event_repo = retrieval_event_repo
        self.generator = generator or OpenAICompatibleReplyGenerator(load_llm_settings())
        self._warm_retrieval_indexes()

    def handle_chat(self, req: ChatRequest) -> ChatResponse:
        cached = self._cached_response(req)
        if cached is not None:
            return cached
        prepared = self._prepare_chat(req)
        started = perf_counter()
        try:
            reply = self.generator.generate(
                req.message,
                prepared.memories,
                prepared.relationship_context,
                prepared.recent_archives,
                prepared.time_context,
                req.current_transcript,
            )
        except BaseException:
            self._record_generation(prepared, started, None, 0, "error", streaming=False)
            raise
        self._record_generation(
            prepared,
            started,
            (perf_counter() - started) * 1000,
            len(reply),
            "success",
            streaming=False,
        )
        return self._complete_chat(prepared, reply)

    def stream_chat(self, req: ChatRequest) -> Iterator[ChatStreamEvent]:
        cached = self._cached_response(req)
        if cached is not None:
            yield ChatStreamEvent(kind="delta", delta=cached.reply)
            yield ChatStreamEvent(kind="done", response=cached)
            return
        prepared = self._prepare_chat(req)
        started = perf_counter()
        first_token_ms: float | None = None
        stream_generate = getattr(self.generator, "stream_generate", None)
        if callable(stream_generate):
            chunks = stream_generate(
                req.message,
                prepared.memories,
                prepared.relationship_context,
                prepared.recent_archives,
                prepared.time_context,
                req.current_transcript,
            )
        else:
            chunks = iter(
                [
                    self.generator.generate(
                        req.message,
                        prepared.memories,
                        prepared.relationship_context,
                        prepared.recent_archives,
                        prepared.time_context,
                        req.current_transcript,
                    )
                ]
            )

        reply_parts: list[str] = []
        try:
            for chunk in chunks:
                if not chunk:
                    continue
                if first_token_ms is None:
                    first_token_ms = (perf_counter() - started) * 1000
                reply_parts.append(chunk)
                yield ChatStreamEvent(kind="delta", delta=chunk)
            response = self._complete_chat(prepared, "".join(reply_parts))
            self._record_generation(
                prepared,
                started,
                first_token_ms,
                sum(len(part) for part in reply_parts),
                "success",
                streaming=True,
            )
            yield ChatStreamEvent(kind="done", response=response)
        except GeneratorExit:
            self._record_generation(
                prepared,
                started,
                first_token_ms,
                sum(len(part) for part in reply_parts),
                "cancelled",
                streaming=True,
            )
            raise
        except BaseException:
            self._record_generation(
                prepared,
                started,
                first_token_ms,
                sum(len(part) for part in reply_parts),
                "error",
                streaming=True,
            )
            raise
        finally:
            close = getattr(chunks, "close", None)
            if callable(close):
                close()

    def _prepare_chat(self, req: ChatRequest) -> _PreparedChat:
        if req.generator_only:
            return _PreparedChat(
                request=req,
                memories=[],
                relationship_context=None,
                recent_archives=[],
                time_context=TimeContext.now(),
                decision_reason="generator_only",
                retrieval_trace=None,
                persist_exchange=False,
            )
        relationship_state = self.affinity_repo.get_state(req.user_id)
        latest = self.repo.list_by_user(req.user_id)
        relationship_latest = self.relationship_memory_repo.list_by_user(req.user_id)
        outcome = self.retrieval_pipeline.retrieve(
            req.message,
            latest,
            relationship_latest,
            relationship_state,
        )
        retrieved = [self._relationship_to_memory_record(memory) for memory in outcome.memories]
        recent_archives = []
        current_session_fragments = []
        if outcome.analysis.needs_memory:
            recent_archives = self.session_archive_repo.relevant_archives(
                req.user_id,
                req.session_id,
                req.message,
                outcome.analysis.intent,
                limit=2,
            )
            current_session_fragments = (
                self.session_archive_repo.relevant_current_session_fragments(
                    req.user_id,
                    req.session_id,
                    req.message,
                    outcome.analysis.intent,
                    exclude_recent_turns=min(
                        CURRENT_TRANSCRIPT_MAX_ITEMS,
                        sum(
                            1
                            for item in req.current_transcript or []
                            if isinstance(item, dict)
                            and item.get("role") in {"user", "assistant"}
                        ),
                    ),
                    limit=2,
                )
            )
        trace = replace(
            outcome.trace,
            archive_session_ids=[str(archive["session_id"]) for archive in recent_archives],
        )
        query_id = None
        if self.retrieval_event_repo is not None:
            query_id = self.retrieval_event_repo.record(req.user_id, req.session_id, trace)
        return _PreparedChat(
            request=req,
            memories=retrieved,
            relationship_context=self._relationship_context(req.user_id, relationship_state),
            recent_archives=[*current_session_fragments, *recent_archives],
            time_context=TimeContext.now(),
            decision_reason="archive_review_only",
            retrieval_trace=self._trace_to_item(trace, query_id),
            persist_exchange=True,
        )

    def _complete_chat(self, prepared: _PreparedChat, reply: str) -> ChatResponse:
        req = prepared.request
        if prepared.persist_exchange:
            self.session_archive_repo.append_exchange(
                req.user_id,
                req.session_id,
                req.message,
                reply,
                turn_id=req.turn_id,
            )
        return ChatResponse(
            turn_id=req.turn_id,
            reply=reply,
            decision=MemoryDecision(action="none", reason=prepared.decision_reason, memory=None),
            retrieved_memories=[self._to_item(memory) for memory in prepared.memories],
            retrieval_trace=prepared.retrieval_trace,
        )

    def _cached_response(self, req: ChatRequest) -> ChatResponse | None:
        if req.generator_only or not req.turn_id:
            return None
        exchange = self.session_archive_repo.exchange_by_turn_id(
            req.user_id,
            req.session_id,
            req.turn_id,
        )
        if exchange is None:
            return None
        return ChatResponse(
            turn_id=req.turn_id,
            reply=exchange["assistant_reply"],
            decision=MemoryDecision(action="none", reason="idempotent_replay", memory=None),
            retrieved_memories=[],
            retrieval_trace=None,
        )

    def _record_generation(
        self,
        prepared: _PreparedChat,
        started: float,
        first_token_ms: float | None,
        output_chars: int,
        default_outcome: str,
        *,
        streaming: bool,
    ) -> None:
        if self.generation_event_repo is None:
            return
        call_info_getter = getattr(self.generator, "generation_call_info", None)
        call_info = call_info_getter() if callable(call_info_getter) else {}
        outcome = str(call_info.get("outcome") or default_outcome)
        if default_outcome in {"cancelled", "error"}:
            outcome = default_outcome
        transcript = prepared.request.current_transcript or []
        self.generation_event_repo.record(
            {
                "user_id": prepared.request.user_id,
                "session_id": prepared.request.session_id,
                "turn_id": prepared.request.turn_id,
                "streaming": streaming,
                "route": str(call_info.get("route") or "unknown"),
                "outcome": outcome,
                "first_token_ms": round(first_token_ms, 3) if first_token_ms is not None else None,
                "duration_ms": round((perf_counter() - started) * 1000, 3),
                "output_chars": output_chars,
                "input_chars": len(prepared.request.message),
                "transcript_items": len(transcript),
                "transcript_chars": sum(len(str(item.get("content") or "")) for item in transcript),
                "memory_count": len(prepared.memories),
                "conversation_fragment_count": len(prepared.recent_archives),
                "retrieval_latency_ms": (
                    prepared.retrieval_trace.latency_ms if prepared.retrieval_trace else None
                ),
            }
        )

    def _relationship_context(
        self,
        user_id: str,
        state: RelationshipState,
    ) -> RelationshipContext:
        context = state.context
        rules = self.dynamic_persona_repo.list_active(user_id)
        if not rules:
            return context
        rule_text = "\n".join(f"- {rule.content}" for rule in rules)
        return RelationshipContext(
            stage=context.stage,
            label=context.label,
            guidance=(
                f"{context.guidance}\n"
                "以下是归档复盘后由用户批准的动态人格规则，聊天时必须遵守：\n"
                f"{rule_text}"
            ),
        )

    def end_session(
        self,
        user_id: str,
        session_id: str,
        reason: str = "exit",
        transcript: list[dict[str, str]] | None = None,
    ) -> dict[str, object]:
        return self.session_archive_repo.finalize(
            user_id,
            session_id,
            reason=reason,
            transcript=transcript,
        )

    def _warm_retrieval_indexes(self) -> None:
        user_ids = set(self.repo.user_ids())
        user_ids.update(self.relationship_memory_repo.user_ids())
        for user_id in user_ids:
            self.retrieval_pipeline.warm_user(
                self.repo.list_by_user(user_id),
                self.relationship_memory_repo.list_by_user(user_id),
                self.affinity_repo.get_state(user_id),
            )

    def list_memories(self, user_id: str) -> MemoryListResponse:
        memories = self.repo.list_by_user(user_id)
        relationship_memories = self.relationship_memory_repo.list_by_user(user_id)
        relationship_by_id = {memory.memory_id: memory for memory in relationship_memories}
        ordinary_items = [
            self._to_item(memory)
            for memory in memories
            if memory.memory_id not in relationship_by_id
        ]
        relationship_items = [self._relationship_to_item(memory) for memory in relationship_memories]
        return MemoryListResponse(
            user_id=user_id,
            memories=ordinary_items + relationship_items,
        )

    def list_memory_systems(self, user_id: str) -> MemorySystemResponse:
        memories = self.repo.list_by_user(user_id)
        relationship_memories = self.relationship_memory_repo.list_by_user(user_id)
        return MemorySystemResponse(
            user_id=user_id,
            ordinary_memories=[self._to_item(memory) for memory in memories],
            relationship_memories=[self._relationship_to_item(memory) for memory in relationship_memories],
        )

    def get_affinity_display(self, user_id: str) -> RelationshipStateResponse:
        state = self.affinity_repo.get_state(user_id)
        return RelationshipStateResponse(
            user_id=user_id,
            stage=state.stage,
            label=state.label,
            affinity=state.affinity,
            trust=state.trust,
            stability=state.stability,
        )

    def delete_memory(self, user_id: str, memory_id: str) -> bool:
        deleted = self.repo.delete(user_id, memory_id)
        relationship_deleted = self.relationship_memory_repo.delete(user_id, memory_id)
        if deleted or relationship_deleted:
            self.retrieval_pipeline.retriever.invalidate(user_id)
        return deleted or relationship_deleted

    def clear_memories(self, user_id: str) -> int:
        memory_ids = {memory.memory_id for memory in self.repo.list_by_user(user_id)}
        memory_ids.update(memory.memory_id for memory in self.relationship_memory_repo.list_by_user(user_id))
        self.repo.clear_user(user_id)
        self.relationship_memory_repo.clear_user(user_id)
        self.retrieval_pipeline.retriever.invalidate(user_id)
        return len(memory_ids)

    @staticmethod
    def _to_item(memory: MemoryRecord) -> MemoryItem:
        return MemoryItem(
            memory_id=memory.memory_id,
            user_id=memory.user_id,
            kind=memory.kind,
            content=memory.content,
            score=memory.score,
        )

    @staticmethod
    def _relationship_to_item(memory: RelationshipMemoryRecord) -> MemoryItem:
        return MemoryItem(
            memory_id=memory.memory_id,
            user_id=memory.user_id,
            kind=memory.kind,
            content=memory.content,
            score=memory.score,
        )

    @staticmethod
    def _relationship_to_memory_record(memory: RelationshipMemoryRecord) -> MemoryRecord:
        return MemoryRecord(
            memory_id=memory.memory_id,
            user_id=memory.user_id,
            kind=_ordinary_kind(memory.kind),
            content=memory.content,
            score=memory.score,
            source="dialogue",
            session_id=memory.session_id,
            importance=memory.importance_base,
            emotion=memory.emotion_before or memory.emotion_after,
            tags=[
                *memory.tags,
                f"relationship_stage:{memory.relationship_stage}",
                *[f"relationship_chain:{chain_id}" for chain_id in memory.chain_ids],
            ],
            created_at=memory.created_at,
            updated_at=memory.updated_at,
            last_accessed_at=memory.last_accessed_at,
            access_count=memory.mention_count,
            status=memory.status,
            confidence=memory.confidence,
            expires_at=memory.expires_at,
            supersedes=memory.supersedes,
        )

    @staticmethod
    def _trace_to_item(trace: RetrievalTrace, query_id: str | None) -> RetrievalTraceItem:
        return RetrievalTraceItem(
            query_id=query_id,
            intent=trace.intent,
            gate_reason=trace.gate_reason,
            candidates=[candidate.__dict__ for candidate in trace.candidates],
            filtered=[item.__dict__ for item in trace.filtered],
            selected_memory_ids=trace.selected_memory_ids,
            archive_session_ids=trace.archive_session_ids,
            latency_ms=trace.latency_ms,
        )


def _ordinary_kind(kind: str) -> MemoryKind:
    if kind in {"fact", "preference", "emotion", "event"}:
        return cast(MemoryKind, kind)
    if kind in {"shared_experience", "milestone"}:
        return "event"
    if kind in {"reflection", "boundary"}:
        return "emotion"
    return "event"
