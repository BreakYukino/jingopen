from pathlib import Path


def test_dialogue_iteration_prompt_requires_time_for_key_events() -> None:
    prompt = Path("CODEX_对话迭代提示词.md").read_text(encoding="utf-8")

    assert "关键事件时间记忆" in prompt
    assert "归档 turn `created_at` > archive `ended_at` > 用户明确说出的时间 > 当前迭代时间" in prompt
    assert "告白、确认或拒绝关系、重要见面、争执与和解" in prompt
    assert "时间记忆" in prompt
    assert "大概一年前" in prompt
    assert "系统记录显示" in prompt
