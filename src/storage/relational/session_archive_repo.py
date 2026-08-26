import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from threading import RLock
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from src.storage.atomic import atomic_write_text


class SessionArchiveRepository:
    """
    Stores per-login chat transcripts for manual Codex dialogue iteration.
    Runtime memory can stay fast and lightweight; this archive is the source
    for later persona, special-memory, and affinity review with user approval.
    """

    MIN_FRAGMENT_RELEVANCE = 0.25

    def __init__(
        self,
        archive_dir: Path | str = "data/processed/session_archives",
        draft_dir: Path | str | None = None,
    ) -> None:
        self.archive_dir = Path(archive_dir)
        self.draft_dir = (
            Path(draft_dir)
            if draft_dir is not None
            else self.archive_dir.parent / "session_drafts"
        )
        self._turns: dict[tuple[str, str], list[dict[str, object]]] = {}
        self._lock = RLock()
        self._recover_drafts()

    def append_exchange(
        self,
        user_id: str,
        session_id: str,
        user_message: str,
        assistant_reply: str,
        turn_id: str | None = None,
    ) -> None:
        with self._lock:
            key = (user_id, session_id)
            if turn_id and self._contains_turn_id(user_id, session_id, turn_id):
                return
            now = _utc_now()
            turn_metadata = {"turn_id": turn_id} if turn_id else {}
            self._turns.setdefault(key, []).extend(
                [
                    {
                        "role": "user",
                        "content": user_message,
                        "created_at": now,
                        **turn_metadata,
                    },
                    {
                        "role": "assistant",
                        "content": assistant_reply,
                        "created_at": now,
                        **turn_metadata,
                    },
                ]
            )
            try:
                self._write_draft(user_id, session_id, self._turns[key])
            except BaseException:
                del self._turns[key][-2:]
                if not self._turns[key]:
                    self._turns.pop(key, None)
                raise

    def _contains_turn_id(self, user_id: str, session_id: str, turn_id: str) -> bool:
        key = (user_id, session_id)
        current_turns = self._turns.get(key, [])
        if any(str(turn.get("turn_id") or "") == turn_id for turn in current_turns):
            return True
        return any(
            str(turn.get("turn_id") or "") == turn_id
            for turn in self._recovered_session_turns(user_id, session_id)
        )

    def exchange_by_turn_id(
        self,
        user_id: str,
        session_id: str,
        turn_id: str,
    ) -> dict[str, str] | None:
        with self._lock:
            turns = [
                *self._recovered_session_turns(user_id, session_id),
                *self._turns.get((user_id, session_id), []),
            ]
        for index, turn in enumerate(turns[:-1]):
            if turn.get("role") != "user" or str(turn.get("turn_id") or "") != turn_id:
                continue
            assistant = turns[index + 1]
            if (
                assistant.get("role") == "assistant"
                and str(assistant.get("turn_id") or "") == turn_id
            ):
                return {
                    "user_message": str(turn.get("content") or ""),
                    "assistant_reply": str(assistant.get("content") or ""),
                }
        return None

    def finalize(
        self,
        user_id: str,
        session_id: str,
        reason: str = "exit",
        transcript: list[dict[str, str]] | None = None,
    ) -> dict[str, object]:
        with self._lock:
            key = (user_id, session_id)
            backend_turns = list(self._turns.get(key, [])) or self._load_draft(
                user_id, session_id
            )
            turns = _normalize_transcript(transcript) if transcript else backend_turns
            if not turns or not _has_user_turn(turns):
                self._turns.pop(key, None)
                self._draft_path(user_id, session_id).unlink(missing_ok=True)
                return {
                    "archived": False,
                    "session_id": session_id,
                    "message_count": 0,
                    "archive_path": None,
                }

            ended_at = _utc_now()
            archive_path = self._archive_path(user_id, session_id, ended_at)
            archive = {
                "user_id": user_id,
                "session_id": session_id,
                "reason": reason,
                "ended_at": ended_at,
                "message_count": len(turns),
                "turns": turns,
            }

            atomic_write_text(
                archive_path,
                json.dumps(archive, ensure_ascii=False, indent=2),
            )
            self._turns.pop(key, None)
            self._draft_path(user_id, session_id).unlink(missing_ok=True)
            return {
                "archived": True,
                "session_id": session_id,
                "message_count": len(turns),
                "archive_path": str(archive_path),
            }

    def _write_draft(
        self,
        user_id: str,
        session_id: str,
        turns: list[dict[str, object]],
    ) -> None:
        updated_at = _utc_now()
        draft = {
            "user_id": user_id,
            "session_id": session_id,
            "reason": "active_draft",
            "updated_at": updated_at,
            "message_count": len(turns),
            "turns": turns,
        }
        atomic_write_text(
            self._draft_path(user_id, session_id),
            json.dumps(draft, ensure_ascii=False, indent=2),
        )

    def _load_draft(self, user_id: str, session_id: str) -> list[dict[str, object]]:
        path = self._draft_path(user_id, session_id)
        if not path.exists():
            return []
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return []
        return _conversation_turns(data.get("turns", []))

    def _recover_drafts(self) -> None:
        if not self.draft_dir.exists():
            return
        for path in self.draft_dir.rglob("*.json"):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                user_id = str(data["user_id"])
                session_id = str(data["session_id"])
                turns = _conversation_turns(data.get("turns", []))
                if not turns or not _has_user_turn(turns):
                    path.unlink(missing_ok=True)
                    continue
                ended_at = str(data.get("updated_at") or _utc_now())
                archive = {
                    "user_id": user_id,
                    "session_id": session_id,
                    "reason": "recovered_after_restart",
                    "ended_at": ended_at,
                    "message_count": len(turns),
                    "turns": turns,
                }
                archive_path = self._archive_path(user_id, session_id, ended_at)
                atomic_write_text(
                    archive_path,
                    json.dumps(archive, ensure_ascii=False, indent=2),
                )
                path.unlink(missing_ok=True)
            except (KeyError, OSError, json.JSONDecodeError):
                continue

    def _draft_path(self, user_id: str, session_id: str) -> Path:
        return (
            self.draft_dir
            / _safe_path_part(user_id)
            / f"{_safe_path_part(session_id)}.json"
        )

    def recent_archives(
        self,
        user_id: str,
        current_session_id: str,
        limit: int = 2,
    ) -> list[dict[str, object]]:
        user_dir = self.archive_dir / _safe_path_part(user_id)
        if not user_dir.exists():
            return []

        archives: list[dict[str, object]] = []
        for path in user_dir.glob("*.json"):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue

            session_id = str(data.get("session_id") or path.stem)
            if session_id == current_session_id:
                continue

            turns = _conversation_turns(data.get("turns", []))
            if not turns:
                continue

            ended_at = str(data.get("ended_at") or "")
            archives.append(
                {
                    "session_id": session_id,
                    "ended_at": ended_at,
                    "turns": turns,
                }
            )

        archives.sort(key=lambda item: str(item.get("ended_at") or ""), reverse=True)
        return archives[:limit]

    def relevant_archives(
        self,
        user_id: str,
        current_session_id: str,
        query: str,
        intent: str,
        limit: int = 2,
        scan_limit: int = 5,
        turns_per_archive: int = 4,
    ) -> list[dict[str, object]]:
        archives = self.recent_archives(user_id, current_session_id, limit=scan_limit)
        query_terms = _archive_query_terms(query, intent)
        if not query_terms and intent != "continuity":
            return []
        scored_archives = []
        for archive_index, archive in enumerate(archives):
            windows = _exchange_windows(archive.get("turns", []))
            scored_windows = []
            for window in windows:
                content = " ".join(str(turn.get("content") or "") for turn in window)
                content_terms = _archive_terms(content)
                overlap = len(query_terms.intersection(content_terms))
                score = overlap / max(1, len(query_terms))
                required_overlap = 1 if len(query_terms) <= 2 else 2
                relevant = overlap >= required_overlap and score >= self.MIN_FRAGMENT_RELEVANCE
                scored_windows.append((score, relevant, window))
            scored_windows.sort(key=lambda item: item[0], reverse=True)
            best_score = scored_windows[0][0] if scored_windows else 0.0
            has_relevant_window = any(relevant for _, relevant, _ in scored_windows)
            if intent == "continuity" and archive_index == 0:
                best_score = max(best_score, 0.25)
            if best_score <= 0:
                continue
            selected_turns = []
            if intent == "continuity" and archive_index == 0 and not has_relevant_window and windows:
                selected_turns = windows[-1][:turns_per_archive]
            else:
                for score, relevant, window in scored_windows:
                    if not relevant:
                        continue
                    for turn in window:
                        if len(selected_turns) >= turns_per_archive:
                            break
                        selected_turns.append(turn)
                    if len(selected_turns) >= turns_per_archive:
                        break
            if selected_turns:
                scored_archives.append(
                    (
                        best_score,
                        {
                            "session_id": archive["session_id"],
                            "ended_at": archive["ended_at"],
                            "turns": selected_turns,
                            "match_score": round(best_score, 6),
                        },
                    )
                )
        scored_archives.sort(key=lambda item: item[0], reverse=True)
        return [archive for _, archive in scored_archives[:limit]]

    def relevant_current_session_fragments(
        self,
        user_id: str,
        session_id: str,
        query: str,
        intent: str,
        exclude_recent_turns: int = 24,
        limit: int = 2,
        turns_per_fragment: int = 4,
    ) -> list[dict[str, object]]:
        with self._lock:
            current_turns = list(self._turns.get((user_id, session_id), []))
            if not current_turns:
                current_turns = self._load_draft(user_id, session_id)
            turns = [
                *self._recovered_session_turns(user_id, session_id),
                *current_turns,
            ]

        if exclude_recent_turns <= 0:
            older_turns = turns
        elif len(turns) > exclude_recent_turns:
            older_turns = turns[:-exclude_recent_turns]
        else:
            older_turns = []
        windows = _exchange_windows(older_turns)
        if not windows:
            return []

        query_terms = _archive_query_terms(query, intent)
        scored_windows: list[tuple[float, int, list[dict[str, object]]]] = []
        for index, window in enumerate(windows):
            content = " ".join(str(turn.get("content") or "") for turn in window)
            content_terms = _archive_terms(content)
            overlap = len(query_terms.intersection(content_terms))
            score = overlap / max(1, len(query_terms))
            required_overlap = 1 if len(query_terms) <= 2 else 2
            if overlap >= required_overlap and score >= self.MIN_FRAGMENT_RELEVANCE:
                scored_windows.append((score, index, window))

        scored_windows.sort(key=lambda item: (item[0], item[1]), reverse=True)
        if not scored_windows and intent == "continuity":
            scored_windows.append((0.25, len(windows) - 1, windows[-1]))

        fragments = []
        for score, index, window in scored_windows[:limit]:
            fragments.append(
                {
                    "session_id": session_id,
                    "ended_at": "",
                    "turns": window[:turns_per_fragment],
                    "match_score": round(score, 6),
                    "context_scope": "current_session",
                    "fragment_index": index,
                }
            )
        return fragments

    def _recovered_session_turns(
        self,
        user_id: str,
        session_id: str,
    ) -> list[dict[str, object]]:
        user_dir = self.archive_dir / _safe_path_part(user_id)
        if not user_dir.exists():
            return []
        matching: list[tuple[str, list[dict[str, object]]]] = []
        for path in user_dir.glob("*.json"):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            if str(data.get("session_id") or "") != session_id:
                continue
            if str(data.get("reason") or "") != "recovered_after_restart":
                continue
            turns = _conversation_turns(data.get("turns", []))
            if turns:
                matching.append((str(data.get("ended_at") or ""), turns))
        matching.sort(key=lambda item: item[0])
        combined = []
        for _, turns in matching:
            combined.extend(turns)
        return combined

    def _archive_path(self, user_id: str, session_id: str, ended_at: str | None = None) -> Path:
        safe_user_id = _safe_path_part(user_id)
        user_dir = self.archive_dir / safe_user_id
        safe_session_id = _safe_path_part(session_id)
        stem = _archive_file_stem(ended_at) if ended_at else safe_session_id
        archive_path = user_dir / f"{stem}.json"
        if not archive_path.exists():
            return archive_path

        archive_path = user_dir / f"{stem}_{safe_session_id}.json"
        if not archive_path.exists():
            return archive_path

        index = 2
        while True:
            candidate = user_dir / f"{stem}_{safe_session_id}_{index}.json"
            if not candidate.exists():
                return candidate
            index += 1


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _archive_file_stem(ended_at: str | None) -> str:
    ended = _parse_datetime(ended_at)
    if ended is None:
        return "unknown_time"
    return ended.astimezone(_beijing_timezone()).strftime("%Y%m%d_%H%M%S")


def _parse_datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed


def _beijing_timezone():
    try:
        return ZoneInfo("Asia/Shanghai")
    except ZoneInfoNotFoundError:
        return timezone(timedelta(hours=8), name="Asia/Shanghai")


def _safe_path_part(value: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", value).strip("._") or "unknown"


def _archive_terms(text: str) -> set[str]:
    lowered = text.lower()
    terms = set(re.findall(r"[a-z0-9]+(?:'[a-z]+)?", lowered))
    for sequence in re.findall(r"[\u4e00-\u9fff]+", lowered):
        for size in (2, 3):
            terms.update(
                sequence[index : index + size]
                for index in range(max(0, len(sequence) - size + 1))
            )
    return {term for term in terms if term not in _ARCHIVE_STOP_TERMS}


def _archive_query_terms(text: str, intent: str) -> set[str]:
    normalized = re.sub(r"[\s，。！？、,.!?]+", "", text.lower())
    if normalized in _GENERIC_ARCHIVE_QUERIES:
        return set()
    if intent != "continuity":
        return _archive_terms(text)
    cleaned = text
    for marker in ("继续", "刚才", "接着", "上次", "之前", "前面", "说的", "话题", "这个", "那个", "一下", "的"):
        cleaned = cleaned.replace(marker, "")
    return _archive_terms(cleaned)


_GENERIC_ARCHIVE_QUERIES = {
    "你好",
    "你好小景",
    "小景你好",
    "在吗",
    "在不在",
    "早上好",
    "中午好",
    "下午好",
    "晚上好",
    "晚安",
    "发生什么了",
    "怎么了",
    "你怎么了",
}

_ARCHIVE_STOP_TERMS = {
    "一个",
    "一下",
    "不是",
    "什么",
    "你们",
    "他们",
    "你好",
    "就是",
    "已经",
    "我们",
    "时候",
    "有点",
    "没有",
    "然后",
    "现在",
    "真的",
    "知道",
    "觉得",
    "这个",
    "那个",
    "还是",
}


def _exchange_windows(turns: object) -> list[list[dict[str, object]]]:
    if not isinstance(turns, list):
        return []
    windows: list[list[dict[str, object]]] = []
    current: list[dict[str, object]] = []
    for item in turns:
        if not isinstance(item, dict):
            continue
        role = str(item.get("role") or "")
        if role == "user" and current:
            windows.append(current)
            current = []
        current.append(item)
    if current:
        windows.append(current)
    return windows


def _normalize_transcript(transcript: list[dict[str, str]]) -> list[dict[str, object]]:
    now = _utc_now()
    turns = []
    for item in transcript:
        role = str(item.get("role", "")).strip() or "system"
        content = str(item.get("content", "")).strip()
        if not content:
            continue
        turns.append(
            {
                "role": role,
                "content": content,
                "created_at": item.get("created_at") or now,
                "source": "frontend_transcript",
                **({"turn_id": item["turn_id"]} if item.get("turn_id") else {}),
            }
        )
    return turns


def _has_user_turn(turns: list[dict[str, object]]) -> bool:
    return any(str(turn.get("role", "")).strip() == "user" for turn in turns)


def _conversation_turns(turns: object) -> list[dict[str, object]]:
    if not isinstance(turns, list):
        return []

    normalized: list[dict[str, object]] = []
    for item in turns:
        if not isinstance(item, dict):
            continue
        role = str(item.get("role", "")).strip()
        if role not in {"user", "assistant"}:
            continue
        content = str(item.get("content", "")).strip()
        if not content:
            continue
        normalized.append(
            {
                "role": role,
                "content": content,
                "created_at": item.get("created_at"),
                **({"turn_id": item["turn_id"]} if item.get("turn_id") else {}),
            }
        )
    return normalized
