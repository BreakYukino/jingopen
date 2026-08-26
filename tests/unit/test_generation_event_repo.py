import json

from src.storage.relational.generation_event_repo import GenerationEventRepository


def test_generation_event_summary_aggregates_routes_outcomes_and_latency(tmp_path) -> None:
    repo = GenerationEventRepository(tmp_path / "generation_events.jsonl")
    repo.record(
        {
            "route": "responses",
            "outcome": "success",
            "first_token_ms": 10,
            "duration_ms": 30,
        }
    )
    repo.record(
        {
            "route": "chat",
            "outcome": "error",
            "first_token_ms": 20,
            "duration_ms": 50,
        }
    )

    summary = repo.summary()

    assert summary["sample_size"] == 2
    assert summary["outcomes"] == {"success": 1, "error": 1}
    assert summary["routes"] == {"responses": 1, "chat": 1}
    assert summary["average_first_token_ms"] == 15
    assert summary["average_duration_ms"] == 40
    assert len(summary["latest"]) == 2


def test_generation_event_reader_skips_malformed_lines(tmp_path) -> None:
    path = tmp_path / "generation_events.jsonl"
    path.write_text('{"route":"chat","outcome":"success"}\nnot-json\n', encoding="utf-8")

    events = GenerationEventRepository(path).recent()

    assert events == [{"route": "chat", "outcome": "success"}]


def test_generation_event_record_contains_no_unrequested_content(tmp_path) -> None:
    path = tmp_path / "generation_events.jsonl"
    repo = GenerationEventRepository(path)

    repo.record({"route": "chat", "outcome": "success", "output_chars": 4})

    payload = json.loads(path.read_text(encoding="utf-8"))
    assert set(payload) == {"generation_id", "created_at", "route", "outcome", "output_chars"}
