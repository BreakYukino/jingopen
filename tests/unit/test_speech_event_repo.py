import json

from src.storage.relational.speech_event_repo import SpeechEventRepository


def test_speech_metrics_are_content_free_and_summarized(tmp_path) -> None:
    repo = SpeechEventRepository(tmp_path / "speech_events.jsonl")
    repo.record(
        {
            "outcome": "success",
            "first_audio_ms": 400.0,
            "duration_ms": 900.0,
            "audio_bytes": 32000,
            "attempt": 0,
        }
    )
    repo.record(
        {
            "outcome": "success",
            "first_audio_ms": 600.0,
            "duration_ms": 1200.0,
            "audio_bytes": 48000,
            "attempt": 1,
        }
    )

    summary = repo.summary()

    assert summary["sample_size"] == 2
    assert summary["outcomes"] == {"success": 2}
    assert summary["average_first_audio_ms"] == 500.0
    assert summary["p50_first_audio_ms"] in {400.0, 600.0}
    assert summary["p95_first_audio_ms"] == 600.0
    payload = (tmp_path / "speech_events.jsonl").read_text(encoding="utf-8")
    assert "你好" not in payload
    assert all("speech_event_id" in item for item in map(json.loads, payload.splitlines()))


def test_speech_metrics_ignore_corrupt_lines(tmp_path) -> None:
    path = tmp_path / "speech_events.jsonl"
    path.write_text('{"outcome":"cancelled"}\nnot-json\n', encoding="utf-8")

    assert SpeechEventRepository(path).summary()["outcomes"] == {"cancelled": 1}
