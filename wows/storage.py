"""Transactional account snapshots stored in an atomic JSON file."""

import asyncio
import copy
import json
import os
import tempfile
import time
from pathlib import Path

from .domain import UserError, normalize_ship


class AccountStore:
    """Publish in-memory records only after durable replacement succeeds."""

    def __init__(self, directory: Path):
        self.path = directory / "accounts.json"
        self.records: dict[str, dict] = {}
        self._lock = asyncio.Lock()

    def load(self) -> None:
        """Load existing v3 data without overwriting malformed files.

        Raises:
            UserError: The existing store cannot be safely loaded.
        """
        if not self.path.exists():
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8-sig"))
            records = data["players"]
            if not isinstance(records, dict):
                raise ValueError("Invalid players container")
            for record in records.values():
                if not isinstance(record, dict):
                    raise ValueError("Invalid account record")
                pool = record.get("pool") or {}
                if not isinstance(pool.get("ships", []), list):
                    raise ValueError("Invalid ship snapshot")
                if pool:
                    pool["ships"] = [
                        normalize_ship(ship) for ship in pool.get("ships", [])
                    ]
            self.records = records
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise UserError(
                "账号数据无法读取，原文件已保留，请从备份检查恢复。"
            ) from exc

    def get(self, user: str) -> dict | None:
        """Return a detached account snapshot."""
        return copy.deepcopy(self.records.get(str(user)))

    def all_players(self) -> dict[str, dict]:
        """Return a detached snapshot of the players in accounts.json."""
        return copy.deepcopy(self.records)

    async def put(self, user: str, record: dict | None) -> None:
        """Commit one account change without losing concurrent users.

        Args:
            user: The authenticated message sender ID.
            record: The complete new record, or None to remove it.

        Raises:
            UserError: The file could not be persisted.
        """
        async with self._lock:
            candidate = copy.deepcopy(self.records)
            if record is None:
                candidate.pop(str(user), None)
            else:
                candidate[str(user)] = copy.deepcopy(record)
            payload = {
                "schema": 4,
                "updated_at": int(time.time()),
                "players": candidate,
            }
            writer = asyncio.create_task(asyncio.to_thread(self._write, payload))
            try:
                await asyncio.shield(writer)
            except asyncio.CancelledError:
                await writer
                self.records = candidate
                raise
            except OSError as exc:
                raise UserError(
                    "保存失败，原数据已保留。请检查磁盘空间和目录权限后重试。"
                ) from exc
            self.records = candidate

    def _write(self, payload: dict) -> None:
        """Flush a unique temporary file before replacing the store."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=self.path.parent,
                prefix="accounts-",
                suffix=".tmp",
                delete=False,
            ) as stream:
                temporary = Path(stream.name)
                json.dump(payload, stream, ensure_ascii=False, indent=2)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self.path)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
