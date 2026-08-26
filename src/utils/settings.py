import json
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse, urlunparse

API_KEY_FILE = Path("apikey.txt")
MODEL_FILE = Path("model.txt")
BASE_URL_FILE = Path("base_url.txt")
VOICE_CONFIG_FILE = Path("voice_config.json")
DEFAULT_OPENAI_MODEL = "gpt-5.5"
DEFAULT_OPENAI_BASE_URL = "https://api.openai.com/v1"


@dataclass(frozen=True)
class LLMSettings:
    enabled: bool
    api_key: str | None
    api_key_source: str | None
    base_url: str
    model: str
    timeout_seconds: float


@dataclass(frozen=True)
class SpeechSettings:
    enabled: bool
    base_url: str
    ref_audio_path: str | None
    prompt_text: str
    text_lang: str
    prompt_lang: str
    sample_rate: int
    timeout_seconds: float
    fragment_interval: float
    auto_start: bool = False
    project_path: str | None = None
    tts_config_path: str = "GPT_SoVITS/configs/tts_infer.yaml"
    prewarm: bool = True
    startup_timeout_seconds: float = 90.0
    soft_chunk_chars: int = 48
    hard_chunk_chars: int = 80
    min_chunk_chars: int = 16

    @property
    def configured(self) -> bool:
        return self.enabled and bool(self.ref_audio_path)


def load_llm_settings() -> LLMSettings:
    env_key = os.getenv("OPENAI_API_KEY")
    file_key = _read_api_key_file()
    env_model = os.getenv("OPENAI_MODEL")
    file_model = _read_model_file()
    env_base_url = os.getenv("OPENAI_BASE_URL")
    file_base_url = _read_base_url_file()
    return LLMSettings(
        enabled=_as_bool(os.getenv("RAG_COMPANION_LLM_ENABLED")),
        api_key=env_key or file_key,
        api_key_source="环境变量" if env_key else ("apikey.txt" if file_key else None),
        base_url=_normalize_openai_base_url(env_base_url or file_base_url or DEFAULT_OPENAI_BASE_URL),
        model=env_model or file_model or DEFAULT_OPENAI_MODEL,
        timeout_seconds=float(os.getenv("OPENAI_TIMEOUT_SECONDS", "30")),
    )


def load_speech_settings() -> SpeechSettings:
    values = _read_voice_config_file()
    enabled_value = os.getenv("AIMEMORY_TTS_ENABLED")
    enabled = _as_bool(enabled_value) if enabled_value is not None else bool(values.get("enabled"))
    base_url = os.getenv("AIMEMORY_TTS_BASE_URL") or values.get("base_url")
    ref_audio_path = os.getenv("AIMEMORY_TTS_REF_AUDIO_PATH") or values.get("ref_audio_path")
    prompt_text = os.getenv("AIMEMORY_TTS_PROMPT_TEXT") or values.get("prompt_text") or ""
    sample_rate = int(os.getenv("AIMEMORY_TTS_SAMPLE_RATE") or values.get("sample_rate") or 32000)
    timeout_seconds = float(
        os.getenv("AIMEMORY_TTS_TIMEOUT_SECONDS") or values.get("timeout_seconds") or 120
    )
    fragment_interval = float(
        os.getenv("AIMEMORY_TTS_FRAGMENT_INTERVAL")
        or values.get("fragment_interval")
        or 0.15
    )
    startup_timeout_seconds = float(values.get("startup_timeout_seconds") or 90)
    soft_chunk_chars = int(values.get("soft_chunk_chars") or 48)
    hard_chunk_chars = int(values.get("hard_chunk_chars") or 80)
    min_chunk_chars = int(values.get("min_chunk_chars") or 16)
    if not 8000 <= sample_rate <= 192000:
        raise ValueError("Invalid voice configuration: sample_rate is out of range")
    if timeout_seconds <= 0:
        raise ValueError("Invalid voice configuration: timeout_seconds must be positive")
    if not 0.01 <= fragment_interval <= 10:
        raise ValueError("Invalid voice configuration: fragment_interval is out of range")
    if startup_timeout_seconds <= 0:
        raise ValueError("Invalid voice configuration: startup_timeout_seconds must be positive")
    if not 4 <= min_chunk_chars <= soft_chunk_chars <= hard_chunk_chars <= 500:
        raise ValueError("Invalid voice configuration: speech chunk thresholds are inconsistent")
    return SpeechSettings(
        enabled=enabled,
        base_url=_normalize_local_tts_base_url(str(base_url or "http://127.0.0.1:9880")),
        ref_audio_path=str(ref_audio_path).strip() if ref_audio_path else None,
        prompt_text=str(prompt_text).strip(),
        text_lang=str(os.getenv("AIMEMORY_TTS_TEXT_LANG") or values.get("text_lang") or "zh"),
        prompt_lang=str(os.getenv("AIMEMORY_TTS_PROMPT_LANG") or values.get("prompt_lang") or "zh"),
        sample_rate=sample_rate,
        timeout_seconds=timeout_seconds,
        fragment_interval=fragment_interval,
        auto_start=bool(values.get("auto_start")),
        project_path=str(values["project_path"]).strip() if values.get("project_path") else None,
        tts_config_path=str(
            values.get("tts_config_path") or "GPT_SoVITS/configs/tts_infer.yaml"
        ).strip(),
        prewarm=bool(values.get("prewarm", True)),
        startup_timeout_seconds=startup_timeout_seconds,
        soft_chunk_chars=soft_chunk_chars,
        hard_chunk_chars=hard_chunk_chars,
        min_chunk_chars=min_chunk_chars,
    )


def _read_voice_config_file() -> dict[str, object]:
    if not VOICE_CONFIG_FILE.exists():
        return {}
    try:
        value = json.loads(VOICE_CONFIG_FILE.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"Invalid voice configuration: {exc}") from exc
    if not isinstance(value, dict):
        raise ValueError("Invalid voice configuration: root value must be an object")
    return value


def _normalize_local_tts_base_url(base_url: str) -> str:
    url = base_url.strip().rstrip("/")
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or parsed.hostname not in {
        "127.0.0.1",
        "localhost",
        "::1",
    }:
        raise ValueError("GPT-SoVITS base URL must use a loopback host")
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ValueError("GPT-SoVITS base URL contains unsupported components")
    return url


def _as_bool(value: str | None) -> bool:
    return value is not None and value.lower() in {"1", "true", "yes", "on"}


def _read_api_key_file() -> str | None:
    if not API_KEY_FILE.exists():
        return None
    key = _clean_local_value(API_KEY_FILE.read_text(encoding="utf-8"))
    if key in {"replace-with-your-api-key", "你的API Key"}:
        return None
    return key or None


def _read_model_file() -> str | None:
    if not MODEL_FILE.exists():
        return None
    model = _clean_local_value(MODEL_FILE.read_text(encoding="utf-8"))
    return model or None


def _read_base_url_file() -> str | None:
    if not BASE_URL_FILE.exists():
        return None
    base_url = _clean_local_value(BASE_URL_FILE.read_text(encoding="utf-8"))
    return base_url or None


def _clean_local_value(value: str) -> str:
    return value.strip().lstrip("\ufeff").strip()


def _normalize_openai_base_url(base_url: str) -> str:
    url = base_url.strip().rstrip("/")
    parsed = urlparse(url)
    if parsed.scheme in {"http", "https"} and parsed.netloc and parsed.path in {"", "/"}:
        return urlunparse(parsed._replace(path="/v1")).rstrip("/")
    return url


def has_api_key() -> bool:
    return bool(os.getenv("OPENAI_API_KEY") or _read_api_key_file())


def save_api_key(api_key: str) -> None:
    key = api_key.strip()
    if not key:
        raise ValueError("API key cannot be empty.")
    _write_private_value(API_KEY_FILE, key)


def save_model(model: str) -> None:
    model_name = model.strip()
    if not model_name:
        raise ValueError("Model cannot be empty.")
    MODEL_FILE.write_text(model_name, encoding="utf-8")


def save_base_url(base_url: str) -> None:
    url = _normalize_openai_base_url(base_url)
    if not url:
        raise ValueError("Base URL cannot be empty.")
    BASE_URL_FILE.write_text(url, encoding="utf-8")


def _write_private_value(path: Path, value: str) -> None:
    path.write_text(value, encoding="utf-8")
    if os.name == "nt":
        username = os.getenv("USERNAME", "").strip()
        domain = os.getenv("USERDOMAIN", "").strip()
        identity = f"{domain}\\{username}" if domain and username else username
        if identity:
            subprocess.run(
                ["icacls", str(path), "/inheritance:r", "/grant:r", f"{identity}:(F)"],
                capture_output=True,
                check=False,
                text=True,
            )
        return
    try:
        path.chmod(0o600)
    except OSError:
        pass
