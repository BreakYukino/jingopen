from __future__ import annotations

from collections.abc import Iterator
from datetime import datetime, timezone
from threading import Lock
from time import perf_counter
from typing import Callable
from uuid import uuid4

import httpx

from src.utils.settings import SpeechSettings


class SpeechServiceError(RuntimeError):
    """Base error for the local speech service."""


class SpeechNotConfiguredError(SpeechServiceError):
    pass


class SpeechBusyError(SpeechServiceError):
    pass


class SpeechUnavailableError(SpeechServiceError):
    pass


class SpeechStream:
    def __init__(
        self,
        client: httpx.Client,
        response: httpx.Response,
        release: Callable[[dict[str, object]], None],
        started_at: float,
        connect_ms: float,
        turn_id: str | None,
        attempt: int,
        fallback_sample_rate: int,
    ) -> None:
        self._client = client
        self._response = response
        self._release = release
        self._started_at = started_at
        self._connect_ms = connect_ms
        self._turn_id = turn_id
        self._attempt = attempt
        self._closed = False
        self._completed = False
        self._audio_bytes = 0
        self._first_audio_ms: float | None = None
        self.sample_rate = _positive_int_header(
            response.headers.get("X-Audio-Sample-Rate"), fallback_sample_rate
        )
        self.audio_format = response.headers.get("X-Audio-Format", "s16le")
        self.upstream_request_id = response.headers.get("X-Request-ID")

    def iter_bytes(self) -> Iterator[bytes]:
        received_bytes = 0
        try:
            for chunk in self._response.iter_bytes():
                if chunk:
                    received_bytes += len(chunk)
                    self._audio_bytes += len(chunk)
                    if self._first_audio_ms is None:
                        self._first_audio_ms = round((perf_counter() - self._started_at) * 1000, 3)
                    yield chunk
            if received_bytes == 0:
                raise SpeechUnavailableError("GPT-SoVITS returned an empty audio stream")
            self._completed = True
        except Exception as exc:
            error = str(exc) if isinstance(exc, SpeechServiceError) else type(exc).__name__
            self.close(error=error)
            raise
        finally:
            self.close()

    def close(self, error: str | None = None) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            self._response.close()
        finally:
            try:
                self._client.close()
            finally:
                outcome = "success" if self._completed and error is None else (
                    "error" if error else "cancelled"
                )
                self._release(
                    {
                        "outcome": outcome,
                        "turn_id": self._turn_id,
                        "attempt": self._attempt,
                        "connect_ms": self._connect_ms,
                        "first_audio_ms": self._first_audio_ms,
                        "duration_ms": round((perf_counter() - self._started_at) * 1000, 3),
                        "audio_bytes": self._audio_bytes,
                        "sample_rate": self.sample_rate,
                        "error": error,
                    }
                )


class GPTSoVITSSpeechService:
    def __init__(
        self,
        settings: SpeechSettings,
        client_factory: Callable[[httpx.Timeout], httpx.Client] | None = None,
        event_sink: Callable[[dict[str, object]], object] | None = None,
    ) -> None:
        self.settings = settings
        self._client_factory = client_factory or (
            lambda timeout: httpx.Client(timeout=timeout, trust_env=False)
        )
        self._request_lock = Lock()
        self._status_lock = Lock()
        self._event_sink = event_sink
        self.last_success: str | None = None
        self.last_error: str | None = None
        self.detected_sample_rate: int | None = None

    @property
    def status(self) -> dict[str, object]:
        with self._status_lock:
            return {
                "provider": "gpt-sovits",
                "enabled": self.settings.enabled,
                "configured": self.settings.configured,
                "sample_rate": self.detected_sample_rate or self.settings.sample_rate,
                "sample_rate_source": "upstream" if self.detected_sample_rate else "configured_fallback",
                "busy": self._request_lock.locked(),
                "last_success": self.last_success,
                "last_error": self.last_error,
            }

    def open_stream(self, text: str, turn_id: str | None = None, attempt: int = 0) -> SpeechStream:
        started_at = perf_counter()
        if not self.settings.configured:
            raise SpeechNotConfiguredError("Speech synthesis is not configured")
        if not self._request_lock.acquire(blocking=False):
            raise SpeechBusyError("Speech synthesizer is busy")

        client: httpx.Client | None = None
        response: httpx.Response | None = None
        try:
            timeout = httpx.Timeout(self.settings.timeout_seconds, connect=5.0)
            client = self._client_factory(timeout)
            request = client.build_request(
                "POST",
                f"{self.settings.base_url}/tts",
                json={
                    "text": text.strip(),
                    "text_lang": self.settings.text_lang,
                    "ref_audio_path": self.settings.ref_audio_path,
                    "prompt_text": self.settings.prompt_text,
                    "prompt_lang": self.settings.prompt_lang,
                    "text_split_method": "cut5",
                    "batch_size": 1,
                    "split_bucket": False,
                    "fragment_interval": self.settings.fragment_interval,
                    "media_type": "raw",
                    "streaming_mode": True,
                    "parallel_infer": True,
                    "request_id": f"xiaojing_{turn_id or uuid4().hex}_{attempt}",
                },
            )
            response = client.send(request, stream=True)
            if response.status_code != 200:
                raise SpeechUnavailableError(
                    f"GPT-SoVITS returned HTTP {response.status_code}"
                )
            content_type = response.headers.get("content-type", "").lower()
            if not content_type.startswith("audio/"):
                raise SpeechUnavailableError("GPT-SoVITS returned a non-audio response")
            connect_ms = round((perf_counter() - started_at) * 1000, 3)
            return SpeechStream(
                client,
                response,
                self._release,
                started_at,
                connect_ms,
                turn_id,
                attempt,
                self.settings.sample_rate,
            )
        except SpeechServiceError as exc:
            if response is not None:
                response.close()
            if client is not None:
                client.close()
            self._release_failure(started_at, turn_id, attempt, str(exc))
            raise
        except (httpx.HTTPError, OSError) as exc:
            if response is not None:
                response.close()
            if client is not None:
                client.close()
            message = f"GPT-SoVITS unavailable: {type(exc).__name__}"
            self._release_failure(started_at, turn_id, attempt, message)
            raise SpeechUnavailableError(message) from exc

    def _release_failure(
        self,
        started_at: float,
        turn_id: str | None,
        attempt: int,
        error: str,
    ) -> None:
        self._release(
            {
                "outcome": "error",
                "turn_id": turn_id,
                "attempt": attempt,
                "connect_ms": None,
                "first_audio_ms": None,
                "duration_ms": round((perf_counter() - started_at) * 1000, 3),
                "audio_bytes": 0,
                "sample_rate": None,
                "error": error,
            }
        )

    def _release(self, event: dict[str, object]) -> None:
        success = event.get("outcome") == "success"
        error = str(event.get("error") or "") or None
        with self._status_lock:
            if success:
                self.last_success = datetime.now(timezone.utc).isoformat()
                self.last_error = None
                if isinstance(event.get("sample_rate"), int):
                    self.detected_sample_rate = int(event["sample_rate"])
            elif error:
                self.last_error = error
        if self._request_lock.locked():
            self._request_lock.release()
        if self._event_sink is not None:
            try:
                self._event_sink({key: value for key, value in event.items() if value is not None})
            except OSError:
                pass


def _positive_int_header(value: str | None, fallback: int) -> int:
    try:
        parsed = int(value or "")
    except ValueError:
        return fallback
    return parsed if parsed > 0 else fallback
