from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

IterationStatus = Literal["processed", "no_change_confirmed"]


@dataclass(frozen=True)
class DialogueIterationRecord:
    user_id: str
    session_id: str
    status: IterationStatus
    archive_path: str | None = None
    commit: str | None = None
    notes: str | None = None
    recorded_at: str | None = None


PROCESSED_STATUSES = {"processed", "no_change_confirmed"}


def classify_dialogue_iterations(
    archive_root: Path | str = "data/processed/session_archives",
    registry_path: Path | str = "data/processed/dialogue_iterations.jsonl",
    user_id: str | None = None,
) -> dict[str, list[dict[str, object]]]:
    archives = _load_archives(Path(archive_root), user_id=user_id)
    records = _load_records(Path(registry_path), user_id=user_id)
    processed_ids = {
        (record.user_id, record.session_id)
        for record in records
        if record.status in PROCESSED_STATUSES
    }

    processed = []
    pending = []
    for archive in archives:
        key = (str(archive["user_id"]), str(archive["session_id"]))
        if key in processed_ids:
            processed.append(archive)
        else:
            pending.append(archive)

    stale_records = [
        _record_to_dict(record)
        for record in records
        if (record.user_id, record.session_id)
        not in {(str(item["user_id"]), str(item["session_id"])) for item in archives}
    ]
    return {
        "processed": processed,
        "pending": pending,
        "stale_records": stale_records,
    }


def build_review_loop_status(
    archive_root: Path | str = "data/processed/session_archives",
    registry_path: Path | str = "data/processed/dialogue_iterations.jsonl",
    affinity_root: Path | str = "data/processed/affinity",
    user_id: str | None = None,
) -> dict[str, list[dict[str, object]]]:
    archives = _load_archives(Path(archive_root), user_id=user_id)
    records = _load_records(Path(registry_path), user_id=user_id)
    affinity_counts = _load_affinity_event_counts(Path(affinity_root), user_id=user_id)

    record_map = {
        (record.user_id, record.session_id): record
        for record in records
    }

    items: list[dict[str, object]] = []
    archive_keys = set()
    for archive in archives:
        key = (str(archive["user_id"]), str(archive["session_id"]))
        archive_keys.add(key)
        record = record_map.get(key)
        dialogue_status = record.status if record else "unregistered"
        item = {
            **archive,
            "dialogue_iteration": dialogue_status,
            "affinity_events": affinity_counts.get(key, 0),
        }
        items.append(item)

    completed = [
        item for item in items
        if item["dialogue_iteration"] in PROCESSED_STATUSES
    ]
    pending_dialogue_iteration = [
        item for item in items
        if item["dialogue_iteration"] not in PROCESSED_STATUSES
    ]
    anomalies = [
        _record_to_dict(record)
        for record in records
        if (record.user_id, record.session_id) not in archive_keys
    ]
    return {
        "all": items,
        "pending_dialogue_iteration": pending_dialogue_iteration,
        "completed": completed,
        "anomalies": anomalies,
    }


def append_dialogue_iteration_record(
    record: DialogueIterationRecord,
    registry_path: Path | str = "data/processed/dialogue_iterations.jsonl",
) -> None:
    path = Path(registry_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = _record_to_dict(record)
    if not data.get("recorded_at"):
        data["recorded_at"] = datetime.now(timezone.utc).isoformat()
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(data, ensure_ascii=False) + "\n")


def _load_archives(archive_root: Path, user_id: str | None = None) -> list[dict[str, object]]:
    if not archive_root.exists():
        return []
    archives: list[dict[str, object]] = []
    for path in sorted(archive_root.rglob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        archive_user_id = str(data.get("user_id") or path.parent.name)
        if user_id and archive_user_id != user_id:
            continue
        session_id = str(data.get("session_id") or path.stem)
        ended_at = data.get("ended_at")
        ended_at_display = _format_archive_time(ended_at)
        archives.append(
            {
                "user_id": archive_user_id,
                "session_id": session_id,
                "archive_name": path.stem,
                "archive_date": _format_archive_date(ended_at),
                "ended_at_display": ended_at_display,
                "archive_path": str(path),
                "message_count": int(data.get("message_count") or len(data.get("turns", []))),
                "ended_at": ended_at,
            }
        )
    archives.sort(key=lambda item: str(item.get("ended_at") or ""), reverse=True)
    return archives


def _load_records(registry_path: Path, user_id: str | None = None) -> list[DialogueIterationRecord]:
    if not registry_path.exists():
        return []
    records: list[DialogueIterationRecord] = []
    for line in registry_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        data = json.loads(line)
        record_user_id = str(data["user_id"])
        if user_id and record_user_id != user_id:
            continue
        records.append(
            DialogueIterationRecord(
                user_id=record_user_id,
                session_id=str(data["session_id"]),
                status=data["status"],
                archive_path=data.get("archive_path"),
                commit=data.get("commit"),
                notes=data.get("notes"),
                recorded_at=data.get("recorded_at"),
            )
        )
    return records


def _load_affinity_event_counts(affinity_root: Path, user_id: str | None = None) -> dict[tuple[str, str], int]:
    if not affinity_root.exists():
        return {}
    counts: dict[tuple[str, str], int] = {}
    event_files = affinity_root.glob("*.events.jsonl")
    for path in event_files:
        event_user_id = path.name.removesuffix(".events.jsonl")
        if user_id and event_user_id != user_id:
            continue
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            event = json.loads(line)
            key = (str(event.get("user_id") or event_user_id), str(event.get("session_id")))
            counts[key] = counts.get(key, 0) + 1
    return counts


def _record_to_dict(record: DialogueIterationRecord) -> dict[str, object]:
    return {
        "user_id": record.user_id,
        "session_id": record.session_id,
        "status": record.status,
        "archive_path": record.archive_path,
        "commit": record.commit,
        "notes": record.notes,
        "recorded_at": record.recorded_at,
    }


def _format_archive_date(value: object) -> str | None:
    ended = _parse_datetime(value)
    if ended is None:
        return None
    return ended.astimezone(_beijing_timezone()).strftime("%Y%m%d")


def _format_archive_time(value: object) -> str | None:
    ended = _parse_datetime(value)
    if ended is None:
        return None
    return ended.astimezone(_beijing_timezone()).strftime("%Y-%m-%d %H:%M:%S")


def _parse_datetime(value: object) -> datetime | None:
    if not isinstance(value, str) or not value:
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
