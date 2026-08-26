import json

import httpx
import pytest

from src.services.speech.gptsovits import (
    GPTSoVITSSpeechService,
    SpeechBusyError,
    SpeechNotConfiguredError,
    SpeechUnavailableError,
)
from src.utils.settings import SpeechSettings


def speech_settings(**overrides) -> SpeechSettings:
    values = {
        "enabled": True,
        "base_url": "http://127.0.0.1:9880",
        "ref_audio_path": "E:/voice/reference.wav",
        "prompt_text": "参考文本。",
        "text_lang": "zh",
        "prompt_lang": "zh",
        "sample_rate": 32000,
        "timeout_seconds": 30.0,
        "fragment_interval": 0.15,
    }
    values.update(overrides)
    return SpeechSettings(**values)


def service_with_handler(handler, **settings_overrides) -> GPTSoVITSSpeechService:
    transport = httpx.MockTransport(handler)
    return GPTSoVITSSpeechService(
        speech_settings(**settings_overrides),
        client_factory=lambda timeout: httpx.Client(transport=transport, timeout=timeout),
    )


def test_streams_raw_pcm_with_gptsovits_contract() -> None:
    captured = {}
    events = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.update(json.loads(request.content))
        return httpx.Response(
            200,
            headers={
                "Content-Type": "audio/raw",
                "X-Audio-Sample-Rate": "44100",
                "X-Audio-Format": "s16le",
                "X-Request-ID": "upstream-request",
            },
            content=b"\x01\x00\x02\x00",
        )

    transport = httpx.MockTransport(handler)
    service = GPTSoVITSSpeechService(
        speech_settings(),
        client_factory=lambda timeout: httpx.Client(transport=transport, timeout=timeout),
        event_sink=events.append,
    )
    stream = service.open_stream("你好。", "turn-1", 1)

    assert b"".join(stream.iter_bytes()) == b"\x01\x00\x02\x00"
    assert captured["text"] == "你好。"
    assert captured["streaming_mode"] is True
    assert captured["media_type"] == "raw"
    assert captured["ref_audio_path"] == "E:/voice/reference.wav"
    assert captured["request_id"] == "xiaojing_turn-1_1"
    assert stream.sample_rate == 44100
    assert stream.upstream_request_id == "upstream-request"
    assert service.status["busy"] is False
    assert service.status["last_success"] is not None
    assert service.status["sample_rate"] == 44100
    assert events[0]["outcome"] == "success"
    assert events[0]["audio_bytes"] == 4
    assert events[0]["attempt"] == 1
    assert events[0]["turn_id"] == "turn-1"


def test_rejects_parallel_synthesis_until_stream_closes() -> None:
    service = service_with_handler(
        lambda request: httpx.Response(200, headers={"Content-Type": "audio/raw"}, content=b"pcm")
    )
    first = service.open_stream("第一句。")

    with pytest.raises(SpeechBusyError):
        service.open_stream("第二句。")

    first.close()
    assert service.status["busy"] is False


def test_disabled_or_incomplete_configuration_is_rejected() -> None:
    service = service_with_handler(lambda request: httpx.Response(200), enabled=False)
    with pytest.raises(SpeechNotConfiguredError):
        service.open_stream("你好")


def test_non_audio_upstream_response_is_rejected_and_unlocks() -> None:
    service = service_with_handler(
        lambda request: httpx.Response(
            200,
            headers={"Content-Type": "application/json"},
            json={"message": "bad request"},
        )
    )

    with pytest.raises(SpeechUnavailableError, match="non-audio"):
        service.open_stream("你好")

    assert service.status["busy"] is False
    assert "non-audio" in str(service.status["last_error"])


def test_upstream_connection_error_is_sanitized() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("private upstream detail", request=request)

    service = service_with_handler(handler)

    with pytest.raises(SpeechUnavailableError, match="ConnectError"):
        service.open_stream("你好")

    assert "private upstream detail" not in str(service.status["last_error"])


def test_empty_audio_stream_is_reported_and_unlocks() -> None:
    service = service_with_handler(
        lambda request: httpx.Response(200, headers={"Content-Type": "audio/raw"}, content=b"")
    )
    stream = service.open_stream("你好")

    with pytest.raises(SpeechUnavailableError, match="empty audio"):
        list(stream.iter_bytes())

    assert service.status["busy"] is False
