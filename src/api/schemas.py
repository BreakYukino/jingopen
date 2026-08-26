from typing import Any, Literal

from pydantic import BaseModel, Field, SecretStr


class ChatRequest(BaseModel):
    user_id: str = Field(min_length=1, max_length=128)
    session_id: str = Field(min_length=1, max_length=128)
    turn_id: str | None = Field(default=None, min_length=1, max_length=128)
    message: str = Field(min_length=1, max_length=4000)
    current_transcript: list[dict[str, str]] | None = None
    generator_only: bool = False


class SpeechRequest(BaseModel):
    text: str = Field(min_length=1, max_length=1000)
    turn_id: str | None = Field(default=None, min_length=1, max_length=128)
    attempt: int = Field(default=0, ge=0, le=1)


class ApiKeyRequest(BaseModel):
    api_key: SecretStr = Field(min_length=10, max_length=4096)
    model: str | None = Field(default=None, min_length=1, max_length=128)
    base_url: str | None = Field(default=None, min_length=1, max_length=512)


class AdminSessionRequest(BaseModel):
    token: SecretStr = Field(min_length=32, max_length=4096)


class MemoryItem(BaseModel):
    memory_id: str
    user_id: str
    kind: Literal[
        "fact",
        "preference",
        "emotion",
        "event",
        "shared_experience",
        "reflection",
        "milestone",
        "boundary",
    ]
    content: str
    score: float = 0.0


class MemoryDecision(BaseModel):
    action: Literal["add", "update", "delete", "none"]
    reason: str
    memory: MemoryItem | None = None


class RetrievalCandidateItem(BaseModel):
    memory_id: str
    relevance: float
    relationship_score: float
    final_score: float
    route_scores: dict[str, float]
    rme_scores: dict[str, float]


class RetrievalFilterItem(BaseModel):
    memory_id: str
    reason: str


class RetrievalTraceItem(BaseModel):
    query_id: str | None = None
    intent: str
    gate_reason: str
    candidates: list[RetrievalCandidateItem]
    filtered: list[RetrievalFilterItem]
    selected_memory_ids: list[str]
    archive_session_ids: list[str]
    latency_ms: float


class ChatResponse(BaseModel):
    turn_id: str | None = None
    reply: str
    decision: MemoryDecision
    retrieved_memories: list[MemoryItem]
    retrieval_trace: RetrievalTraceItem | None = None


class SessionEndRequest(BaseModel):
    user_id: str = Field(min_length=1, max_length=128)
    session_id: str = Field(min_length=1, max_length=128)
    reason: str = Field(default="exit", min_length=1, max_length=64)
    transcript: list[dict[str, str]] | None = None
    shutdown_server: bool = False


class SessionEndResponse(BaseModel):
    archived: bool
    session_id: str
    message_count: int
    archive_path: str | None = None


class MemoryListResponse(BaseModel):
    user_id: str
    memories: list[MemoryItem]


class MemorySystemResponse(BaseModel):
    user_id: str
    ordinary_memories: list[MemoryItem]
    relationship_memories: list[MemoryItem]


class RelationshipStateResponse(BaseModel):
    user_id: str
    stage: str
    label: str
    affinity: int = Field(ge=0, le=100)
    trust: int = Field(ge=0, le=100)
    stability: int = Field(ge=0, le=100)

    @property
    def level(self) -> str:
        return self.stage

    @property
    def progress_percent(self) -> int:
        return self.affinity


AffinityDisplayResponse = RelationshipStateResponse


class AdminPersonaDoc(BaseModel):
    id: str
    title: str
    path: str
    exists: bool
    content: str


class AdminPersonaDocsResponse(BaseModel):
    documents: list[AdminPersonaDoc]


class AdminDialogueIterationStatusResponse(BaseModel):
    all: list[dict[str, object]]
    pending_dialogue_iteration: list[dict[str, object]]
    completed: list[dict[str, object]]
    anomalies: list[dict[str, object]]


class AdminSessionArchiveResponse(BaseModel):
    user_id: str
    session_id: str
    archive_name: str
    archive_path: str
    ended_at: str | None = None
    ended_at_display: str | None = None
    message_count: int
    dialogue_iteration: str
    affinity_events: int
    review_case_status: str | None = None
    turns: list[dict[str, object]]


class AdminDialogueIterationRecordRequest(BaseModel):
    user_id: str = Field(default="live2d_user", min_length=1, max_length=128)
    session_id: str = Field(min_length=1, max_length=128)
    status: Literal["processed", "no_change_confirmed"]
    archive_path: str | None = Field(default=None, max_length=512)
    notes: str | None = Field(default=None, max_length=4000)


class AdminDialogueIterationRecordResponse(BaseModel):
    recorded: bool
    user_id: str
    session_id: str
    status: str


class AdminArchiveReviewRequest(BaseModel):
    user_id: str = Field(default="live2d_user", min_length=1, max_length=128)
    session_id: str = Field(min_length=1, max_length=128)


class AdminArchiveReviewApplyRequest(AdminArchiveReviewRequest):
    approved_action_ids: list[str] = Field(default_factory=list, max_length=64)


class AdminArchiveReviewActionDraft(BaseModel):
    action_id: str = Field(min_length=1, max_length=128)
    title: str = Field(min_length=1, max_length=200)
    reason: str = Field(default="", max_length=2000)
    evidence: list[str] = Field(default_factory=list, max_length=32)
    payload: dict[str, Any]


class AdminArchiveReviewUpdateRequest(AdminArchiveReviewRequest):
    summary: str = Field(default="", max_length=4000)
    actions: list[AdminArchiveReviewActionDraft] = Field(default_factory=list, max_length=64)


class AdminRuntimeRestoreRequest(BaseModel):
    backup_name: str = Field(min_length=1, max_length=255)
    confirmed: bool = False
