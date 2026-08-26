from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator, Protocol
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from openai import OpenAI

from src.core.affinity.models import RelationshipContext
from src.core.memory.models import MemoryRecord
from src.services.generation.context import (
    CURRENT_TRANSCRIPT_MAX_CHARS as CURRENT_TRANSCRIPT_MAX_CHARS,
)
from src.services.generation.context import (
    CURRENT_TRANSCRIPT_MAX_ITEMS as CURRENT_TRANSCRIPT_MAX_ITEMS,
)
from src.services.generation.context import (
    _bounded_current_transcript as _bounded_current_transcript,
)
from src.services.generation.context import (
    _format_current_transcript,
    _format_recent_archives,
    _normalize_current_transcript_messages,
)
from src.utils.settings import LLMSettings

PERSONA_PROMPT_PATH = Path(__file__).resolve().parents[2] / "prompts" / "xiaojing_persona.md"
BASE_INSTRUCTIONS = (
    "你是一个具备长期记忆的中文个性化AI伴侣。"
    "回答应自然、简洁，并优先使用给定长期记忆；"
    "如果记忆不足，不要编造普通事实，但可以按角色设定用模糊熟人语气接住特别经历。"
)
@dataclass(frozen=True)
class TimeContext:
    iso_datetime: str
    date: str
    weekday: str
    period: str
    timezone: str = "Asia/Shanghai"

    @classmethod
    def now(cls) -> "TimeContext":
        current = datetime.now(_beijing_timezone())
        weekdays = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]
        return cls(
            iso_datetime=current.isoformat(),
            date=current.strftime("%Y-%m-%d"),
            weekday=weekdays[current.weekday()],
            period=day_period(current.hour),
        )


def day_period(hour: int) -> str:
    if 5 <= hour < 11:
        return "早上"
    if 11 <= hour < 14:
        return "中午"
    if 14 <= hour < 18:
        return "下午"
    if 18 <= hour < 23:
        return "晚上"
    return "深夜"


def opening_greeting_for_period(period: str) -> str:
    greetings = {
        "早上": "早上好呀。",
        "中午": "中午好。",
        "下午": "下午好呀。",
        "晚上": "晚上好。",
        "深夜": "还没睡啊。",
    }
    return greetings.get(period, "你好呀。")


def _beijing_timezone():
    try:
        return ZoneInfo("Asia/Shanghai")
    except ZoneInfoNotFoundError:
        return timezone(timedelta(hours=8), name="Asia/Shanghai")


class ReplyGenerator(Protocol):
    def generate(
        self,
        message: str,
        memories: list[MemoryRecord],
        affinity_context: RelationshipContext | None = None,
        recent_archives: list[dict[str, object]] | None = None,
        time_context: TimeContext | None = None,
        current_transcript: list[dict[str, str]] | None = None,
    ) -> str:
        ...

    def stream_generate(
        self,
        message: str,
        memories: list[MemoryRecord],
        affinity_context: RelationshipContext | None = None,
        recent_archives: list[dict[str, object]] | None = None,
        time_context: TimeContext | None = None,
        current_transcript: list[dict[str, str]] | None = None,
    ) -> Iterator[str]:
        ...


class TemplateReplyGenerator:
    def generate(
        self,
        message: str,
        memories: list[MemoryRecord],
        affinity_context: RelationshipContext | None = None,
        recent_archives: list[dict[str, object]] | None = None,
        time_context: TimeContext | None = None,
        current_transcript: list[dict[str, str]] | None = None,
    ) -> str:
        if any(token in message for token in ("喜欢你", "喜欢你好久", "我喜欢你")):
            return "……你突然这么认真，我会有点不知道怎么接。[捂脸]\n你先让我缓一下嘛。"
        if any(token in message for token in ("女朋友", "做我女朋友", "男朋友")):
            return "你这也太突然了吧……[捂脸]\n这种事不能一下子催我回答的。"
        if any(token in message for token in ("发生什么了", "怎么变成这样", "你怎么了")):
            return "我刚刚可能有点乱了。[捂脸]\n你别急，我重新好好接。"
        if not memories:
            if "需要长期记住" in message:
                return "嗯，我知道啦。\n这种先不用特地记得很正式吧[捂脸]"
            return "嗯嗯，我在听。\n你继续说就好。"
        if _asks_about_memory(message):
            memory = memories[0]
            return f"我有点印象。\n你之前说过：{memory.content}。[捂脸]"
        return "嗯，我有点印象。\n但我先不乱翻旧账，你继续说现在这个。"

    def stream_generate(
        self,
        message: str,
        memories: list[MemoryRecord],
        affinity_context: RelationshipContext | None = None,
        recent_archives: list[dict[str, object]] | None = None,
        time_context: TimeContext | None = None,
        current_transcript: list[dict[str, str]] | None = None,
    ) -> Iterator[str]:
        yield self.generate(
            message,
            memories,
            affinity_context,
            recent_archives,
            time_context,
            current_transcript,
        )


class OpenAICompatibleReplyGenerator:
    """
    OpenAI official SDK adapter.
    It uses the Responses API for official OpenAI endpoints and Chat Completions
    for third-party OpenAI-compatible gateways that may not implement Responses.
    """

    def __init__(
        self,
        settings: LLMSettings,
        fallback: ReplyGenerator | None = None,
        expose_errors: bool = False,
    ) -> None:
        self.settings = settings
        self.fallback = fallback or TemplateReplyGenerator()
        self.expose_errors = expose_errors
        self.last_error: str | None = None
        self.last_success: bool | None = None
        self._call_info: ContextVar[dict[str, str] | None] = ContextVar(
            f"generation_call_info_{id(self)}",
            default=None,
        )

    def generate(
        self,
        message: str,
        memories: list[MemoryRecord],
        affinity_context: RelationshipContext | None = None,
        recent_archives: list[dict[str, object]] | None = None,
        time_context: TimeContext | None = None,
        current_transcript: list[dict[str, str]] | None = None,
    ) -> str:
        self._begin_call()
        if not self.settings.enabled or not self.settings.api_key:
            self.last_success = False
            self.last_error = "API未启用或未配置Key"
            self._set_call_info(route="template_fallback", outcome="fallback")
            return self.fallback.generate(
                message,
                memories,
                affinity_context,
                recent_archives,
                time_context,
                current_transcript,
            )

        try:
            client = OpenAI(
                api_key=self.settings.api_key,
                base_url=self.settings.base_url,
                timeout=self.settings.timeout_seconds,
            )
            response = self._create_response(
                client,
                message,
                memories,
                affinity_context,
                recent_archives,
                time_context,
                current_transcript,
            )
            self.last_success = True
            self.last_error = None
            self._set_call_info(outcome="success")
            return self._output_text(response)
        except Exception as exc:
            self.last_success = False
            self.last_error = self._format_error(exc)
            self._set_call_info(route="template_fallback", outcome="fallback")
            fallback_reply = self.fallback.generate(
                message,
                memories,
                affinity_context,
                recent_archives,
                time_context,
                current_transcript,
            )
            if self.expose_errors:
                return f"API调用失败，已使用本地模板回复。\n失败原因：{self.last_error}\n\n{fallback_reply}"
            return fallback_reply

    def stream_generate(
        self,
        message: str,
        memories: list[MemoryRecord],
        affinity_context: RelationshipContext | None = None,
        recent_archives: list[dict[str, object]] | None = None,
        time_context: TimeContext | None = None,
        current_transcript: list[dict[str, str]] | None = None,
    ) -> Iterator[str]:
        self._begin_call()
        if not self.settings.enabled or not self.settings.api_key:
            self.last_success = False
            self.last_error = "API未启用或未配置Key"
            self._set_call_info(route="template_fallback", outcome="fallback")
            yield from self._fallback_stream(
                message,
                memories,
                affinity_context,
                recent_archives,
                time_context,
                current_transcript,
            )
            return

        client = OpenAI(
            api_key=self.settings.api_key,
            base_url=self.settings.base_url,
            timeout=self.settings.timeout_seconds,
        )
        errors: list[str] = []
        emitted = False
        for method_name in self._method_order():
            stream = None
            method_emitted = False
            try:
                self._set_call_info(route=method_name)
                stream = self._create_stream(
                    client,
                    method_name,
                    message,
                    memories,
                    affinity_context,
                    recent_archives,
                    time_context,
                    current_transcript,
                )
                for event in stream:
                    delta = _stream_delta(method_name, event)
                    if not delta:
                        continue
                    emitted = True
                    method_emitted = True
                    yield delta
                if not method_emitted:
                    raise RuntimeError("模型未返回文本")
                self.last_success = True
                self.last_error = None
                self._set_call_info(outcome="success")
                return
            except GeneratorExit:
                self.last_success = False
                self.last_error = "生成已由用户取消"
                self._set_call_info(outcome="cancelled")
                raise
            except Exception as exc:
                formatted = self._format_error(exc)
                errors.append(f"{method_name}: {formatted}")
                if emitted:
                    self.last_success = False
                    self.last_error = formatted
                    self._set_call_info(outcome="error")
                    raise RuntimeError(formatted) from exc
            finally:
                close = getattr(stream, "close", None)
                if callable(close):
                    close()

        self.last_success = False
        self.last_error = "；".join(errors)
        self._set_call_info(route="template_fallback", outcome="fallback")
        fallback_reply = self.fallback.generate(
            message,
            memories,
            affinity_context,
            recent_archives,
            time_context,
            current_transcript,
        )
        if self.expose_errors:
            fallback_reply = (
                f"API调用失败，已使用本地模板回复。\n失败原因：{self.last_error}\n\n"
                f"{fallback_reply}"
            )
        yield fallback_reply

    def generation_call_info(self) -> dict[str, str]:
        return dict(self._call_info.get() or {})

    def _begin_call(self) -> None:
        self._call_info.set({"route": "unknown", "outcome": "running"})

    def _set_call_info(self, **changes: str) -> None:
        current = dict(self._call_info.get() or {})
        current.update(changes)
        self._call_info.set(current)

    def _fallback_stream(
        self,
        message: str,
        memories: list[MemoryRecord],
        affinity_context: RelationshipContext | None,
        recent_archives: list[dict[str, object]] | None,
        time_context: TimeContext | None,
        current_transcript: list[dict[str, str]] | None,
    ) -> Iterator[str]:
        stream_generate = getattr(self.fallback, "stream_generate", None)
        if callable(stream_generate):
            yield from stream_generate(
                message,
                memories,
                affinity_context,
                recent_archives,
                time_context,
                current_transcript,
            )
            return
        yield self.fallback.generate(
            message,
            memories,
            affinity_context,
            recent_archives,
            time_context,
            current_transcript,
        )

    def _create_stream(
        self,
        client: OpenAI,
        method_name: str,
        message: str,
        memories: list[MemoryRecord],
        affinity_context: RelationshipContext | None,
        recent_archives: list[dict[str, object]] | None,
        time_context: TimeContext | None,
        current_transcript: list[dict[str, str]] | None,
    ) -> object:
        instructions = self._instructions(affinity_context)
        input_text = self._input(message, memories, recent_archives, time_context, current_transcript)
        if method_name == "responses":
            return client.responses.create(
                model=self.settings.model,
                instructions=instructions,
                input=input_text,
                stream=True,
            )
        chat_context = input_text
        if current_transcript:
            chat_context = self._input(
                None,
                memories,
                recent_archives,
                time_context,
                None,
            )
        return client.chat.completions.create(
            model=self.settings.model,
            messages=self._messages(instructions, chat_context, message, current_transcript),
            stream=True,
        )

    def _create_response(
        self,
        client: OpenAI,
        message: str,
        memories: list[MemoryRecord],
        affinity_context: RelationshipContext | None,
        recent_archives: list[dict[str, object]] | None,
        time_context: TimeContext | None,
        current_transcript: list[dict[str, str]] | None,
    ) -> object:
        instructions = self._instructions(affinity_context)
        input_text = self._input(message, memories, recent_archives, time_context, current_transcript)
        errors: list[str] = []

        for method_name in self._method_order():
            try:
                self._set_call_info(route=method_name)
                if method_name == "responses":
                    return client.responses.create(
                        model=self.settings.model,
                        instructions=instructions,
                        input=input_text,
                    )
                chat_context = input_text
                if current_transcript:
                    chat_context = self._input(
                        None,
                        memories,
                        recent_archives,
                        time_context,
                        None,
                    )
                return client.chat.completions.create(
                    model=self.settings.model,
                    messages=self._messages(instructions, chat_context, message, current_transcript),
                )
            except Exception as exc:
                errors.append(f"{method_name}: {self._format_error(exc)}")

        raise RuntimeError("；".join(errors))

    def _method_order(self) -> tuple[str, str]:
        if "api.openai.com" in self.settings.base_url:
            return ("responses", "chat")
        return ("chat", "responses")

    def _format_error(self, exc: Exception) -> str:
        status_code = getattr(exc, "status_code", None)
        response = getattr(exc, "response", None)
        if status_code is None and response is not None:
            status_code = getattr(response, "status_code", None)

        if status_code is not None:
            if status_code == 401:
                return (
                    "401 Unauthorized：OpenAI 拒绝当前 API Key。"
                    "请确认 apikey.txt 或 OPENAI_API_KEY 中的 Key 是平台新建且未失效的 API Key。"
                )
            if status_code == 429:
                return "429 Too Many Requests：请求过多、额度不足或速率受限。"
            detail = self._extract_error_detail(exc)
            status_label = f"{status_code} {getattr(response, 'reason_phrase', '')}".strip()
            return f"{status_label}：{detail}" if detail else status_label
        return str(exc)

    @staticmethod
    def _extract_error_detail(exc: Exception) -> str:
        for candidate in (getattr(exc, "body", None), getattr(exc, "response", None)):
            detail = _message_from_error_payload(candidate)
            if detail:
                return detail
        return str(exc)

    @staticmethod
    def _instructions(affinity_context: RelationshipContext | None = None) -> str:
        persona_prompt = _load_persona_prompt()
        parts = [BASE_INSTRUCTIONS]
        if persona_prompt:
            parts.append(persona_prompt)
        if affinity_context is not None:
            parts.append(
                "当前关系状态："
                f"{affinity_context.label}。\n"
                f"口吻边界：{affinity_context.guidance}\n"
                "这是隐藏的生成约束，不要在回复里提到关系状态、分数、等级或系统状态。"
            )
        return "\n\n".join(parts)

    @staticmethod
    def _input(
        message: str | None,
        memories: list[MemoryRecord],
        recent_archives: list[dict[str, object]] | None = None,
        time_context: TimeContext | None = None,
        current_transcript: list[dict[str, str]] | None = None,
    ) -> str:
        memory_context = "\n".join(
            f"- [{memory.kind}] {memory.content}" for memory in memories
        ) or "无可用长期记忆"
        parts = [f"长期记忆：\n{memory_context}"]
        if time_context is not None:
            parts.append(
                "当前时间锚点：\n"
                f"- 时区：{time_context.timezone}\n"
                f"- 当前时间：{time_context.iso_datetime}\n"
                f"- 日期：{time_context.date} {time_context.weekday}\n"
                f"- 当前时段：{time_context.period}\n"
                "使用这些信息判断刚才、昨天、一年前等相对时间；不要在回复里说系统提供了时间。"
            )
        if recent_archives:
            parts.append(_format_recent_archives(recent_archives))
        if current_transcript:
            parts.append(_format_current_transcript(current_transcript))
        if message is not None:
            parts.append(f"用户当前输入：{message}")
        return "\n\n".join(parts)

    @staticmethod
    def _output_text(response: object) -> str:
        if isinstance(response, str):
            return response.strip()
        if isinstance(response, dict):
            choices = response.get("choices")
            if isinstance(choices, list) and choices:
                message = choices[0].get("message", {}) if isinstance(choices[0], dict) else {}
                content = message.get("content") if isinstance(message, dict) else None
                if isinstance(content, str) and content.strip():
                    return content.strip()
            output_text = response.get("output_text")
            if isinstance(output_text, str) and output_text.strip():
                return output_text.strip()
        output_text = getattr(response, "output_text", None)
        if isinstance(output_text, str) and output_text.strip():
            return output_text.strip()
        choices = getattr(response, "choices", None)
        if isinstance(choices, list) and choices:
            first_choice = choices[0]
            choice_message = getattr(first_choice, "message", None)
            content = getattr(choice_message, "content", None)
            if isinstance(content, str) and content.strip():
                return content.strip()
        return str(response).strip()

    @staticmethod
    def _messages(
        instructions: str,
        input_text: str,
        message: str,
        current_transcript: list[dict[str, str]] | None = None,
    ) -> list[dict[str, str]]:
        messages = [{"role": "system", "content": instructions}]
        if current_transcript:
            messages.append({"role": "system", "content": input_text})
            messages.append(
                {
                    "role": "system",
                    "content": (
                        "下面是本轮页面刚刚发生的真实对话。"
                        "这些消息按时间顺序发生；如果最后一条 assistant 是小景的启动问候，"
                        "用户随后回复问候时，应理解为用户在回应小景，不要再次重复同样问候。"
                    ),
                }
            )
            messages.extend(_normalize_current_transcript_messages(current_transcript))
            messages.append(
                {
                    "role": "system",
                    "content": "结合长期记忆、当前时间和上面的本轮对话，自然回复用户下一句。",
                }
            )
        messages.append({"role": "user", "content": input_text if not current_transcript else message})
        return messages


def _load_persona_prompt() -> str:
    try:
        return PERSONA_PROMPT_PATH.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def _asks_about_memory(message: str) -> bool:
    return any(
        token in message
        for token in (
            "我喜欢什么",
            "我不喜欢什么",
            "你记得我",
            "还记得我",
            "我之前说过",
            "我说过什么",
        )
    )


def _message_from_error_payload(payload: Any) -> str:
    if isinstance(payload, dict):
        error = payload.get("error")
        if isinstance(error, dict):
            message = error.get("message")
            if isinstance(message, str):
                return message
        message = payload.get("message")
        if isinstance(message, str):
            return message
    text = getattr(payload, "text", None)
    if isinstance(text, str) and text.strip():
        return text.strip()
    return ""


def _stream_delta(method_name: str, event: object) -> str:
    if method_name == "responses":
        event_type = (
            event.get("type") if isinstance(event, dict) else getattr(event, "type", None)
        )
        if event_type != "response.output_text.delta":
            return ""
        delta = event.get("delta") if isinstance(event, dict) else getattr(event, "delta", None)
        return delta if isinstance(delta, str) else ""

    choices = event.get("choices") if isinstance(event, dict) else getattr(event, "choices", None)
    if not isinstance(choices, list) or not choices:
        return ""
    first = choices[0]
    delta = first.get("delta") if isinstance(first, dict) else getattr(first, "delta", None)
    content = delta.get("content") if isinstance(delta, dict) else getattr(delta, "content", None)
    return content if isinstance(content, str) else ""
