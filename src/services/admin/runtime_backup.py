from __future__ import annotations

import hashlib
import json
import shutil
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from threading import Lock
from uuid import uuid4
from zipfile import ZIP_DEFLATED, BadZipFile, ZipFile


class RuntimeBackupError(ValueError):
    pass


class RuntimeBackupService:
    SCHEMA_VERSION = 1
    MANIFEST_NAME = "manifest.json"
    DATA_PREFIX = "runtime/"

    def __init__(
        self,
        data_root: Path | str = "data/processed",
        backup_root: Path | str = "data/backups",
    ) -> None:
        self.data_root = Path(data_root)
        self.backup_root = Path(backup_root)
        self._lock = Lock()

    def create_backup(self, reason: str = "manual") -> dict[str, object]:
        with self._lock:
            return self._create_backup_unlocked(reason)

    def _create_backup_unlocked(self, reason: str) -> dict[str, object]:
        created_at = datetime.now(timezone.utc).isoformat()
        timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S_%fZ")
        backup_name = f"aimemory-runtime-{timestamp}.zip"
        self.backup_root.mkdir(parents=True, exist_ok=True)
        destination = self.backup_root / backup_name
        temporary = destination.with_suffix(".zip.tmp")
        entries: list[dict[str, object]] = []

        try:
            with ZipFile(temporary, "w", compression=ZIP_DEFLATED) as archive:
                if self.data_root.exists():
                    for path in sorted(self.data_root.rglob("*")):
                        if not path.is_file() or path.is_symlink():
                            continue
                        relative = path.relative_to(self.data_root).as_posix()
                        content = path.read_bytes()
                        entries.append(
                            {
                                "path": relative,
                                "size": len(content),
                                "sha256": hashlib.sha256(content).hexdigest(),
                            }
                        )
                        archive.writestr(f"{self.DATA_PREFIX}{relative}", content)
                manifest = {
                    "schema_version": self.SCHEMA_VERSION,
                    "created_at": created_at,
                    "reason": reason,
                    "file_count": len(entries),
                    "files": entries,
                }
                archive.writestr(
                    self.MANIFEST_NAME,
                    json.dumps(manifest, ensure_ascii=False, indent=2),
                )
            temporary.replace(destination)
        except BaseException:
            temporary.unlink(missing_ok=True)
            raise
        return {**manifest, "backup_name": backup_name, "size": destination.stat().st_size}

    def list_backups(self) -> list[dict[str, object]]:
        if not self.backup_root.exists():
            return []
        backups = []
        for path in sorted(self.backup_root.glob("aimemory-runtime-*.zip"), reverse=True):
            try:
                manifest = self.validate(path.name)
            except RuntimeBackupError:
                backups.append(
                    {
                        "backup_name": path.name,
                        "valid": False,
                        "size": path.stat().st_size,
                    }
                )
                continue
            backups.append(
                {
                    "backup_name": path.name,
                    "valid": True,
                    "size": path.stat().st_size,
                    "created_at": manifest["created_at"],
                    "reason": manifest["reason"],
                    "file_count": manifest["file_count"],
                }
            )
        return backups

    def validate(self, backup_name: str) -> dict[str, object]:
        path = self.resolve_backup(backup_name)
        try:
            with ZipFile(path, "r") as archive:
                manifest = json.loads(archive.read(self.MANIFEST_NAME).decode("utf-8"))
                self._validate_manifest(archive, manifest)
        except (BadZipFile, KeyError, OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise RuntimeBackupError("备份包无法读取或缺少有效清单") from exc
        return manifest

    def restore(self, backup_name: str) -> dict[str, object]:
        with self._lock:
            source = self.resolve_backup(backup_name)
            manifest = self.validate(backup_name)
            safety_backup = self._create_backup_unlocked("pre_restore")
            staging = self.data_root.parent / f".{self.data_root.name}.restore-{uuid4().hex}"
            rollback = self.data_root.parent / f".{self.data_root.name}.rollback-{uuid4().hex}"
            staging.mkdir(parents=True, exist_ok=False)
            moved_current = False
            try:
                with ZipFile(source, "r") as archive:
                    for item in manifest["files"]:
                        relative = self._safe_relative_path(str(item["path"]))
                        target = staging.joinpath(*relative.parts)
                        target.parent.mkdir(parents=True, exist_ok=True)
                        target.write_bytes(archive.read(f"{self.DATA_PREFIX}{relative.as_posix()}"))
                if self.data_root.exists():
                    self.data_root.replace(rollback)
                    moved_current = True
                staging.replace(self.data_root)
                if moved_current:
                    shutil.rmtree(rollback)
            except BaseException:
                if self.data_root.exists() and moved_current:
                    shutil.rmtree(self.data_root)
                if moved_current and rollback.exists():
                    rollback.replace(self.data_root)
                if staging.exists():
                    shutil.rmtree(staging)
                raise
            return {
                "restored": True,
                "backup_name": backup_name,
                "file_count": manifest["file_count"],
                "safety_backup_name": safety_backup["backup_name"],
                "restart_required": True,
            }

    def resolve_backup(self, backup_name: str) -> Path:
        if not backup_name or Path(backup_name).name != backup_name or not backup_name.endswith(".zip"):
            raise RuntimeBackupError("备份名称不合法")
        path = self.backup_root / backup_name
        if not path.is_file():
            raise RuntimeBackupError("备份不存在")
        return path

    def _validate_manifest(self, archive: ZipFile, manifest: object) -> None:
        if not isinstance(manifest, dict) or manifest.get("schema_version") != self.SCHEMA_VERSION:
            raise RuntimeBackupError("不支持的备份格式版本")
        files = manifest.get("files")
        if not isinstance(files, list) or int(manifest.get("file_count", -1)) != len(files):
            raise RuntimeBackupError("备份清单文件数量不一致")
        expected_names = {self.MANIFEST_NAME}
        for item in files:
            if not isinstance(item, dict):
                raise RuntimeBackupError("备份清单条目不合法")
            relative = self._safe_relative_path(str(item.get("path") or ""))
            archive_name = f"{self.DATA_PREFIX}{relative.as_posix()}"
            expected_names.add(archive_name)
            try:
                content = archive.read(archive_name)
            except KeyError as exc:
                raise RuntimeBackupError("备份清单引用了缺失文件") from exc
            if len(content) != int(item.get("size", -1)):
                raise RuntimeBackupError("备份文件大小校验失败")
            if hashlib.sha256(content).hexdigest() != item.get("sha256"):
                raise RuntimeBackupError("备份文件哈希校验失败")
        actual_names = {name for name in archive.namelist() if not name.endswith("/")}
        if actual_names != expected_names:
            raise RuntimeBackupError("备份包包含未登记文件")

    @staticmethod
    def _safe_relative_path(value: str) -> PurePosixPath:
        path = PurePosixPath(value)
        if not value or path.is_absolute() or ".." in path.parts or "\\" in value:
            raise RuntimeBackupError("备份包含不安全路径")
        return path
