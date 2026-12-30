"""Local fleet catalog with validated background replacement."""

import asyncio
import hashlib
import io
import json
import re
import time
import zipfile
from pathlib import Path

import aiohttp

from .domain import UserError, normalize_ship

UPDATE_URLS = (
    "https://lxdev.org/aperadar/updateinfo/",
    "http://lxdev.org/aperadar/updateinfo/",
)


def clean_catalog(raw: dict) -> list[dict]:
    """Validate and filter the public catalog before publishing it."""
    rows = raw.get("ships")
    if not isinstance(rows, (dict, list)):
        raise UserError("船池数据结构无效，已保留旧数据。")
    ships = []
    seen = set()
    for sid, item in rows.items() if isinstance(rows, dict) else enumerate(rows):
        if not isinstance(item, dict):
            continue
        zh = str(item.get("name_zh-cn") or "").strip()
        en = str(item.get("name_en-us") or "").strip()
        if not (zh or en) or any(name.startswith(("[", "BA")) for name in (zh, en)):
            continue
        if zh.startswith("金色") or re.search(r"\sG$|\s2$", en):
            continue
        if any(re.search(r"\s*B$|\s*CLR$", name) for name in (zh, en)):
            continue
        ship_id = str(item.get("ship_id") or sid)
        if ship_id in seen:
            continue
        seen.add(ship_id)
        ship = normalize_ship(
            {
                "ship_id": ship_id,
                "name": zh or en,
                "name_en": en,
                "tier": item.get("tier"),
                "type": item.get("type"),
                "nation": item.get("nation"),
            }
        )
        if ship["tier"] in range(1, 12) and ship["type"]:
            ships.append(ship)
    if not ships:
        raise UserError("新的全船池为空，已保留旧数据。")
    return ships


class FleetPool:
    """Serve an in-memory catalog without network access on draw requests."""

    def __init__(self, directory: Path, seed: Path):
        self.directory = directory
        self.seed = seed
        self.ships = []
        self.meta = {}
        self.names = {}
        self._lock = asyncio.Lock()

    def load(self) -> None:
        """Prefer an existing clean snapshot and migrate bundled seed data."""
        clean = self.directory / "ships_clean.json"
        raw_path = self.directory / "ships.json"
        if clean.is_file():
            data = json.loads(clean.read_text(encoding="utf-8-sig"))
            self.ships = [normalize_ship(ship) for ship in data.get("ships", [])]
            self.meta = {key: value for key, value in data.items() if key != "ships"}
        source = raw_path if raw_path.is_file() else self.seed / "ships.json"
        if source.is_file():
            raw = json.loads(source.read_text(encoding="utf-8-sig"))
            rows = raw.get("ships") or {}
            self.names = {
                str(row.get("name_en-us")): str(row.get("name_zh-cn"))
                for row in (rows.values() if isinstance(rows, dict) else rows)
                if row.get("name_en-us") and row.get("name_zh-cn")
            }
            if not self.ships:
                self.ships = clean_catalog(raw)
                self.meta = {
                    "version": raw.get("version"),
                    "date": raw.get("date"),
                    "count": len(self.ships),
                    "updated_at": int(time.time()),
                }
                self.directory.mkdir(parents=True, exist_ok=True)
                temporary = clean.with_suffix(".tmp")
                temporary.write_text(
                    json.dumps({**self.meta, "ships": self.ships}, ensure_ascii=False),
                    encoding="utf-8",
                )
                temporary.replace(clean)

        self.names.update(
            {
                ship["name_en"]: ship["name"]
                for ship in self.ships
                if ship.get("name_en")
            }
        )

    def translate(self, name: str) -> str:
        """Translate WG ship names using the local catalog."""
        return self.names.get(name, name)

    async def update(self) -> str:
        """Download, validate, persist, then publish a complete catalog.

        Raises:
            UserError: Download or validation failed; the active catalog remains.
        """
        if self._lock.locked():
            raise UserError("全船池正在更新，请稍后再试。")
        async with self._lock:
            try:
                async with aiohttp.ClientSession(
                    timeout=aiohttp.ClientTimeout(total=40), trust_env=True
                ) as session:
                    info = None
                    for endpoint in UPDATE_URLS:
                        try:
                            async with session.get(endpoint) as response:
                                response.raise_for_status()
                                info = await response.json(content_type=None)
                                break
                        except (aiohttp.ClientError, asyncio.TimeoutError, TimeoutError, ValueError):
                            continue
                    if not isinstance(info, dict) or not info.get(
                        "update_server_enabled"
                    ):
                        raise UserError("全船池更新源暂不可用，已保留旧数据。")
                    async with session.get(info["shiplist_latest_url"]) as response:
                        response.raise_for_status()
                        chunks = bytearray()
                        async for chunk in response.content.iter_chunked(65536):
                            chunks.extend(chunk)
                            if len(chunks) > 25 * 1024 * 1024:
                                raise UserError("更新包过大，已停止更新。")
                        blob = bytes(chunks)
                if info.get("shiplist_hash_validate_enabled"):
                    expected = str(info.get("shiplist_latest_sha256") or "").lower()
                    if not expected or hashlib.sha256(blob).hexdigest() != expected:
                        raise UserError("全船池校验失败，已保留旧数据。")
                with zipfile.ZipFile(io.BytesIO(blob)) as archive:
                    member = next(
                        item
                        for item in archive.infolist()
                        if item.filename.endswith("ships.json")
                    )
                    if member.file_size > 32 * 1024 * 1024:
                        raise UserError("解压数据过大，已停止更新。")
                    raw_bytes = archive.read(member)
                raw = json.loads(raw_bytes.decode("utf-8-sig"))
                ships = await asyncio.to_thread(clean_catalog, raw)
                snapshot = {
                    "version": raw.get("version"),
                    "date": str(raw.get("date") or ""),
                    "updated_at": int(time.time()),
                    "count": len(ships),
                    "ships": ships,
                }
                self.directory.mkdir(parents=True, exist_ok=True)
                temporary = self.directory / "ships_clean.json.tmp"
                await asyncio.to_thread(
                    temporary.write_text,
                    json.dumps(snapshot, ensure_ascii=False),
                    encoding="utf-8",
                )
                temporary.replace(self.directory / "ships_clean.json")
                self.ships = ships
                self.meta = {
                    key: value for key, value in snapshot.items() if key != "ships"
                }
                rows = raw.get("ships") or {}
                self.names = {
                    str(row.get("name_en-us")): str(row.get("name_zh-cn"))
                    for row in (rows.values() if isinstance(rows, dict) else rows)
                    if row.get("name_en-us") and row.get("name_zh-cn")
                }
                return f"全船池已更新，共 {len(ships)} 艘。个人港口请使用 /随机战舰 更新港口。"
            except UserError:
                raise
            except (
                aiohttp.ClientError,
                asyncio.TimeoutError,
                TimeoutError,
                OSError,
                ValueError,
                KeyError,
                StopIteration,
            ) as exc:
                raise UserError("全船池更新失败，已保留旧数据，请稍后重试。") from exc
