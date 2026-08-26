import json
from types import SimpleNamespace

import pytest

from src.services.review.archive_review_analyzer import (
    ArchiveReviewAnalysisError,
    ArchiveReviewAnalyzer,
    _method_order,
    _output_text,
    _parse_json,
    _validate_review,
)
from src.utils.settings import LLMSettings


def test_archive_reviewer_uses_same_configured_chat_model(monkeypatch) -> None:
    captured = {}

    class FakeCompletions:
        def create(self, **kwargs):
            captured.update(kwargs)
            content = json.dumps(
                {
                    "summary": "建议保存安静陪伴偏好",
                    "actions": [
                        {
                            "action_type": "ordinary_memory_create",
                            "title": "保存陪伴偏好",
                            "reason": "对未来聊天有价值",
                            "evidence": ["陪我发会呆"],
                            "payload": {
                                "kind": "preference",
                                "content": "示例用户有时偏好安静陪伴",
                            },
                        }
                    ],
                },
                ensure_ascii=False,
            )
            message = type("Message", (), {"content": content})()
            return type("Response", (), {"choices": [type("Choice", (), {"message": message})()]})()

    class FakeOpenAI:
        def __init__(self, **kwargs):
            captured["client"] = kwargs
            self.chat = type("Chat", (), {"completions": FakeCompletions()})()
            self.responses = type("Responses", (), {})()

    monkeypatch.setattr("src.services.review.archive_review_analyzer.OpenAI", FakeOpenAI)
    settings = LLMSettings(
        enabled=True,
        api_key="same-key",
        api_key_source="test",
        base_url="https://api.sailapi.top/v1",
        model="same-xiaojing-model",
        timeout_seconds=30,
    )

    result, model = ArchiveReviewAnalyzer(lambda: settings).analyze({"archive": {"turns": []}})

    assert model == "same-xiaojing-model"
    assert captured["model"] == "same-xiaojing-model"
    assert captured["client"]["base_url"] == settings.base_url
    assert result["actions"][0]["action_type"] == "ordinary_memory_create"


def test_archive_reviewer_prefers_responses_for_openai_and_falls_back(monkeypatch) -> None:
    calls = []

    class FakeResponses:
        def create(self, **kwargs):
            calls.append(("responses", kwargs))
            raise RuntimeError("responses unavailable")

    class FakeCompletions:
        def create(self, **kwargs):
            calls.append(("chat", kwargs))
            return SimpleNamespace(output_text='{"summary":"ok","actions":[]}')

    class FakeOpenAI:
        def __init__(self, **_kwargs):
            self.responses = FakeResponses()
            self.chat = SimpleNamespace(completions=FakeCompletions())

    monkeypatch.setattr("src.services.review.archive_review_analyzer.OpenAI", FakeOpenAI)
    settings = LLMSettings(True, "key", "test", "https://api.openai.com/v1", "model", 10)

    result, model = ArchiveReviewAnalyzer(lambda: settings).analyze({"archive": {}})

    assert result == {"summary": "ok", "actions": []}
    assert model == "model"
    assert [method for method, _ in calls] == ["responses", "chat"]
    assert calls[1][1]["messages"][1]["role"] == "user"


def test_archive_reviewer_requires_key_and_reports_both_failures(monkeypatch) -> None:
    no_key = LLMSettings(True, None, None, "https://example.test/v1", "model", 10)
    with pytest.raises(ArchiveReviewAnalysisError, match="API Key"):
        ArchiveReviewAnalyzer(lambda: no_key).analyze({})

    class FailingEndpoint:
        def create(self, **_kwargs):
            raise RuntimeError("offline")

    class FakeOpenAI:
        def __init__(self, **_kwargs):
            self.responses = FailingEndpoint()
            self.chat = SimpleNamespace(completions=FailingEndpoint())

    monkeypatch.setattr("src.services.review.archive_review_analyzer.OpenAI", FakeOpenAI)
    settings = LLMSettings(True, "key", "test", "https://example.test/v1", "model", 10)
    with pytest.raises(ArchiveReviewAnalysisError, match="chat: offline；responses: offline"):
        ArchiveReviewAnalyzer(lambda: settings).analyze({})


def test_reviewer_output_and_json_parsers_support_gateway_shapes() -> None:
    assert _method_order("https://api.openai.com/v1") == ("responses", "chat")
    assert _method_order("https://gateway.test/v1") == ("chat", "responses")
    assert _output_text(SimpleNamespace(output_text=" direct ")) == "direct"
    chat = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=" chat "))])
    assert _output_text(chat) == "chat"
    output = SimpleNamespace(
        output=[SimpleNamespace(content=[SimpleNamespace(text="part 1"), SimpleNamespace(text="part 2")])]
    )
    assert _output_text(output) == "part 1\npart 2"
    assert _parse_json('```json\n{"summary":"fenced"}\n```')["summary"] == "fenced"
    assert _parse_json('prefix {"summary":"embedded"} suffix')["summary"] == "embedded"
    with pytest.raises(ArchiveReviewAnalysisError, match="没有返回"):
        _output_text(SimpleNamespace())
    with pytest.raises(ArchiveReviewAnalysisError, match="不是 JSON"):
        _parse_json("not-json")
    with pytest.raises(ArchiveReviewAnalysisError, match="JSON 对象"):
        _parse_json("[]")


@pytest.mark.parametrize(
    ("data", "message"),
    [
        ({"actions": {}}, "actions 必须是数组"),
        ({"actions": ["bad"]}, "每个审核动作必须是对象"),
        ({"actions": [{"action_type": "unknown"}]}, "不支持的审核动作"),
        (
            {"actions": [{"action_type": "ordinary_memory_create", "payload": []}]},
            "payload 必须是对象",
        ),
        (
            {"actions": [{"action_type": "ordinary_memory_create", "evidence": {}}]},
            "evidence 必须是数组",
        ),
    ],
)
def test_reviewer_validation_rejects_invalid_action_shapes(data, message) -> None:
    with pytest.raises(ArchiveReviewAnalysisError, match=message):
        _validate_review(data)


def test_reviewer_validation_normalizes_optional_fields() -> None:
    result = _validate_review(
        {
            "actions": [
                {
                    "action_type": "ordinary_memory_create",
                    "evidence": [1],
                }
            ]
        }
    )
    assert result["actions"] == [
        {
            "action_type": "ordinary_memory_create",
            "title": "ordinary_memory_create",
            "reason": "",
            "evidence": ["1"],
            "payload": {},
        }
    ]
