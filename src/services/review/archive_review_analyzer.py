from __future__ import annotations

import json
from pathlib import Path
from typing import Callable

from openai import OpenAI

from src.services.review.archive_review_models import ALLOWED_REVIEW_ACTIONS
from src.utils.settings import LLMSettings

REVIEW_PROMPT_PATH = Path(__file__).resolve().parents[2] / "prompts" / "archive_reviewer.md"


class ArchiveReviewAnalysisError(RuntimeError):
    pass


class ArchiveReviewAnalyzer:
    def __init__(self, settings_provider: Callable[[], LLMSettings]) -> None:
        self.settings_provider = settings_provider

    def analyze(self, context: dict[str, object]) -> tuple[dict[str, object], str]:
        settings = self.settings_provider()
        if not settings.api_key:
            raise ArchiveReviewAnalysisError("未配置可用的聊天 API Key")
        client = OpenAI(
            api_key=settings.api_key,
            base_url=settings.base_url,
            timeout=settings.timeout_seconds,
        )
        prompt = REVIEW_PROMPT_PATH.read_text(encoding="utf-8").strip()
        input_text = json.dumps(context, ensure_ascii=False, indent=2)
        errors: list[str] = []
        for method in _method_order(settings.base_url):
            try:
                if method == "responses":
                    response = client.responses.create(
                        model=settings.model,
                        instructions=prompt,
                        input=input_text,
                    )
                else:
                    response = client.chat.completions.create(
                        model=settings.model,
                        messages=[
                            {"role": "system", "content": prompt},
                            {"role": "user", "content": input_text},
                        ],
                    )
                return _validate_review(_parse_json(_output_text(response))), settings.model
            except Exception as exc:
                errors.append(f"{method}: {exc}")
        raise ArchiveReviewAnalysisError("；".join(errors))


def _method_order(base_url: str) -> tuple[str, str]:
    if "api.openai.com" in base_url:
        return ("responses", "chat")
    return ("chat", "responses")


def _output_text(response: object) -> str:
    output_text = getattr(response, "output_text", None)
    if isinstance(output_text, str) and output_text.strip():
        return output_text.strip()
    choices = getattr(response, "choices", None)
    if choices:
        content = getattr(getattr(choices[0], "message", None), "content", None)
        if isinstance(content, str):
            return content.strip()
    output = getattr(response, "output", None)
    if output:
        parts = []
        for item in output:
            for content_item in getattr(item, "content", []) or []:
                text = getattr(content_item, "text", None)
                if isinstance(text, str):
                    parts.append(text)
        if parts:
            return "\n".join(parts).strip()
    raise ArchiveReviewAnalysisError("审核模型没有返回可解析文本")


def _parse_json(text: str) -> dict[str, object]:
    stripped = text.strip()
    if stripped.startswith("```"):
        stripped = stripped.removeprefix("```json").removeprefix("```")
        stripped = stripped.removesuffix("```").strip()
    try:
        data = json.loads(stripped)
    except json.JSONDecodeError:
        start = stripped.find("{")
        end = stripped.rfind("}")
        if start < 0 or end <= start:
            raise ArchiveReviewAnalysisError("审核模型返回的不是 JSON")
        data = json.loads(stripped[start : end + 1])
    if not isinstance(data, dict):
        raise ArchiveReviewAnalysisError("审核结果必须是 JSON 对象")
    return data


def _validate_review(data: dict[str, object]) -> dict[str, object]:
    raw_actions = data.get("actions", [])
    if not isinstance(raw_actions, list):
        raise ArchiveReviewAnalysisError("actions 必须是数组")
    actions = []
    for raw in raw_actions:
        if not isinstance(raw, dict):
            raise ArchiveReviewAnalysisError("每个审核动作必须是对象")
        action_type = str(raw.get("action_type", ""))
        if action_type not in ALLOWED_REVIEW_ACTIONS:
            raise ArchiveReviewAnalysisError(f"不支持的审核动作：{action_type}")
        payload = raw.get("payload", {})
        if not isinstance(payload, dict):
            raise ArchiveReviewAnalysisError("动作 payload 必须是对象")
        evidence = raw.get("evidence", [])
        if not isinstance(evidence, list):
            raise ArchiveReviewAnalysisError("动作 evidence 必须是数组")
        actions.append(
            {
                "action_type": action_type,
                "title": str(raw.get("title", action_type)),
                "reason": str(raw.get("reason", "")),
                "evidence": [str(item) for item in evidence],
                "payload": payload,
            }
        )
    return {"summary": str(data.get("summary", "")), "actions": actions}
