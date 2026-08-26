CURRENT_TRANSCRIPT_MAX_ITEMS = 24
CURRENT_TRANSCRIPT_MAX_CHARS = 12_000
CONVERSATION_FRAGMENT_MAX_CHARS = 8_000
CONVERSATION_FRAGMENT_TURN_MAX_CHARS = 2_000


def _format_current_transcript(current_transcript: list[dict[str, str]]) -> str:
    lines = [
        "本轮页面刚刚发生的对话（用于理解用户当前输入，不是长期记忆；"
        "这些就是你和用户刚才的真实上下文；"
        "如果最后是你先问候，用户回复问候时是在回应你，不要再次重复同样问候）："
    ]
    for item in _bounded_current_transcript(current_transcript):
        role = item.get("role")
        if role == "assistant":
            label = "小景"
        elif role == "user":
            label = "用户"
        elif role == "system":
            label = "系统"
        else:
            continue
        content = str(item.get("content", "")).strip()
        if content:
            lines.append(f"{label}：{content}")
    return "\n".join(lines)


def _normalize_current_transcript_messages(
    current_transcript: list[dict[str, str]],
) -> list[dict[str, str]]:
    messages: list[dict[str, str]] = []
    for item in _bounded_current_transcript(current_transcript):
        role = item.get("role")
        if role not in {"assistant", "user"}:
            continue
        content = str(item.get("content", "")).strip()
        if content:
            messages.append({"role": role, "content": content})
    return messages


def _format_recent_archives(recent_archives: list[dict[str, object]]) -> str:
    archive_blocks = [
        "与当前输入相关的会话片段（可能来自本轮较早内容或历史归档；"
        "只用于衔接当前聊天，不是长期记忆；不要逐字复述，不要说你读取了记录）："
    ]
    remaining_chars = CONVERSATION_FRAGMENT_MAX_CHARS
    for index, archive in enumerate(recent_archives, start=1):
        if remaining_chars <= 0:
            break
        session_id = archive.get("session_id", "-")
        ended_at = archive.get("ended_at", "-")
        if archive.get("context_scope") == "current_session":
            label = f"当前会话较早片段 {index}"
        else:
            label = f"历史对话片段 {index}"
        lines = [f"{label}（session={session_id}, ended_at={ended_at or '-'}）："]
        included_turn = False
        turns = archive.get("turns", [])
        if isinstance(turns, list):
            for turn in turns:
                if not isinstance(turn, dict):
                    continue
                role = "用户" if turn.get("role") == "user" else "小景"
                content = str(turn.get("content", "")).strip()
                if content:
                    allowed = min(remaining_chars, CONVERSATION_FRAGMENT_TURN_MAX_CHARS)
                    if allowed <= 0:
                        break
                    content = content[:allowed]
                    lines.append(f"{role}：{content}")
                    remaining_chars -= len(content)
                    included_turn = True
        if included_turn:
            archive_blocks.append("\n".join(lines))
    return "\n\n".join(archive_blocks)


def _bounded_current_transcript(
    current_transcript: list[dict[str, str]],
    max_items: int = CURRENT_TRANSCRIPT_MAX_ITEMS,
    max_chars: int = CURRENT_TRANSCRIPT_MAX_CHARS,
) -> list[dict[str, str]]:
    selected: list[dict[str, str]] = []
    used_chars = 0
    for item in reversed(current_transcript):
        if len(selected) >= max_items:
            break
        if not isinstance(item, dict):
            continue
        role = item.get("role")
        if role not in {"assistant", "user", "system"}:
            continue
        content = str(item.get("content", "")).strip()
        if not content:
            continue
        remaining = max_chars - used_chars
        if remaining <= 0:
            break
        if len(content) > remaining:
            content = content[-remaining:]
        selected.append({"role": role, "content": content})
        used_chars += len(content)
    selected.reverse()
    return selected
