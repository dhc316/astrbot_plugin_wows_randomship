"""Bounded asynchronous WG requests shared by account operations."""

import asyncio
import ssl

import aiohttp

from .constants import REGIONS
from .domain import UserError, normalize_ship


class WowsClient:
    """Reuse a single connection pool and application-wide request limiter."""

    def __init__(self, application_id: str, insecure: bool = False):
        self.application_id = application_id
        self.insecure = insecure
        self.session: aiohttp.ClientSession | None = None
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
        await self.start()
        async with self._rate_lock:
            loop = asyncio.get_running_loop()
            await asyncio.sleep(max(0, 0.14 - (loop.time() - self._last_request)))
            self._last_request = loop.time()
        values = {"application_id": self.application_id}
        values.update(
            {
                key: ",".join(map(str, val)) if isinstance(val, list) else str(val)
                for key, val in params.items()
            }
        )
        try:
            async with self.session.get(
                REGIONS[server]["api"] + route, params=values
            ) as response:
                if response.status != 200:
                    raise UserError(
                        f"WG 服务暂不可用（HTTP {response.status}），请稍后再试。"
                    )
                payload = await response.json(content_type=None)
        except (aiohttp.ClientError, TimeoutError, ValueError) as exc:
            raise UserError("WG 请求失败或超时，请稍后再试；原船池未更改。") from exc
        if not isinstance(payload, dict):
            raise UserError("WG 返回了无法识别的数据，原船池未更改。")
        if payload.get("status") != "ok":
            code = str((payload.get("error") or {}).get("code") or "未知")
            raise UserError(
                f"WG 拒绝了请求（代码 {code}）。请检查账号，验证时可重新发送“登录”。"
            )
        return payload.get("data")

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
        """Fetch complete metadata for every requested ship ID."""
        output = {}
        ids = list(dict.fromkeys(ids))
        for offset in range(0, len(ids), 100):
            data = await self.request(
                server,
                "/wows/encyclopedia/ships/",
                ship_id=ids[offset : offset + 100],
                fields="ship_id,name,tier,nation,type,is_premium",
            )
            if isinstance(data, dict):
                output.update(
                    {
                        key: value
                        for key, value in data.items()
                        if isinstance(value, dict)
                    }
                )
        if any(str(ship_id) not in output for ship_id in ids):
            raise UserError("部分舰船资料获取不完整，已保留原船池，请稍后重试。")
        return output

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
        return [
            normalize_ship(
                {
                    **meta[str(ship_id)],
                    "ship_id": ship_id,
                    "name_en": meta[str(ship_id)]["name"],
                    "name": translate(meta[str(ship_id)]["name"]),
                }
            )
            for ship_id in ids
        ]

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
        return [
            normalize_ship(
                {
                    **meta[str(ship_id)],
                    "ship_id": ship_id,
                    "name_en": meta[str(ship_id)]["name"],
                    "name": translate(meta[str(ship_id)]["name"]),
                }
            )
            for ship_id in ids
        ]
