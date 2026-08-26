import json
from zipfile import ZIP_DEFLATED, ZipFile

import pytest

from src.services.admin.runtime_backup import RuntimeBackupError, RuntimeBackupService


def test_runtime_backup_round_trip_restores_all_files_and_creates_safety_snapshot(tmp_path) -> None:
    data_root = tmp_path / "processed"
    backup_root = tmp_path / "backups"
    (data_root / "affinity").mkdir(parents=True)
    (data_root / "web_memories.jsonl").write_text('{"memory_id":"m1"}\n', encoding="utf-8")
    (data_root / "affinity" / "u1.json").write_text('{"affinity":20}', encoding="utf-8")
    service = RuntimeBackupService(data_root, backup_root)

    created = service.create_backup()
    (data_root / "web_memories.jsonl").write_text("changed", encoding="utf-8")
    (data_root / "new-file.json").write_text("new", encoding="utf-8")

    result = service.restore(str(created["backup_name"]))

    assert result["restored"] is True
    assert result["file_count"] == 2
    assert (data_root / "web_memories.jsonl").read_text(encoding="utf-8") == '{"memory_id":"m1"}\n'
    assert json.loads((data_root / "affinity" / "u1.json").read_text(encoding="utf-8")) == {
        "affinity": 20
    }
    assert not (data_root / "new-file.json").exists()
    safety_name = str(result["safety_backup_name"])
    assert service.validate(safety_name)["reason"] == "pre_restore"


def test_runtime_backup_validation_rejects_tampered_content(tmp_path) -> None:
    data_root = tmp_path / "processed"
    data_root.mkdir()
    (data_root / "memory.jsonl").write_text("original", encoding="utf-8")
    service = RuntimeBackupService(data_root, tmp_path / "backups")
    created = service.create_backup()
    path = service.resolve_backup(str(created["backup_name"]))

    with ZipFile(path, "r") as archive:
        manifest = archive.read("manifest.json")
    path.unlink()
    with ZipFile(path, "w", compression=ZIP_DEFLATED) as archive:
        archive.writestr("manifest.json", manifest)
        archive.writestr("runtime/memory.jsonl", b"tampered")

    with pytest.raises(RuntimeBackupError, match="校验失败"):
        service.validate(path.name)


def test_runtime_backup_validation_rejects_path_traversal(tmp_path) -> None:
    service = RuntimeBackupService(tmp_path / "processed", tmp_path / "backups")
    service.backup_root.mkdir()
    path = service.backup_root / "aimemory-runtime-malicious.zip"
    content = b"escape"
    manifest = {
        "schema_version": 1,
        "created_at": "2026-01-01T00:00:00+00:00",
        "reason": "manual",
        "file_count": 1,
        "files": [{"path": "../escape", "size": len(content), "sha256": "unused"}],
    }
    with ZipFile(path, "w") as archive:
        archive.writestr("manifest.json", json.dumps(manifest))
        archive.writestr("runtime/../escape", content)

    with pytest.raises(RuntimeBackupError, match="不安全路径"):
        service.validate(path.name)


def test_runtime_backup_name_cannot_escape_backup_directory(tmp_path) -> None:
    service = RuntimeBackupService(tmp_path / "processed", tmp_path / "backups")

    with pytest.raises(RuntimeBackupError, match="名称不合法"):
        service.resolve_backup("../outside.zip")
