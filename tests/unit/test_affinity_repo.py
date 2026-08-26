import json

from src.storage.relational.affinity_repo import RelationshipStateRepository


def test_relationship_state_defaults_to_twenty(tmp_path) -> None:
    repo = RelationshipStateRepository(tmp_path)

    state = repo.get_state("live2d_user")

    assert state.stage == "new"
    assert state.label == "熟人安全"
    assert state.affinity == 20
    assert state.trust == 20
    assert state.stability == 20


def test_relationship_delta_is_limited_per_turn_and_bounds(tmp_path) -> None:
    repo = RelationshipStateRepository(tmp_path)

    event = repo.apply_delta("u1", "s1", 9, "复盘确认", ["manual_adjustment"])
    assert event.delta == 2
    assert event.affinity_before == 20
    assert event.affinity_after == 22
    state = repo.get_state("u1")
    assert state.affinity == 22
    assert state.trust == 22
    assert state.stability == 22

    low_repo = RelationshipStateRepository(tmp_path / "low")
    for _ in range(20):
        low_repo.apply_delta("u1", "s1", -2, "复盘确认", ["manual_adjustment"])
    assert low_repo.get_state("u1").affinity >= 0


def test_relationship_session_net_delta_is_limited(tmp_path) -> None:
    repo = RelationshipStateRepository(tmp_path)

    deltas = [
        repo.apply_delta("u1", "s1", 2, "复盘确认", ["manual_adjustment"]).delta,
        repo.apply_delta("u1", "s1", 2, "复盘确认", ["manual_adjustment"]).delta,
        repo.apply_delta("u1", "s1", 2, "复盘确认", ["manual_adjustment"]).delta,
    ]

    assert deltas == [2, 2, 1]
    assert repo.get_state("u1").session_net_delta == 5


def test_relationship_review_event_updates_state(tmp_path) -> None:
    repo = RelationshipStateRepository(tmp_path)

    event = repo.apply_delta(
        "u1",
        "s1",
        1,
        "对话复盘确认好感变化",
        ["manual_adjustment"],
    )

    assert event.source == "manual_dialogue_iteration"
    assert repo.get_state("u1").affinity == 21
    events_path = tmp_path / "u1.events.jsonl"
    rows = [json.loads(line) for line in events_path.read_text(encoding="utf-8").splitlines()]
    assert len(rows) == 1
    assert rows[-1]["source"] == "manual_dialogue_iteration"
    assert rows[-1]["affinity_before"] == 20
    assert rows[-1]["affinity_after"] == 21
    assert rows[-1]["score_before"] == 20
    assert rows[-1]["score_after"] == 21


def test_relationship_event_can_record_explicit_review_source(tmp_path) -> None:
    repo = RelationshipStateRepository(tmp_path)

    event = repo.apply_delta(
        "u1",
        "s1",
        -1,
        "归档复盘确认关系压力",
        ["archive_review"],
        source="archive_review",
    )

    assert event.source == "archive_review"
