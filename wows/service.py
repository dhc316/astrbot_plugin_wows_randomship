"""Account operations, repeated authorization, and per-user serialization."""

import asyncio
import copy
import secrets
import time
from collections import defaultdict
from urllib.parse import quote, urlencode, urlsplit

from .constants import REGION_LABELS, REGIONS
from .domain import UserError

LOGIN_TTL = 900


class PortService:
    """Own account transitions while leaving platform and UI code outside."""

    def __init__(self, store, client, pool, public_base: str, callback_path: str):
        self.store = store
        self.client = client
        self.pool = pool
        self.public_base = public_base.rstrip("/")
        self.callback_path = "/" + callback_path.strip("/")
        self.locks = defaultdict(asyncio.Lock)

    def snapshot(self, record: dict, ships: list[dict], source: str) -> dict:
        """Build a detached, self-describing account snapshot."""
        result = copy.deepcopy(record)
        result.update(verified=source == "full", updated_at=int(time.time()))
        result["pool"] = {
            "ships": ships,
            "count": len(ships),
            "source": source,
            "fetched_at": int(time.time()),
            "server": record["server"],
            "account_id": record["account_id"],
            "nickname": record["nickname"],
        }
        return result

    def require_account(self, user: str) -> dict:
        """Return a bound account or a player-facing instruction."""
        record = self.store.get(user)
        if not record:
            raise UserError("请先绑定账号：/随机战舰 绑定 亚服 你的昵称")
        return record

    async def bind(self, user: str, server: str, nickname: str) -> tuple[dict, bool]:
        """Fetch first, then atomically replace a binding."""
        async with self.locks[user]:
            previous = self.store.get(user)
            if (
                previous
                and previous.get("server") == server
                and str(previous.get("nickname", "")).casefold() == nickname.casefold()
                and previous.get("pool") is not None
            ):
                return previous, True
            target = await self.client.find_account(server, nickname)
            account_id = int(target["account_id"])
            if (
                previous
                and previous.get("server") == server
                and int(previous.get("account_id", 0)) == account_id
            ):
                return previous, True
            ships = await self.client.public_pool(
                server, account_id, self.pool.translate
            )
            record = {
                "qq": user,
                "server": server,
                "server_label": REGION_LABELS[server],
                "account_id": account_id,
                "nickname": str(target["nickname"]),
                "bound_at": int(time.time()),
            }
            record = self.snapshot(record, ships, "public")
            await self.store.put(user, record)
            return record, False

    async def refresh_public(self, user: str) -> dict:
        """Refresh the public snapshot and permit another full-port login."""
        async with self.locks[user]:
            previous = self.require_account(user)
            ships = await self.client.public_pool(
                previous["server"], int(previous["account_id"]), self.pool.translate
            )
            record = self.snapshot(previous, ships, "public")
            for key in (
                "access_token",
                "token_expires_at",
                "login_state",
                "login_state_at",
                "completed_login",
            ):
                record.pop(key, None)
            await self.store.put(user, record)
            return record

    async def login(self, user: str) -> str:
        """Create a fresh, single-use login even for a verified account."""
        async with self.locks[user]:
            record = self.require_account(user)
            address = urlsplit(self.public_base)
            if (
                address.scheme not in {"http", "https"}
                or not address.netloc
                or address.query
                or address.fragment
            ):
                raise UserError("请管理员先配置 Django 站点地址 callback_public_base。")
            state = secrets.token_urlsafe(32)
            record.update(login_state=state, login_state_at=int(time.time()))
            record.pop("completed_login", None)
            await self.store.put(user, record)
            redirect = f"{self.public_base}{self.callback_path}/{quote(user, safe='')}/{state}/"
            return (
                REGIONS[record["server"]]["auth"]
                + "/wot/auth/login/?"
                + urlencode(
                    {
                        "application_id": self.client.application_id,
                        "redirect_uri": redirect,
                    }
                )
            )

    async def verify(
        self, user: str, params: dict, state: str = "", automatic: bool = False
    ) -> dict:
        """Validate the expected account and persist a complete port.

        Args:
            user: The callback target or authenticated message sender.
            params: WG authorization fields.
            state: The nonce carried by the callback URL.
            automatic: Whether the untrusted web callback invoked this operation.

        Returns:
            A public result without credentials.

        Raises:
            UserError: State, account, authorization, or persistence failed.
        """
        async with self.locks[user]:
            record = self.require_account(user)
            if automatic or state:
                completed = record.get("completed_login") or {}
                if (
                    state
                    and completed.get("state") == state
                    and time.time() - completed.get("at", 0) < 300
                ):
                    return completed["result"]
                expected = str(record.get("login_state") or "")
                if (
                    not state
                    or not expected
                    or not secrets.compare_digest(state, expected)
                ):
                    raise UserError(
                        "登录链接无效或已被替换，请重新发送 /随机战舰 登录。"
                    )
                age = time.time() - int(record.get("login_state_at") or 0)
                if age < 0 or age > LOGIN_TTL:
                    raise UserError("登录链接已过期，请重新发送 /随机战舰 登录。")
            if params.get("status") not in (None, "", "ok"):
                raise UserError("此次授权没有完成，请重新登录并允许读取港口。")
            token = str(params.get("access_token") or "").strip()
            if not token or len(token) > 1024:
                raise UserError(
                    "没有收到有效令牌，请重新登录或在私聊提交完整回调网址。"
                )
            try:
                supplied = int(params.get("account_id") or record["account_id"])
            except (TypeError, ValueError) as exc:
                raise UserError("回调账号参数无效，请重新登录。") from exc
            if supplied != int(record["account_id"]):
                raise UserError("登录账号与当前绑定账号不一致，请使用已绑定账号登录。")
            ships = await self.client.full_pool(
                record["server"], supplied, token, self.pool.translate
            )
            updated = self.snapshot(record, ships, "full")
            updated.update(verified_at=int(time.time()))
            for key in (
                "access_token",
                "token_expires_at",
                "login_state",
                "login_state_at",
            ):
                updated.pop(key, None)
            result = {
                "nickname": updated["nickname"],
                "server_label": REGION_LABELS[updated["server"]],
                "account_id": supplied,
                "count": len(ships),
                "updated_at": updated["pool"]["fetched_at"],
            }
            if state:
                updated["completed_login"] = {
                    "state": state,
                    "at": int(time.time()),
                    "result": result,
                }
            await self.store.put(user, updated)
            return result

    async def unbind(self, user: str) -> None:
        """Remove the account and pending login under the same user lock."""
        async with self.locks[user]:
            self.require_account(user)
            await self.store.put(user, None)
