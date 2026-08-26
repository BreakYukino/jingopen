from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Literal
from uuid import uuid4

RelationshipStage = Literal["new", "familiar", "close", "intimate"]


@dataclass
class RelationshipContext:
    stage: RelationshipStage
    label: str
    guidance: str


@dataclass
class RelationshipState:
    user_id: str
    affinity: int = 20
    trust: int = 20
    stability: int = 20
    stage_override: RelationshipStage | None = None
    updated_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    last_session_id: str | None = None
    session_net_delta: int = 0

    @property
    def score(self) -> int:
        """Compatibility alias for the old single-affinity score."""
        return self.affinity

    @score.setter
    def score(self, value: int) -> None:
        self.affinity = _clamp_percent(value)

    @property
    def stage(self) -> RelationshipStage:
        return self.stage_override or relationship_stage(self.affinity)

    @property
    def level(self) -> RelationshipStage:
        """Compatibility alias for old affinity level callers."""
        return self.stage

    @property
    def label(self) -> str:
        return relationship_label(self.stage)

    @property
    def context(self) -> RelationshipContext:
        return RelationshipContext(
            stage=self.stage,
            label=self.label,
            guidance=relationship_guidance(self.stage),
        )


@dataclass
class RelationshipEvent:
    user_id: str
    session_id: str
    delta: int
    affinity_before: int
    affinity_after: int
    reason: str
    matched_rules: list[str]
    source: str = "manual_dialogue_iteration"
    message: str | None = None
    reply: str | None = None
    event_id: str = field(default_factory=lambda: f"rel_{uuid4().hex}")
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    trust_before: int | None = None
    trust_after: int | None = None
    stability_before: int | None = None
    stability_after: int | None = None
    stage_before: RelationshipStage | None = None
    stage_after: RelationshipStage | None = None
    review_action_id: str | None = None
    evidence: list[str] = field(default_factory=list)

    @property
    def score_before(self) -> int:
        return self.affinity_before

    @property
    def score_after(self) -> int:
        return self.affinity_after


def relationship_stage(affinity: int) -> RelationshipStage:
    if affinity <= 20:
        return "new"
    if affinity <= 55:
        return "familiar"
    if affinity <= 85:
        return "close"
    return "intimate"


def relationship_label(stage: RelationshipStage) -> str:
    labels = {
        "new": "熟人安全",
        "familiar": "轻微偏心",
        "close": "稳定亲密",
        "intimate": "确认亲密",
    }
    return labels[stage]


def relationship_guidance(stage: RelationshipStage) -> str:
    guidance = {
        "new": "像老同学，熟悉但保持距离，不主动暧昧，不强行翻旧账。",
        "familiar": "可以嘴硬、害羞、轻微关心，但不要直球。",
        "close": "可以更明显偏心和关心，适度使用共同经历，但不要过度甜腻。",
        "intimate": "可以克制地表达喜欢和关系连续性，仍保留害羞和边界感。",
    }
    return guidance[stage]


def relationship_state_to_dict(state: RelationshipState) -> dict:
    return {
        "user_id": state.user_id,
        "stage": state.stage,
        "stage_override": state.stage_override,
        "label": state.label,
        "affinity": state.affinity,
        "trust": state.trust,
        "stability": state.stability,
        "updated_at": state.updated_at.isoformat(),
        "last_session_id": state.last_session_id,
        "session_net_delta": state.session_net_delta,
    }


def relationship_state_from_dict(data: dict) -> RelationshipState:
    affinity = int(data.get("affinity", data.get("score", 20)))
    return RelationshipState(
        user_id=str(data["user_id"]),
        affinity=_clamp_percent(affinity),
        trust=_clamp_percent(int(data.get("trust", affinity))),
        stability=_clamp_percent(int(data.get("stability", affinity))),
        stage_override=_parse_stage(data.get("stage_override")),
        updated_at=_parse_datetime(data.get("updated_at")),
        last_session_id=data.get("last_session_id"),
        session_net_delta=int(data.get("session_net_delta", 0)),
    )


def relationship_event_to_dict(event: RelationshipEvent) -> dict:
    return {
        "event_id": event.event_id,
        "user_id": event.user_id,
        "session_id": event.session_id,
        "delta": event.delta,
        "affinity_before": event.affinity_before,
        "affinity_after": event.affinity_after,
        "score_before": event.affinity_before,
        "score_after": event.affinity_after,
        "reason": event.reason,
        "matched_rules": event.matched_rules,
        "source": event.source,
        "message": event.message,
        "reply": event.reply,
        "created_at": event.created_at.isoformat(),
        "trust_before": event.trust_before,
        "trust_after": event.trust_after,
        "stability_before": event.stability_before,
        "stability_after": event.stability_after,
        "stage_before": event.stage_before,
        "stage_after": event.stage_after,
        "review_action_id": event.review_action_id,
        "evidence": event.evidence,
    }


def relationship_event_from_dict(data: dict) -> RelationshipEvent:
    return RelationshipEvent(
        event_id=str(data.get("event_id") or f"rel_{uuid4().hex}"),
        user_id=str(data["user_id"]),
        session_id=str(data["session_id"]),
        delta=int(data.get("delta", 0)),
        affinity_before=int(data.get("affinity_before", data.get("score_before", 20))),
        affinity_after=int(data.get("affinity_after", data.get("score_after", 20))),
        reason=str(data.get("reason", "")),
        matched_rules=list(data.get("matched_rules", [])),
        source=str(data.get("source", "manual_dialogue_iteration")),
        message=data.get("message"),
        reply=data.get("reply"),
        created_at=_parse_datetime(data.get("created_at")),
        trust_before=data.get("trust_before"),
        trust_after=data.get("trust_after"),
        stability_before=data.get("stability_before"),
        stability_after=data.get("stability_after"),
        stage_before=_parse_stage(data.get("stage_before")),
        stage_after=_parse_stage(data.get("stage_after")),
        review_action_id=data.get("review_action_id"),
        evidence=list(data.get("evidence", [])),
    )


def _clamp_percent(value: int) -> int:
    return max(0, min(100, int(value)))


def _parse_stage(value: object) -> RelationshipStage | None:
    if value in {"new", "familiar", "close", "intimate"}:
        return value  # type: ignore[return-value]
    return None


def _parse_datetime(value: str | None) -> datetime:
    if not value:
        return datetime.now(timezone.utc)
    return datetime.fromisoformat(value)


# Backward-compatible names. The runtime now treats this as relationship state.
AffinityLevel = RelationshipStage
AffinityContext = RelationshipContext
AffinityState = RelationshipState
AffinityEvent = RelationshipEvent
affinity_label = relationship_label
affinity_guidance = relationship_guidance
affinity_state_to_dict = relationship_state_to_dict
affinity_state_from_dict = relationship_state_from_dict
affinity_event_to_dict = relationship_event_to_dict
affinity_event_from_dict = relationship_event_from_dict
