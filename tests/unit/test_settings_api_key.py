import json
from pathlib import Path

import pytest

from src.utils import settings


def test_save_and_detect_api_key(monkeypatch, tmp_path: Path) -> None:
    key_file = tmp_path / "apikey.txt"
    monkeypatch.setattr(settings, "API_KEY_FILE", key_file)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    assert settings.has_api_key() is False
    settings.save_api_key("test-key")

    assert settings.has_api_key() is True
    assert key_file.read_text(encoding="utf-8") == "test-key"


def test_save_and_load_model(monkeypatch, tmp_path: Path) -> None:
    model_file = tmp_path / "model.txt"
    monkeypatch.setattr(settings, "MODEL_FILE", model_file)
    monkeypatch.delenv("OPENAI_MODEL", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    assert settings.load_llm_settings().model == settings.DEFAULT_OPENAI_MODEL

    settings.save_model("gpt-5.5")

    assert settings.load_llm_settings().model == "gpt-5.5"
    assert model_file.read_text(encoding="utf-8") == "gpt-5.5"


def test_save_and_load_base_url(monkeypatch, tmp_path: Path) -> None:
    base_url_file = tmp_path / "base_url.txt"
    monkeypatch.setattr(settings, "BASE_URL_FILE", base_url_file)
    monkeypatch.delenv("OPENAI_BASE_URL", raising=False)

    assert settings.load_llm_settings().base_url == settings.DEFAULT_OPENAI_BASE_URL

    settings.save_base_url("https://api.sailapi.top/")

    assert settings.load_llm_settings().base_url == "https://api.sailapi.top/v1"
    assert base_url_file.read_text(encoding="utf-8") == "https://api.sailapi.top/v1"


def test_load_speech_settings_from_local_json(monkeypatch, tmp_path: Path) -> None:
    config_file = tmp_path / "voice_config.json"
    config_file.write_text(
        json.dumps(
            {
                "enabled": True,
                "base_url": "http://localhost:9880/",
                "ref_audio_path": "E:/voice/reference.wav",
                "prompt_text": "参考文本。",
                "sample_rate": 32000,
                "auto_start": True,
                "project_path": "E:/GPT-SoVITS",
                "startup_timeout_seconds": 45,
                "min_chunk_chars": 12,
                "soft_chunk_chars": 36,
                "hard_chunk_chars": 72,
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(settings, "VOICE_CONFIG_FILE", config_file)

    loaded = settings.load_speech_settings()

    assert loaded.configured is True
    assert loaded.base_url == "http://localhost:9880"
    assert loaded.ref_audio_path == "E:/voice/reference.wav"
    assert loaded.prompt_text == "参考文本。"
    assert loaded.auto_start is True
    assert loaded.project_path == "E:/GPT-SoVITS"
    assert loaded.startup_timeout_seconds == 45
    assert (loaded.min_chunk_chars, loaded.soft_chunk_chars, loaded.hard_chunk_chars) == (
        12,
        36,
        72,
    )


def test_speech_environment_overrides_file_and_rejects_remote_host(
    monkeypatch, tmp_path: Path
) -> None:
    config_file = tmp_path / "voice_config.json"
    config_file.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(settings, "VOICE_CONFIG_FILE", config_file)
    monkeypatch.setenv("AIMEMORY_TTS_ENABLED", "true")
    monkeypatch.setenv("AIMEMORY_TTS_REF_AUDIO_PATH", "reference.wav")
    monkeypatch.setenv("AIMEMORY_TTS_BASE_URL", "https://example.com:9880")

    with pytest.raises(ValueError, match="loopback"):
        settings.load_speech_settings()


def test_speech_settings_reject_invalid_audio_values(monkeypatch, tmp_path: Path) -> None:
    config_file = tmp_path / "voice_config.json"
    config_file.write_text('{"sample_rate": 1}', encoding="utf-8")
    monkeypatch.setattr(settings, "VOICE_CONFIG_FILE", config_file)

    with pytest.raises(ValueError, match="sample_rate"):
        settings.load_speech_settings()


def test_speech_settings_reject_inconsistent_chunk_thresholds(
    monkeypatch, tmp_path: Path
) -> None:
    config_file = tmp_path / "voice_config.json"
    config_file.write_text(
        '{"min_chunk_chars": 40, "soft_chunk_chars": 20, "hard_chunk_chars": 80}',
        encoding="utf-8",
    )
    monkeypatch.setattr(settings, "VOICE_CONFIG_FILE", config_file)

    with pytest.raises(ValueError, match="thresholds"):
        settings.load_speech_settings()
