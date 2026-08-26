from zoneinfo import ZoneInfoNotFoundError

from src.core.affinity.models import RelationshipContext
from src.core.memory.models import MemoryRecord
from src.services.generation.generator import (
    OpenAICompatibleReplyGenerator,
    TimeContext,
    _bounded_current_transcript,
    _format_recent_archives,
    day_period,
    opening_greeting_for_period,
)
from src.utils.settings import LLMSettings


def test_generator_falls_back_when_disabled() -> None:
    generator = OpenAICompatibleReplyGenerator(
        LLMSettings(
            enabled=False,
            api_key="fake",
            api_key_source="test",
            base_url="https://example.com/v1",
            model="fake-model",
            timeout_seconds=1,
        )
    )

    reply = generator.generate("我喜欢什么？", [MemoryRecord("m1", "u1", "preference", "我喜欢咖啡")])

    assert "我喜欢咖啡" in reply
    assert generator.generation_call_info() == {
        "route": "template_fallback",
        "outcome": "fallback",
    }


def test_generator_streams_responses_api_deltas_and_closes_stream(monkeypatch) -> None:
    captured = {}

    class FakeStream:
        def __init__(self) -> None:
            self.closed = False

        def __iter__(self):
            yield {"type": "response.output_text.delta", "delta": "你"}
            yield {"type": "response.output_text.delta", "delta": "好"}
            yield {"type": "response.completed"}

        def close(self) -> None:
            self.closed = True

    stream = FakeStream()

    class FakeResponses:
        def create(self, **kwargs):
            captured.update(kwargs)
            return stream

    class FakeOpenAI:
        def __init__(self, **kwargs):
            self.responses = FakeResponses()

    monkeypatch.setattr("src.services.generation.generator.OpenAI", FakeOpenAI)
    generator = OpenAICompatibleReplyGenerator(
        LLMSettings(
            enabled=True,
            api_key="fake",
            api_key_source="test",
            base_url="https://api.openai.com/v1",
            model="fake-model",
            timeout_seconds=1,
        )
    )

    chunks = list(generator.stream_generate("你好", []))

    assert chunks == ["你", "好"]
    assert captured["stream"] is True
    assert stream.closed is True
    assert generator.last_success is True
    assert generator.last_error is None
    assert generator.generation_call_info() == {"route": "responses", "outcome": "success"}


def test_generator_streams_chat_completion_deltas(monkeypatch) -> None:
    captured = {}

    class FakeChatCompletions:
        def create(self, **kwargs):
            captured.update(kwargs)
            return iter(
                [
                    {"choices": [{"delta": {"content": "我"}}]},
                    {"choices": [{"delta": {"content": "在"}}]},
                    {"choices": [{"delta": {}}]},
                ]
            )

    class FakeChat:
        def __init__(self):
            self.completions = FakeChatCompletions()

    class FakeOpenAI:
        def __init__(self, **kwargs):
            self.chat = FakeChat()

    monkeypatch.setattr("src.services.generation.generator.OpenAI", FakeOpenAI)
    generator = OpenAICompatibleReplyGenerator(
        LLMSettings(
            enabled=True,
            api_key="fake",
            api_key_source="test",
            base_url="https://example.com/v1",
            model="fake-model",
            timeout_seconds=1,
        )
    )

    assert list(generator.stream_generate("你好", [])) == ["我", "在"]
    assert captured["stream"] is True
    assert generator.last_success is True
    assert generator.generation_call_info() == {"route": "chat", "outcome": "success"}


def test_generator_closes_upstream_stream_when_consumer_cancels(monkeypatch) -> None:
    class FakeStream:
        def __init__(self) -> None:
            self.closed = False

        def __iter__(self):
            yield {"type": "response.output_text.delta", "delta": "第一段"}
            yield {"type": "response.output_text.delta", "delta": "不应继续"}

        def close(self) -> None:
            self.closed = True

    stream = FakeStream()

    class FakeResponses:
        def create(self, **kwargs):
            return stream

    class FakeOpenAI:
        def __init__(self, **kwargs):
            self.responses = FakeResponses()

    monkeypatch.setattr("src.services.generation.generator.OpenAI", FakeOpenAI)
    generator = OpenAICompatibleReplyGenerator(
        LLMSettings(
            enabled=True,
            api_key="fake",
            api_key_source="test",
            base_url="https://api.openai.com/v1",
            model="fake-model",
            timeout_seconds=1,
        )
    )
    chunks = generator.stream_generate("你好", [])

    assert next(chunks) == "第一段"
    chunks.close()

    assert stream.closed is True
    assert generator.last_success is False
    assert generator.last_error == "生成已由用户取消"
    assert generator.generation_call_info() == {"route": "responses", "outcome": "cancelled"}


def test_generator_fallback_does_not_dump_memories_for_generic_chat() -> None:
    generator = OpenAICompatibleReplyGenerator(
        LLMSettings(
            enabled=False,
            api_key="fake",
            api_key_source="test",
            base_url="https://example.com/v1",
            model="fake-model",
            timeout_seconds=1,
        )
    )

    reply = generator.generate(
        "你好小景",
        [
            MemoryRecord("m1", "u1", "preference", "我喜欢你，小景同学"),
            MemoryRecord("m2", "u1", "preference", "就是你知不知道我喜欢你好久了"),
        ],
    )

    assert " | " not in reply
    assert "我喜欢你，小景同学" not in reply
    assert "知不知道我喜欢你好久了" not in reply


def test_generator_parses_openai_responses_output(monkeypatch) -> None:
    class FakeResponses:
        def create(self, **kwargs):
            self.kwargs = kwargs
            return type("FakeResponse", (), {"output_text": "你之前说过你喜欢咖啡。"})()

    class FakeOpenAI:
        def __init__(self, **kwargs):
            self.kwargs = kwargs
            self.responses = FakeResponses()

    monkeypatch.setattr("src.services.generation.generator.OpenAI", FakeOpenAI)
    generator = OpenAICompatibleReplyGenerator(
        LLMSettings(
            enabled=True,
            api_key="fake",
            api_key_source="test",
            base_url="https://example.com/v1",
            model="fake-model",
            timeout_seconds=1,
        )
    )

    reply = generator.generate("我喜欢什么？", [MemoryRecord("m1", "u1", "preference", "我喜欢咖啡")])

    assert reply == "你之前说过你喜欢咖啡。"
    assert generator.last_success is True
    assert generator.last_error is None


def test_generator_uses_chat_completions_for_third_party_base_url(monkeypatch) -> None:
    captured = {}

    class FakeChatCompletions:
        def create(self, **kwargs):
            captured.update(kwargs)
            message = type("FakeMessage", (), {"content": "我在呢。"})()
            choice = type("FakeChoice", (), {"message": message})()
            return type("FakeChatResponse", (), {"choices": [choice]})()

    class FakeChat:
        def __init__(self):
            self.completions = FakeChatCompletions()

    class FakeResponses:
        def create(self, **kwargs):
            raise AssertionError("third-party gateways should try chat completions first")

    class FakeOpenAI:
        def __init__(self, **kwargs):
            self.chat = FakeChat()
            self.responses = FakeResponses()

    monkeypatch.setattr("src.services.generation.generator.OpenAI", FakeOpenAI)
    generator = OpenAICompatibleReplyGenerator(
        LLMSettings(
            enabled=True,
            api_key="fake",
            api_key_source="test",
            base_url="https://api.sailapi.top/v1",
            model="fake-model",
            timeout_seconds=1,
        )
    )

    reply = generator.generate("你好", [])

    assert reply == "我在呢。"
    assert captured["messages"][0]["role"] == "system"
    assert captured["messages"][1]["role"] == "user"
    assert generator.last_success is True


def test_generator_input_includes_recent_archives_and_beijing_time(monkeypatch) -> None:
    captured = {}

    class FakeResponses:
        def create(self, **kwargs):
            captured.update(kwargs)
            return type("FakeResponse", (), {"output_text": "我接上了。"})()

    class FakeOpenAI:
        def __init__(self, **kwargs):
            self.responses = FakeResponses()

    monkeypatch.setattr("src.services.generation.generator.OpenAI", FakeOpenAI)
    generator = OpenAICompatibleReplyGenerator(
        LLMSettings(
            enabled=True,
            api_key="fake",
            api_key_source="test",
            base_url="https://api.openai.com/v1",
            model="fake-model",
            timeout_seconds=1,
        )
    )

    reply = generator.generate(
        "继续刚才的话题",
        [],
        recent_archives=[
            {
                "session_id": "s-old",
                "ended_at": "2026-06-20T08:00:00+08:00",
                "turns": [
                    {"role": "user", "content": "我刚才说我有点紧张"},
                    {"role": "assistant", "content": "那你先慢慢说。"},
                ],
            }
        ],
        time_context=TimeContext(
            iso_datetime="2026-06-20T16:30:00+08:00",
            date="2026-06-20",
            weekday="周六",
            period="下午",
        ),
    )

    assert reply == "我接上了。"
    input_text = captured["input"]
    assert "当前时间锚点" in input_text
    assert "Asia/Shanghai" in input_text
    assert "2026-06-20 周六" in input_text
    assert "下午" in input_text
    assert "与当前输入相关的会话片段" in input_text
    assert "历史对话片段" in input_text
    assert "我刚才说我有点紧张" in input_text
    assert "那你先慢慢说。" in input_text
    assert "不要在回复里说系统提供了时间" in input_text


def test_generator_input_includes_current_transcript(monkeypatch) -> None:
    captured = {}

    class FakeResponses:
        def create(self, **kwargs):
            captured.update(kwargs)
            return type("FakeResponse", (), {"output_text": "嗯，我接住了。"})()

    class FakeOpenAI:
        def __init__(self, **kwargs):
            self.responses = FakeResponses()

    monkeypatch.setattr("src.services.generation.generator.OpenAI", FakeOpenAI)
    generator = OpenAICompatibleReplyGenerator(
        LLMSettings(
            enabled=True,
            api_key="fake",
            api_key_source="test",
            base_url="https://api.openai.com/v1",
            model="fake-model",
            timeout_seconds=1,
        )
    )

    generator.generate(
        "我今天有点累",
        [],
        current_transcript=[
            {"role": "assistant", "content": "下午好呀。"},
            {"role": "user", "content": "下午好"},
        ],
    )

    input_text = captured["input"]
    assert "本轮页面刚刚发生的对话" in input_text
    assert "如果最后是你先问候，用户回复问候时是在回应你，不要再次重复同样问候" in input_text
    assert "小景：下午好呀。" in input_text
    assert "用户：下午好" in input_text
    assert "用户当前输入：我今天有点累" in input_text


def test_current_transcript_is_bounded_by_item_and_character_budget() -> None:
    transcript = [
        {
            "role": "user" if index % 2 == 0 else "assistant",
            "content": f"{index:02d}-" + "字" * 700,
        }
        for index in range(30)
    ]

    bounded = _bounded_current_transcript(transcript)

    assert len(bounded) <= 24
    assert sum(len(item["content"]) for item in bounded) <= 12_000
    assert bounded[-1]["content"].startswith("29-")
    assert all(not item["content"].startswith("00-") for item in bounded)


def test_generator_labels_current_session_fragments_separately(monkeypatch) -> None:
    captured = {}

    class FakeResponses:
        def create(self, **kwargs):
            captured.update(kwargs)
            return type("FakeResponse", (), {"output_text": "我想起来了。"})()

    class FakeOpenAI:
        def __init__(self, **kwargs):
            self.responses = FakeResponses()

    monkeypatch.setattr("src.services.generation.generator.OpenAI", FakeOpenAI)
    generator = OpenAICompatibleReplyGenerator(
        LLMSettings(
            enabled=True,
            api_key="fake",
            api_key_source="test",
            base_url="https://api.openai.com/v1",
            model="fake-model",
            timeout_seconds=1,
        )
    )

    generator.generate(
        "面试呢",
        [],
        recent_archives=[
            {
                "session_id": "current",
                "ended_at": "",
                "context_scope": "current_session",
                "turns": [{"role": "user", "content": "面试安排在周五下午"}],
            }
        ],
    )

    assert "当前会话较早片段" in captured["input"]
    assert "面试安排在周五下午" in captured["input"]


def test_conversation_fragments_have_total_and_per_turn_character_budgets() -> None:
    fragments = [
        {
            "session_id": f"session-{index}",
            "ended_at": "",
            "context_scope": "current_session",
            "turns": [
                {"role": "user", "content": "字" * 3000},
                {"role": "assistant", "content": "字" * 3000},
            ],
        }
        for index in range(5)
    ]

    formatted = _format_recent_archives(fragments)
    contents = [
        line.split("：", 1)[1]
        for line in formatted.splitlines()
        if line.startswith(("用户：", "小景："))
    ]

    assert sum(len(content) for content in contents) == 8000
    assert all(len(content) <= 2000 for content in contents)


def test_template_fallback_does_not_repeat_opening_greeting() -> None:
    generator = OpenAICompatibleReplyGenerator(
        LLMSettings(
            enabled=False,
            api_key="fake",
            api_key_source="test",
            base_url="https://example.com/v1",
            model="fake-model",
            timeout_seconds=1,
        )
    )

    reply = generator.generate(
        "你好",
        [],
        current_transcript=[
            {"role": "assistant", "content": "晚上好。"},
        ],
    )

    assert "嗯嗯，我在听" in reply


def test_chat_completion_receives_current_transcript_as_real_messages(monkeypatch) -> None:
    captured = {}

    class FakeChatCompletions:
        def create(self, **kwargs):
            captured.update(kwargs)
            message = type("FakeMessage", (), {"content": "嗯，我在呢。你刚刚回我啦[捂脸]"})()
            choice = type("FakeChoice", (), {"message": message})()
            return type("FakeChatResponse", (), {"choices": [choice]})()

    class FakeChat:
        def __init__(self):
            self.completions = FakeChatCompletions()

    class FakeResponses:
        def create(self, **kwargs):
            raise AssertionError("third-party gateways should try chat completions first")

    class FakeOpenAI:
        def __init__(self, **kwargs):
            self.chat = FakeChat()
            self.responses = FakeResponses()

    monkeypatch.setattr("src.services.generation.generator.OpenAI", FakeOpenAI)
    generator = OpenAICompatibleReplyGenerator(
        LLMSettings(
            enabled=True,
            api_key="fake",
            api_key_source="test",
            base_url="https://api.sailapi.top/v1",
            model="fake-model",
            timeout_seconds=1,
        )
    )

    reply = generator.generate(
        "下午好",
        [MemoryRecord("m1", "u1", "preference", "用户喜欢热拿铁")],
        recent_archives=[
            {
                "session_id": "s-old",
                "ended_at": "2026-06-20T08:00:00+08:00",
                "turns": [
                    {"role": "user", "content": "上次说到周末去徒步"},
                    {"role": "assistant", "content": "我还记得。"},
                ],
            }
        ],
        time_context=TimeContext(
            iso_datetime="2026-06-20T16:30:00+08:00",
            date="2026-06-20",
            weekday="周六",
            period="下午",
        ),
        current_transcript=[
            {"role": "assistant", "content": "下午好呀。"},
        ],
    )

    assert reply == "嗯，我在呢。你刚刚回我啦[捂脸]"
    messages = captured["messages"]
    assert messages[0]["role"] == "system"
    assert messages[1]["role"] == "system"
    assert "用户喜欢热拿铁" in messages[1]["content"]
    assert "当前时间锚点" in messages[1]["content"]
    assert "2026-06-20 周六" in messages[1]["content"]
    assert "上次说到周末去徒步" in messages[1]["content"]
    assert "用户当前输入" not in messages[1]["content"]
    assert "下午好呀" not in messages[1]["content"]
    assert messages[2]["role"] == "system"
    assert "本轮页面刚刚发生的真实对话" in messages[2]["content"]
    assert messages[3] == {"role": "assistant", "content": "下午好呀。"}
    assert messages[-1] == {"role": "user", "content": "下午好"}
    assert generator.last_success is True


def test_day_period_labels() -> None:
    assert day_period(6) == "早上"
    assert day_period(12) == "中午"
    assert day_period(16) == "下午"
    assert day_period(20) == "晚上"
    assert day_period(2) == "深夜"


def test_opening_greeting_for_period() -> None:
    assert opening_greeting_for_period("早上") == "早上好呀。"
    assert opening_greeting_for_period("中午") == "中午好。"
    assert opening_greeting_for_period("下午") == "下午好呀。"
    assert opening_greeting_for_period("晚上") == "晚上好。"
    assert opening_greeting_for_period("深夜") == "还没睡啊。"
    assert opening_greeting_for_period("unknown") == "你好呀。"


def test_time_context_falls_back_when_tzdata_is_missing(monkeypatch) -> None:
    def missing_timezone(name: str):
        raise ZoneInfoNotFoundError(name)

    monkeypatch.setattr("src.services.generation.generator.ZoneInfo", missing_timezone)

    context = TimeContext.now()

    assert context.timezone == "Asia/Shanghai"
    assert context.iso_datetime.endswith("+08:00")
    assert context.period in {"早上", "中午", "下午", "晚上", "深夜"}


def test_generator_falls_back_between_api_methods(monkeypatch) -> None:
    class FakeAPIError(Exception):
        status_code = 502
        body = {"error": {"message": "Upstream request failed"}}

    class FakeChatCompletions:
        def create(self, **kwargs):
            raise FakeAPIError()

    class FakeChat:
        def __init__(self):
            self.completions = FakeChatCompletions()

    class FakeResponses:
        def create(self, **kwargs):
            return type("FakeResponse", (), {"output_text": "换个接口就通了。"})()

    class FakeOpenAI:
        def __init__(self, **kwargs):
            self.chat = FakeChat()
            self.responses = FakeResponses()

    monkeypatch.setattr("src.services.generation.generator.OpenAI", FakeOpenAI)
    generator = OpenAICompatibleReplyGenerator(
        LLMSettings(
            enabled=True,
            api_key="fake",
            api_key_source="test",
            base_url="https://api.sailapi.top/v1",
            model="fake-model",
            timeout_seconds=1,
        )
    )

    reply = generator.generate("你好", [])

    assert reply == "换个接口就通了。"
    assert generator.last_success is True
    assert generator.last_error is None


def test_generator_injects_xiaojing_persona_prompt(monkeypatch) -> None:
    captured = {}

    class FakeResponses:
        def create(self, **kwargs):
            captured.update(kwargs)
            return type("FakeResponse", (), {"output_text": "我有点印象……[捂脸]"})()

    class FakeOpenAI:
        def __init__(self, **kwargs):
            self.responses = FakeResponses()

    monkeypatch.setattr("src.services.generation.generator.OpenAI", FakeOpenAI)
    generator = OpenAICompatibleReplyGenerator(
        LLMSettings(
            enabled=True,
            api_key="fake",
            api_key_source="test",
            base_url="https://example.com/v1",
            model="fake-model",
            timeout_seconds=1,
        )
    )

    reply = generator.generate("你还记得校园展览吗？", [])

    assert reply == "我有点印象……[捂脸]"
    assert "小景" in captured["instructions"]
    assert "当前用户没有预设真实姓名" in captured["instructions"]
    assert "虚构示例角色" in captured["instructions"]
    assert "例句只用于说明语气，不是固定台词" in captured["instructions"]
    assert "文本表情不是每轮必用" in captured["instructions"]
    assert "避免连续使用同一种开头、句式、害羞反应或收尾" in captured["instructions"]
    assert captured["instructions"].count("[捂脸]") == 1


def test_generator_injects_relationship_state_without_score(monkeypatch) -> None:
    captured = {}

    class FakeResponses:
        def create(self, **kwargs):
            captured.update(kwargs)
            return type("FakeResponse", (), {"output_text": "嗯，我在听。"})()

    class FakeOpenAI:
        def __init__(self, **kwargs):
            self.responses = FakeResponses()

    monkeypatch.setattr("src.services.generation.generator.OpenAI", FakeOpenAI)
    generator = OpenAICompatibleReplyGenerator(
        LLMSettings(
            enabled=True,
            api_key="fake",
            api_key_source="test",
            base_url="https://example.com/v1",
            model="fake-model",
            timeout_seconds=1,
        )
    )

    generator.generate(
        "你好",
        [],
        RelationshipContext(
            stage="familiar",
            label="轻微偏心",
            guidance="可以嘴硬、害羞、轻微关心，但不要直球。",
        ),
    )

    assert "轻微偏心" in captured["instructions"]
    assert "关系状态、分数、等级或系统状态" in captured["instructions"]
    assert "20/100" not in captured["instructions"]
    assert "score" not in captured["instructions"]


def test_generator_can_expose_api_errors(monkeypatch) -> None:
    class FakeResponses:
        def create(self, **kwargs):
            raise RuntimeError("network failed")

    class FakeOpenAI:
        def __init__(self, **kwargs):
            self.responses = FakeResponses()

    monkeypatch.setattr("src.services.generation.generator.OpenAI", FakeOpenAI)
    generator = OpenAICompatibleReplyGenerator(
        LLMSettings(
            enabled=True,
            api_key="fake",
            api_key_source="test",
            base_url="https://example.com/v1",
            model="fake-model",
            timeout_seconds=1,
        ),
        expose_errors=True,
    )

    reply = generator.generate("你好", [])

    assert "API调用失败" in reply
    assert "network failed" in reply
    assert generator.last_success is False


def test_generator_formats_unauthorized_error(monkeypatch) -> None:
    class FakeUnauthorizedError(Exception):
        status_code = 401

    class FakeResponses:
        def create(self, **kwargs):
            raise FakeUnauthorizedError("Unauthorized")

    class FakeOpenAI:
        def __init__(self, **kwargs):
            self.responses = FakeResponses()

    monkeypatch.setattr("src.services.generation.generator.OpenAI", FakeOpenAI)
    generator = OpenAICompatibleReplyGenerator(
        LLMSettings(
            enabled=True,
            api_key="fake",
            api_key_source="test",
            base_url="https://api.openai.com/v1",
            model="gpt-4o-mini",
            timeout_seconds=1,
        ),
        expose_errors=True,
    )

    reply = generator.generate("你好", [])

    assert "401 Unauthorized" in reply
    assert "OpenAI 拒绝当前 API Key" in reply
    assert generator.last_error is not None
    assert "API Key" in generator.last_error


def test_generator_formats_gateway_error_detail(monkeypatch) -> None:
    class FakeBadRequestError(Exception):
        status_code = 400
        body = {"error": {"message": "model is not supported"}}

    class FakeResponses:
        def create(self, **kwargs):
            raise FakeBadRequestError()

    class FakeChatCompletions:
        def create(self, **kwargs):
            raise FakeBadRequestError()

    class FakeChat:
        def __init__(self):
            self.completions = FakeChatCompletions()

    class FakeOpenAI:
        def __init__(self, **kwargs):
            self.responses = FakeResponses()
            self.chat = FakeChat()

    monkeypatch.setattr("src.services.generation.generator.OpenAI", FakeOpenAI)
    generator = OpenAICompatibleReplyGenerator(
        LLMSettings(
            enabled=True,
            api_key="fake",
            api_key_source="test",
            base_url="https://api.sailapi.top/v1",
            model="fake-model",
            timeout_seconds=1,
        ),
        expose_errors=True,
    )

    reply = generator.generate("你好", [])

    assert "model is not supported" in reply
    assert generator.last_error is not None
    assert "chat: 400：model is not supported" in generator.last_error
