"""Bounded asynchronous WG requests shared by account operations."""

import asyncio
import os
import ssl
import tempfile
from collections import defaultdict
from pathlib import Path
from urllib.parse import urlsplit

import aiohttp

from .constants import REGIONS
from .domain import UserError, normalize_ship

ICON_LIMIT = 2 * 1024 * 1024


def https_image_url(value: object) -> str | None:
    """Accept only absolute HTTPS image URLs without embedded credentials."""
    if not isinstance(value, str) or not value.startswith("https://"):
        return None
    try:
        parts = urlsplit(value)
        if (
            parts.hostname
            and parts.username is None
            and parts.port != 0
            and not any(c.isspace() for c in value)
        ):
            return value
    except ValueError:
        pass
    return None


def _image_url(meta: dict) -> str | None:
    images = meta.get("images")
    if not isinstance(images, dict):
        return None
    return https_image_url(images.get("medium")) or https_image_url(images.get("small"))


def _pool_ship(ship_id: int, meta: dict, translate) -> dict:
    ship = normalize_ship(meta)
    ship.pop("images", None)
    ship.update(
        ship_id=ship_id,
        name_en=meta["name"],
        name=translate(meta["name"]),
        is_special=meta.get("is_special") is True,
        image_url=_image_url(meta),
    )
    return ship


def _write_icon(target: Path, data: bytearray) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(data)
        os.replace(temporary, target)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


class WowsClient:
    """Reuse a single connection pool and application-wide request limiter."""

    def __init__(self, application_id: str, insecure: bool = False):
        self.application_id = application_id
        self.insecure = insecure
        self.session: aiohttp.ClientSession | None = None
        self._icon_locks = defaultdict(asyncio.Lock)
        self._rate_lock = asyncio.Lock()
        self._last_request = 0.0

    async def start(self) -> None:
        """Create the HTTP session inside the running event loop."""
        if self.session is None or self.session.closed:
            context = ssl.create_default_context()
            try:
                import certifi

                context.load_verify_locations(certifi.where())
            except ImportError:
                pass
            self.session = aiohttp.ClientSession(
                timeout=aiohttp.ClientTimeout(total=20),
                trust_env=True,
                connector=aiohttp.TCPConnector(ssl=False if self.insecure else context),
            )

    async def close(self) -> None:
        """Close all HTTP connections."""
        if self.session is not None:
            await self.session.close()

    async def request(self, server: str, route: str, **params):
        """Call WG without returning credential-bearing transport errors.

        Args:
            server: A known WG region code.
            route: A fixed API path supplied by this client.
            **params: WG query parameters.

        Returns:
            The API data field.

        Raises:
            UserError: The transport or API rejected the request.
        """
        values = {"application_id": self.application_id}
        values.update(
            {
                key: ",".join(map(str, val)) if isinstance(val, list) else str(val)
                for key, val in params.items()
            }
        )
        last_error: UserError | None = None
        for attempt in range(3):
            await self.start()
            async with self._rate_lock:
                loop = asyncio.get_running_loop()
                await asyncio.sleep(max(0, 0.14 - (loop.time() - self._last_request)))
                self._last_request = loop.time()
            try:
                async with self.session.get(
                    REGIONS[server]["api"] + route, params=values
                ) as response:
                    if response.status in (429, 500, 502, 503, 504):
                        last_error = UserError(
                            f"WG 服务暂时繁忙（HTTP {response.status}），请稍后再试。"
                        )
                        if attempt < 2:
                            await asyncio.sleep(0.6 * (2**attempt))
                            continue
                        raise last_error
                    if response.status != 200:
                        raise UserError(
                            f"WG 服务暂不可用（HTTP {response.status}），请稍后再试。"
                        )
                    payload = await response.json(content_type=None)
            except (aiohttp.ClientError, asyncio.TimeoutError, TimeoutError, ValueError) as exc:
                last_error = UserError("WG 请求失败或超时，请稍后再试；原船池未更改。")
                if attempt < 2:
                    await asyncio.sleep(0.6 * (2**attempt))
                    continue
                raise last_error from exc
            if not isinstance(payload, dict):
                raise UserError("WG 返回了无法识别的数据，原船池未更改。")
            if payload.get("status") == "ok":
                return payload.get("data")

            err = payload.get("error") or {}
            code = str(err.get("code") or "未知")
            reason = str(err.get("message") or "")
            if code == "407" and reason == "REQUEST_LIMIT_EXCEEDED":
                last_error = UserError(
                    "WG 接口触发频率限制（407 REQUEST_LIMIT_EXCEEDED），请稍后重试或在配置中填写个人 application_id。"
                )
                if attempt < 2:
                    await asyncio.sleep(0.8 * (2**attempt))
                    continue
                raise last_error
            if reason in ("INVALID_APPLICATION_ID", "APPLICATION_IS_BLOCKED"):
                raise UserError(
                    f"WG 应用 ID 无效或不可用（{code} {reason}），请检查插件配置中的 application_id。"
                )
            if reason == "INVALID_ACCESS_TOKEN":
                raise UserError("登录授权已过期或无效，请重新发送“登录”或从网页端登录同步。")
            detail = f"{code} {reason}".strip()
            raise UserError(
                f"WG 拒绝了请求（代码 {detail}）。请检查账号，验证时可重新发送“登录”。"
            )
        raise last_error or UserError("WG 请求失败，请稍后再试。")

    async def find_account(self, server: str, nickname: str) -> dict:
        """Resolve an exact nickname, allowing a unique search result."""
        rows = await self.request(
            server, "/wows/account/list/", search=nickname, limit=10
        )
        rows = rows if isinstance(rows, list) else []
        exact = [
            row
            for row in rows
            if str(row.get("nickname", "")).casefold() == nickname.casefold()
        ]
        if exact:
            return exact[0]
        if len(rows) == 1:
            return rows[0]
        if not rows:
            raise UserError("没有找到该玩家，请检查服务器和昵称。")
        raise UserError(
            "找到多个相近昵称，请输入完整昵称："
            + "、".join(str(row["nickname"]) for row in rows[:5])
        )

    async def ship_metadata(self, server: str, ids: list[int]) -> dict:
        """Fetch metadata for every requested ship ID, skipping retired/event null entries."""
        output = {}
        ids = list(dict.fromkeys(ids))
        for offset in range(0, len(ids), 100):
            batch = ids[offset : offset + 100]
            data = await self.request(
                server,
                "/wows/encyclopedia/ships/",
                ship_id=batch,
                fields="ship_id,name,tier,nation,type,is_premium,is_special,images",
            )
            if not isinstance(data, dict):
                raise UserError("部分舰船资料获取不完整，已保留原船池，请稍后重试。")
            output.update(
                {
                    key: value
                    for key, value in data.items()
                    if isinstance(value, dict)
                }
            )
        if ids and not output:
            raise UserError("部分舰船资料获取不完整，已保留原船池，请稍后重试。")
        return output

    async def ensure_ship_icon(
        self,
        server: str,
        ship_id: int | str | None,
        icon_dir: Path,
        image_url: str | None = None,
    ) -> Path | None:
        """Return cached artwork, or let the card use its offline fallback."""
        try:
            if isinstance(ship_id, bool) or not isinstance(ship_id, (str, int)):
                return None
            sid = int(ship_id)
            if sid <= 0:
                return None
            async with self._icon_locks[sid]:
                target = icon_dir / f"{sid}.png"
                if target.is_file() and target.stat().st_size > 0:
                    return target

                url = https_image_url(image_url)
                if not url:
                    data = await self.request(
                        server if server in REGIONS else "asia",
                        "/wows/encyclopedia/ships/",
                        ship_id=sid,
                        fields="ship_id,images",
                    )
                    meta = data.get(str(sid)) if isinstance(data, dict) else None
                    url = _image_url(meta) if isinstance(meta, dict) else None
                    if not url:
                        return None
                return await self._download_icon(url, target)
        except Exception:
            # Neither WG outages nor an unwritable cache should interrupt a draw.
            return None

    async def _download_icon(self, url: str, target: Path) -> Path | None:
        await self.start()
        async with self.session.get(
            url, timeout=aiohttp.ClientTimeout(total=12), allow_redirects=False
        ) as response:
            if response.status != 200 or (response.content_length or 0) > ICON_LIMIT:
                return None
            content = bytearray()
            async for chunk in response.content.iter_chunked(64 * 1024):
                if len(content) + len(chunk) > ICON_LIMIT:
                    return None
                content.extend(chunk)
        if not content:
            return None
        await asyncio.to_thread(_write_icon, target, content)
        return target

    async def public_pool(self, server: str, account_id: int, translate) -> list[dict]:
        """Fetch the public battle-history snapshot, including sold ships."""
        data = await self.request(server, "/wows/ships/stats/", account_id=account_id)
        if (
            not isinstance(data, dict)
            or str(account_id) not in data
            or data[str(account_id)] is None
        ):
            raise UserError("无法读取该账号的公开战绩，请检查账号是否隐藏数据。")
        rows = data[str(account_id)]
        ids = list(
            dict.fromkeys(int(row["ship_id"]) for row in rows if row.get("ship_id"))
        )
        meta = await self.ship_metadata(server, ids)
        return [_pool_ship(sid, meta[str(sid)], translate) for sid in ids if str(sid) in meta]

    async def full_pool(
        self, server: str, account_id: int, token: str, translate
    ) -> list[dict]:
        """Require private access before treating a response as a full port."""
        data = await self.request(
            server,
            "/wows/account/info/",
            account_id=account_id,
            access_token=token,
            extra="private.port",
        )
        info = data.get(str(account_id)) if isinstance(data, dict) else None
        private = info.get("private") if isinstance(info, dict) else None
        if not isinstance(private, dict) or not isinstance(private.get("port"), list):
            raise UserError(
                "授权未能读取当前绑定账号的港口，请确认登录的是同一账号后重新授权。"
            )
        ids = list(dict.fromkeys(int(ship_id) for ship_id in private["port"]))
        meta = await self.ship_metadata(server, ids)
        return [_pool_ship(sid, meta[str(sid)], translate) for sid in ids if str(sid) in meta]
