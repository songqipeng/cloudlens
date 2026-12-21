# -*- coding: utf-8 -*-
"""
数据备份管理器
实现自动备份、备份文件加密、异地存储等功能
"""

import os
import shutil
import json
import tempfile
import tarfile
import hashlib
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional, List, Dict, Any
import logging
import subprocess

from cloudlens.core.encryption import get_encryption

logger = logging.getLogger(__name__)

# 备份配置
BACKUP_DIR = Path.home() / ".cloudlens" / "backups"
BACKUP_DIR.mkdir(parents=True, exist_ok=True)

# 需要备份的数据
BACKUP_DATA_DIRS = [
    Path.home() / ".cloudlens" / "users.json",
    Path.home() / ".cloudlens" / "notifications.json",
    Path.home() / ".cloudlens" / "config.json",
    Path.home() / ".cloudlens" / "audit_logs",
]


class BackupManager:
    """数据备份管理器"""

    def __init__(self, backup_dir: Path = BACKUP_DIR, encrypt: bool = True):
        """
        初始化备份管理器

        Args:
            backup_dir: 备份目录
            encrypt: 是否加密备份文件
        """
        self.backup_dir = backup_dir
        self.backup_dir.mkdir(parents=True, exist_ok=True)
        self.encrypt = encrypt
        self.encryption = get_encryption() if encrypt else None

    def create_backup(
        self, backup_name: Optional[str] = None, include_database: bool = True, include_files: bool = True
    ) -> Path:
        """
        创建备份

        Args:
            backup_name: 备份名称（如果为 None，则自动生成）
            include_database: 是否包含数据库
            include_files: 是否包含配置文件

        Returns:
            备份文件路径
        """
        if backup_name is None:
            backup_name = f"backup_{datetime.now().strftime('%Y%m%d_%H%M%S')}"

        if not backup_name or Path(backup_name).name != backup_name or backup_name in {".", ".."}:
            raise ValueError("无效备份名")
        if not include_files and not include_database:
            raise ValueError("请至少选择一项")
        suffix = ".encrypted.tar.gz" if self.encrypt else ".tar.gz"
        target = self.backup_dir / (backup_name + suffix)
        with tempfile.TemporaryDirectory(dir=self.backup_dir) as staging:
            temp_dir = Path(staging) / "snapshot"
            temp_dir.mkdir()
            # 备份配置文件
            if include_files:
                self._backup_files(temp_dir)

            # 备份数据库
            if include_database:
                self._backup_database(temp_dir)

            # 创建备份清单
            manifest = {
                "backup_name": backup_name,
                "created_at": datetime.now().isoformat(),
                "include_database": include_database,
                "include_files": include_files,
                "files": [],
            }

            # 列出所有文件
            for file_path in temp_dir.rglob("*"):
                if file_path.is_file():
                    relative_path = file_path.relative_to(temp_dir)
                    manifest["files"].append(
                        {
                            "path": str(relative_path),
                            "size": file_path.stat().st_size,
                            "sha256": self._digest(file_path),
                            "modified": datetime.fromtimestamp(file_path.stat().st_mtime).isoformat(),
                        }
                    )

            # 保存清单
            manifest_path = temp_dir / "manifest.json"
            with open(manifest_path, "w", encoding="utf-8") as f:
                json.dump(manifest, f, ensure_ascii=False, indent=2)

            archive = Path(staging) / "archive"
            with tarfile.open(archive, "w:gz") as tar:
                tar.add(temp_dir, arcname="snapshot")
            if self.encrypt:
                archive.write_bytes(self.encryption.cipher.encrypt(archive.read_bytes()))
            archive.chmod(0o600)
            os.link(archive, target)
            return target

    @staticmethod
    def _digest(path):
        h = hashlib.sha256()
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                h.update(chunk)
        return h.hexdigest()

    def _backup_files(self, target_dir: Path):
        """备份配置文件"""
        files_dir = target_dir / "files"
        files_dir.mkdir(parents=True, exist_ok=True)

        for file_path in BACKUP_DATA_DIRS:
            if file_path.exists():
                if file_path.is_file():
                    # 复制文件
                    dest_path = files_dir / file_path.name
                    shutil.copy2(file_path, dest_path)
                elif file_path.is_dir():
                    # 复制目录
                    dest_dir = files_dir / file_path.name
                    shutil.copytree(file_path, dest_dir, dirs_exist_ok=True)

    def _backup_database(self, target_dir: Path):
        """备份数据库"""
        db_dir = target_dir / "database"
        db_dir.mkdir(parents=True, exist_ok=True)

        if os.getenv("DB_TYPE", "mysql").lower() == "mysql":
            self._mysql(db_dir / "database.sql", dump=True)
        else:
            src = Path(os.getenv("SQLITE_DB_PATH") or Path.home() / ".cloudlens/cloudlens.db")
            self._sqlite(src, db_dir / "cloudlens.db")

    @staticmethod
    def _sqlite(src, dest):
        from contextlib import closing

        with (
            closing(sqlite3.connect(src.resolve().as_uri() + "?mode=ro", uri=True)) as source,
            closing(sqlite3.connect(dest)) as target,
        ):
            source.backup(target)

    @staticmethod
    def _mysql(path, dump):
        cmd = [
            "mysqldump" if dump else "mysql",
            "--host=" + os.getenv("MYSQL_HOST", "localhost"),
            "--port=" + os.getenv("MYSQL_PORT", "3306"),
            "--protocol=TCP",
            "--user=" + os.getenv("MYSQL_USER", "cloudlens"),
        ]
        if dump:
            cmd.extend(["--single-transaction", "--quick", "--no-tablespaces", "--routines", "--triggers"])
        cmd.append(os.getenv("MYSQL_DATABASE", "cloudlens"))
        with path.open("wb" if dump else "rb") as stream:
            subprocess.run(
                cmd,
                env=dict(os.environ, MYSQL_PWD=os.getenv("MYSQL_PASSWORD", "")),
                stderr=subprocess.PIPE,
                check=True,
                timeout=3600,
                **({"stdout": stream} if dump else {"stdin": stream}),
            )
        if dump and not path.stat().st_size:
            raise ValueError("数据库导出为空")

    def restore_backup(self, backup_path: Path, restore_database: bool = True, restore_files: bool = True):
        path = backup_path.resolve(strict=True)
        if path.parent != self.backup_dir.resolve() or not path.name.endswith(".tar.gz"):
            raise ValueError("备份文件不在指定目录")
        with tempfile.TemporaryDirectory(dir=self.backup_dir) as tmp:
            if path.name.endswith(".encrypted.tar.gz"):
                data = (self.encryption or get_encryption()).cipher.decrypt(path.read_bytes())
                path = Path(tmp) / "archive"
                path.write_bytes(data)
            root = Path(tmp) / "contents"
            root.mkdir()
            with tarfile.open(path, "r:gz") as tar:
                for member in tar:
                    if (
                        not (member.isfile() or member.isdir())
                        or Path(member.name).is_absolute()
                        or ".." in Path(member.name).parts
                    ):
                        raise ValueError("备份包含无效路径")
                    if hasattr(tarfile, "data_filter"):
                        tar.extract(member, root, filter="data")
                    else:
                        tar.extract(member, root)
            (manifest_path,) = root.glob("*/manifest.json")
            base = manifest_path.parent
            manifest = json.loads(manifest_path.read_text())
            files = {str(f.relative_to(base)): f for f in base.rglob("*") if f.is_file() and f != manifest_path}
            if set(files) != {r["path"] for r in manifest["files"]}:
                raise ValueError("备份清单与文件不一致")
            for entry in manifest["files"]:
                f = files[entry["path"]]
                if f.stat().st_size != entry["size"] or ("sha256" in entry and self._digest(f) != entry["sha256"]):
                    raise ValueError("备份校验失败")
            if restore_database and manifest["include_database"]:
                self._restore_database(base / "database")
            if restore_files and manifest["include_files"]:
                self._restore_files(base / "files")
            return manifest

    def _restore_files(self, files_dir: Path):
        """恢复配置文件"""
        cloudlens_dir = Path.home() / ".cloudlens"
        cloudlens_dir.mkdir(parents=True, exist_ok=True)

        for file_path in files_dir.iterdir():
            dest_path = cloudlens_dir / file_path.name
            if file_path.is_file():
                shutil.copy2(file_path, dest_path)
            elif file_path.is_dir():
                shutil.copytree(file_path, dest_path, dirs_exist_ok=True)

    def _restore_database(self, db_dir: Path):
        """恢复数据库"""
        if os.getenv("DB_TYPE", "mysql").lower() == "mysql":
            (sql,) = db_dir.glob("*.sql")
            if not sql.stat().st_size:
                raise ValueError("空数据库文件")
            self._mysql(sql, dump=False)
        else:
            self._sqlite(
                db_dir / "cloudlens.db", Path(os.getenv("SQLITE_DB_PATH") or Path.home() / ".cloudlens/cloudlens.db")
            )

    def list_backups(self) -> List[Dict[str, Any]]:
        """列出所有备份"""
        backups = []

        for backup_file in self.backup_dir.glob("*.tar.gz"):
            try:
                stat = backup_file.stat()
                backups.append(
                    {
                        "name": backup_file.name,
                        "path": str(backup_file),
                        "size": stat.st_size,
                        "created_at": datetime.fromtimestamp(stat.st_mtime).isoformat(),
                        "encrypted": ".encrypted" in backup_file.name,
                    }
                )
            except Exception as e:
                logger.warning(f"读取备份文件信息失败 {backup_file}: {e}")

        # 按创建时间倒序排序
        backups.sort(key=lambda x: x["created_at"], reverse=True)

        return backups

    def cleanup_old_backups(self, days: int = 30, keep_count: int = 10):
        """
        清理旧备份

        Args:
            days: 保留天数
            keep_count: 至少保留的备份数量
        """
        backups = self.list_backups()

        # 按时间排序
        backups.sort(key=lambda x: x["created_at"], reverse=True)

        cutoff_date = datetime.now() - timedelta(days=days)
        deleted_count = 0

        for backup in backups[keep_count:]:  # 保留最新的 keep_count 个
            backup_date = datetime.fromisoformat(backup["created_at"])

            if backup_date < cutoff_date:
                try:
                    backup_path = Path(backup["path"])
                    backup_path.unlink()
                    deleted_count += 1
                    logger.info(f"已删除旧备份: {backup_path}")
                except Exception as e:
                    logger.warning(f"删除备份失败 {backup_path}: {e}")

        logger.info(f"清理完成，删除了 {deleted_count} 个旧备份")


# 全局实例
_backup_manager = None


def get_backup_manager() -> BackupManager:
    """获取备份管理器实例（单例）"""
    global _backup_manager
    if _backup_manager is None:
        _backup_manager = BackupManager()
    return _backup_manager


def scheduled_backup():
    if os.getenv("CLOUDLENS_DAILY_BACKUP") != "1":
        return
    import fcntl
    from cloudlens.core.bill_sync import TZ

    manager = get_backup_manager()
    name = datetime.now(TZ).strftime("daily_%Y%m%d")
    with (manager.backup_dir / ".daily.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        if not (manager.backup_dir / (name + ".encrypted.tar.gz")).exists():
            manager.create_backup(name)


def backup_status():
    manager = get_backup_manager()
    latest = next((b for b in manager.list_backups() if b["name"].startswith("daily_") and b["encrypted"]), None)
    enabled = os.getenv("CLOUDLENS_DAILY_BACKUP") == "1"
    timestamp = latest["created_at"] if latest else None
    stale = not timestamp or datetime.now() - datetime.fromisoformat(timestamp) > timedelta(hours=26)
    return dict(enabled=enabled, latest=timestamp, overdue=enabled and stale)
