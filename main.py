"""WOWS random ships: local draws, public refresh, and repeatable full ports."""

from __future__ import annotations

import asyncio
import json
import random
import re
import warnings
from datetime import datetime
from pathlib import Path

from astrbot.api import logger
from astrbot.api.event import AstrMessageEvent, filter
from astrbot.api.star import Context, Star

try:
    from astrbot.api.event import MessageChain
except ImportError:
    MessageChain = None  # type: ignore[assignment]

try:
    from astrbot.api.star import StarTools
except ImportError:
    StarTools = None  # type: ignore[assignment]

try:
    from astrbot.api.star import register as _astrbot_register
except ImportError:
    _astrbot_register = None

try:
    import astrbot.api.message_components as _Comp
except ImportError:
    _Comp = None

from .wows.callback import CallbackServer
from .wows.cards import Cards
from .wows.client import WowsClient
from .wows.constants import (
    DISPLAY_NAME,
    NATION_LABELS,
    PLUGIN_NAME,
    REGION_ALIASES,
    REGION_LABELS,
    SUBCOMMAND_ALIASES,
    TYPE_LABELS,
    VERSION,
)
from .wows.domain import UserError, filter_ships, oauth_params, parse_query
from .wows.pool import FleetPool
from .wows.service import PortService
from .wows.storage import AccountStore

HELP = [
    "/随机战舰 [等级] [舰种] [国家]：随机抽船",
    "例：/随机战舰 8-11 驱逐舰 美 日",
    "我的 / 全部：指定个人船池或全船池",
    "/随机战舰 绑定 亚服 昵称：先获取公开船池",
    "/随机战舰 更新港口：重新获取公开船池",
    "/随机战舰 登录：授权获取完整港口，可重复登录",
    "/随机战舰 验证 <回调网址>：私聊手动验证",
    "/随机战舰 状态 / 解绑：查看或删除绑定",
    "/随机战舰 列表 10 驱逐舰：查看匹配船名",
    "/随机战舰 更新：仅更新全船池资料",
    "同组条件取并集，不同组条件取交集。",
    "公开船池含历史出战船，完整港口来自本次授权。",
]


def _needs_legacy_register() -> bool:
    """Apply @register only on AstrBot <= v3.5.19 (v3.5.20+ / v4.x auto-discovers Star)."""
    try:
        from astrbot import __version__ as ver

        parts = tuple(int(p) for p in re.findall(r"\d+", str(ver))[:3])
        return len(parts) >= 2 and parts <= (3, 5, 19)
    except Exception:
        return True


def _compat_register(name: str, author: str, desc: str, version: str, repo: str):
    if _astrbot_register is not None and _needs_legacy_register():
        def _apply(cls):
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", DeprecationWarning)
                return _astrbot_register(name, author, desc, version, repo)(cls)
        return _apply
    return lambda cls: cls


def _resolve_data_dir(plugin_name: str) -> Path:
    """Support AstrBot v4 StarTools.get_data_dir(name), v3.5 no-arg, and v3.4 fallback."""
    if StarTools is not None and hasattr(StarTools, "get_data_dir"):
        try:
            return Path(StarTools.get_data_dir(plugin_name))
        except TypeError:
            try:
                return Path(StarTools.get_data_dir())
            except Exception:
                pass
        except Exception:
            pass
    fallback = Path("data") / "plugin_data" / plugin_name
    fallback.mkdir(parents=True, exist_ok=True)
    return fallback


def _event_text(event) -> str:
    if hasattr(event, "get_message_str"):
        text = event.get_message_str()
        if isinstance(text, str):
            return text.strip()
    return str(getattr(event, "message_str", "") or "").strip()


def _stop_event(event) -> None:
    if hasattr(event, "stop_event"):
        event.stop_event()


def _is_private_chat(event) -> bool:
    if hasattr(event, "is_private_chat"):
        return bool(event.is_private_chat())
    if hasattr(event, "get_group_id"):
        return not bool(event.get_group_id())
    return False


def _is_admin(event) -> bool:
    if hasattr(event, "is_admin"):
        return bool(event.is_admin())
    return False


async def _send_text(event, text: str) -> None:
    if MessageChain is not None:
        await event.send(MessageChain().message(text))
    else:
        await event.send(event.plain_result(text))


@_compat_register(
    PLUGIN_NAME,
    "dhc316",
    "战舰世界的随机抽船工具，支持公开船池与登录获取完整港口。",
    VERSION,
    "https://github.com/dhc316/astrbot_plugin_wows_randomship",
)
class WowsRandomShip(Star):
    """Keep message handling separate from account and catalog transactions."""

    def __init__(self, context: Context, config: dict | None = None):
        super().__init__(context)
        self.config = config if config is not None else {}
        self.data_dir = _resolve_data_dir(PLUGIN_NAME)
        self.directory = self.data_dir
        package = Path(__file__).resolve().parent
        self.store = AccountStore(self.directory)
        self.store.load()
        self.pool = FleetPool(self.directory / "pool", package / "ships")
        self.pool.load()
        self.client = WowsClient(
            str(
                self.config.get("application_id") or "e819a6c834b845a043138732b3293a65"
            ),
            bool(self.config.get("allow_insecure_ssl", False)),
        )
        self.service = PortService(
            self.store,
            self.client,
            self.pool,
            str(self.config.get("callback_public_base") or ""),
            str(self.config.get("callback_path") or "/wows/callback"),
        )
        self.cards = Cards(
            self.directory / "cards", self.directory / "font.ttf", package / "logo.png"
        )
        self.callback = None
        self.background = None
        self._started = False
        self._init_lock: asyncio.Lock | None = None

    async def _ensure_started(self) -> None:
        """Lazily initialize on older AstrBot v3.x releases that do not call initialize()."""
        if self._started:
            return
        if self._init_lock is None:
            self._init_lock = asyncio.Lock()
        async with self._init_lock:
            if not self._started:
                await self.initialize()

    async def initialize(self) -> None:
        """Start shared HTTP, optional callbacks, and catalog maintenance."""
        if self._started:
            return
        await self.client.start()
        if self.config.get("callback_enabled", True):
            self.callback = CallbackServer(
                self.service,
                str(self.config.get("callback_host") or "0.0.0.0"),
                int(self.config.get("callback_port") or 6187),
                self.service.callback_path,
                sync_token=str(self.config.get("web_sync_token") or ""),
            )
            try:
                await self.callback.start()
            except OSError:
                logger.warning(
                    "WOWS callback listener unavailable; manual verification remains available."
                )
                self.callback = None
        self.background = asyncio.create_task(
            self.maintain_catalog(), name="wows-catalog"
        )
        self._started = True
        logger.info(
            "WOWS random ship v%s ready; catalog=%s", VERSION, len(self.pool.ships)
        )

    async def terminate(self) -> None:
        """Drain callbacks and stop background work before closing HTTP."""
        self._started = False
        if self.callback:
            await self.callback.stop()
            self.callback = None
        if self.background:
            self.background.cancel()
            try:
                await self.background
            except asyncio.CancelledError:
                pass
            self.background = None
        await self.client.close()

    async def maintain_catalog(self) -> None:
        """Retry catalog failures on a bounded background schedule."""
        initial = not self.pool.ships
        while True:
            if initial:
                try:
                    await self.pool.update()
                except UserError:
                    logger.warning(
                        "WOWS catalog update failed; keeping the previous snapshot."
                    )
                initial = False
            if not self.config.get("auto_update_pool", True):
                return
            days = max(1, int(self.config.get("update_interval_days") or 7))
            await asyncio.sleep(days * 86400 if self.pool.ships else 300)
            initial = True

    async def card_reply(
        self,
        event,
        title: str,
        subtitle: str,
        lines: list[str],
        key="",
        *,
        ship=None,
        source="",
        condition="",
        candidates=0,
        verified=None,
        icon_path: Path | None = None,
    ):
        """Send the local card; fall back if either rendering or delivery fails."""
        text = "\n".join([title, subtitle, *lines])
        if self.config.get("result_style", "image") == "text":
            return event.plain_result(text)
        try:
            if ship is None:
                path = await asyncio.to_thread(
                    self.cards.render, title, subtitle, lines, key
                )
            else:
                path = await asyncio.to_thread(
                    self.cards.render_ship,
                    ship,
                    source,
                    condition,
                    candidates,
                    verified,
                    icon_path=icon_path,
                )
            if hasattr(event, "image_result"):
                await event.send(event.image_result(str(path)))
            elif _Comp is not None and hasattr(event, "chain_result"):
                await event.send(event.chain_result([_Comp.Image.fromFileSystem(str(path))]))
            else:
                return event.plain_result(text)
            return None
        except Exception as exc:
            logger.warning(
                "WOWS card rendering/delivery failed (%s); using plain text.",
                type(exc).__name__,
            )
            return event.plain_result(text)

    @filter.command("随机战舰")
    async def random_ship(self, event: AstrMessageEvent):
        """Draw a ship or manage an account; use /随机战舰 帮助 for usage."""
        raw = _event_text(event)
        raw = re.sub(r"^/?随机战舰(?:\s+|[，,:：]+|$)", "", raw, count=1).strip()
        try:
            await self._ensure_started()
            if len(raw) > 4096:
                raise UserError("输入内容过长，请检查指令。")
            result = await self.dispatch(event, str(event.get_sender_id()), raw)
            if result is not None:
                yield result
        except UserError as exc:
            yield event.plain_result(str(exc))
        except Exception as exc:
            logger.error("WOWS command failed (%s).", type(exc).__name__)
            yield event.plain_result(
                "处理暂时失败，原船池未主动清空，请稍后重试或联系管理员。"
            )
        finally:
            _stop_event(event)

    async def dispatch(self, event, user: str, raw: str):
        """Route one command without splitting callback query strings."""
        pieces = re.split(r"[\s,，、]+", raw, maxsplit=1)
        head, rest = pieces[0].lower(), pieces[1] if len(pieces) > 1 else ""
        action = SUBCOMMAND_ALIASES.get(head)
        if "access_token=" in raw or raw.startswith(("https://", "http://")):
            action, rest = "verify", raw
        if action == "help":
            return await self.card_reply(
                event,
                DISPLAY_NAME,
                "本地抽船 · 港口快照 · 重复授权",
                HELP,
                "help-" + VERSION,
            )
        if action == "bind":
            values = rest.split(maxsplit=1)
            if len(values) != 2 or values[0].lower() not in REGION_ALIASES:
                raise UserError("用法：/随机战舰 绑定 <亚服/欧服/美服/俄服> <昵称>")
            await _send_text(event, "正在查询账号并获取公开船池…")
            record, reused = await self.service.bind(
                user, REGION_ALIASES[values[0].lower()], values[1].strip()
            )
            return await self.card_reply(
                event,
                "已复用绑定" if reused else "绑定成功",
                "已获取账号公开船池",
                [
                    f"账号：{record['nickname']} · {REGION_LABELS[record['server']]}",
                    f"公开船池：{record['pool']['count']} 艘",
                    "/随机战舰 登录：获取完整港口",
                    "/随机战舰 更新港口：刷新公开船池",
                ],
            )
        if action == "refresh_port":
            await _send_text(event, "正在更新个人公开船池…")
            record = await self.service.refresh_public(user)
            return await self.card_reply(
                event,
                "公开船池已更新",
                f"共 {record['pool']['count']} 艘舰船",
                ["当前船池：公开出战记录", "/随机战舰 登录：可再次验证，获取完整港口"],
            )
        if action == "login":
            url = await self.service.login(user)
            return event.plain_result(
                "打开 WG 授权页面，15 分钟内有效：\n"
                + url
                + "\n授权后 Django 网页会显示港口更新结果。可随时重复登录；自动回跳不可达时，请私聊提交回调网址：/随机战舰 验证 <网址>"
            )
        if action == "verify":
            if not _is_private_chat(event):
                raise UserError("请私聊发送验证指令，避免在群中暴露授权凭证。")
            params = oauth_params(rest)
            if not params.get("access_token"):
                site_path = str(self.config.get("site_data_path") or "")
                if site_path:
                    try:
                        data = await asyncio.to_thread(
                            Path(site_path).read_text, encoding="utf-8-sig"
                        )
                        source = json.loads(data).get("players", {}).get(user, {})
                        current = self.service.require_account(user)
                        if source.get("server") not in (None, "", current["server"]):
                            raise UserError(
                                "站点记录的服务器与绑定不一致，请重新登录。"
                            )
                        params = {
                            key: source[key]
                            for key in ("access_token", "account_id")
                            if key in source
                        }
                    except (OSError, ValueError, AttributeError) as exc:
                        raise UserError(
                            "站点记录暂不可读，请重新登录后私聊提交回调网址。"
                        ) from exc
            result = await self.service.verify(
                user, params, state=str(params.get("state") or "")
            )
            return await self.card_reply(
                event,
                "验证成功",
                "完整港口已更新",
                [
                    f"账号：{result['nickname']}",
                    f"完整港口：{result['count']} 艘",
                    "/随机战舰 我的：从自己的港口抽船",
                ],
            )
        if action == "unbind":
            await self.service.unbind(user)
            return await self.card_reply(
                event,
                "已解绑",
                "之后抽船使用全船池",
                ["个人船池和待处理登录状态已删除。"],
            )
        if action == "status":
            record = self.store.get(user)
            lines = ["尚未绑定。发送 /随机战舰 绑定 亚服 昵称"]
            if record:
                pool = record.get("pool") or {}
                fetched_at = pool.get("fetched_at") or 0
                stamp = (
                    datetime.fromtimestamp(fetched_at).strftime("%Y-%m-%d %H:%M")
                    if fetched_at > 0
                    else "未知"
                )
                lines = [
                    f"账号：{record['nickname']} · {REGION_LABELS[record['server']]}",
                    f"账号 ID：{record['account_id']}",
                    f"当前船池：{'完整港口' if record.get('verified') else '公开船池（待验证）'}",
                    f"数量：{pool.get('count', 0)} 艘 · 快照时间：{stamp}",
                    "更新港口 → 刷新公开船池；登录 → 重新授权完整港口",
                ]
            return await self.card_reply(
                event, "账号状态", f"全船池 {len(self.pool.ships)} 艘", lines
            )
        if action == "update":
            if self.config.get("update_admin_only", False) and not _is_admin(event):
                raise UserError("只有管理员可以更新全船池。")
            await _send_text(event, "正在更新全船池资料…")
            return await self.card_reply(
                event,
                "全船池资料",
                "仅更新全船池，不刷新个人港口",
                [await self.pool.update()],
            )
        query = parse_query(rest if action in ("mine", "list") else raw)
        record = self.store.get(user)
        personal = (record or {}).get("pool", {}).get("ships", [])
        use_mine = query.source == "mine" or (query.source == "auto" and bool(personal))
        if use_mine and not record:
            raise UserError("请先绑定账号：/随机战舰 绑定 亚服 昵称")
        ships = personal if use_mine else self.pool.ships
        label = (
            ("完整港口" if record and record.get("verified") else "公开船池")
            if use_mine
            else "全部船池"
        )
        if not ships:
            raise UserError(
                "个人船池为空，请更新港口或重新登录验证。"
                if use_mine
                else "全船池尚未就绪，请稍后重试。"
            )
        matched = filter_ships(ships, query)
        if not matched:
            raise UserError(
                f"没有符合条件的船：{query.describe()}。当前使用{label}，共 {len(ships)} 艘。"
            )
        if action == "list":
            lines = [f"{query.describe()} · {label} · 共 {len(matched)} 艘"]
            lines.extend(
                f"{index}. {ship['name']}（T{ship.get('tier', '?')}）"
                for index, ship in enumerate(matched[:100], 1)
            )
            if len(matched) > 100:
                lines.append("仅显示前 100 艘，请缩小条件。")
            return await self.card_reply(event, "匹配舰船", lines[0], lines[1:])
        chosen = random.choice(matched)
        try:
            icon_path = await self.client.ensure_ship_icon(
                (record or {}).get("server", "asia"),
                chosen.get("ship_id"),
                self.data_dir / "ship_icons",
                chosen.get("image_url"),
            )
        except Exception:
            icon_path = None
        lines = [
            f"{TYPE_LABELS.get(chosen.get('type'), chosen.get('type', ''))} · T{chosen.get('tier', '?')} · {NATION_LABELS.get(chosen.get('nation'), chosen.get('nation', ''))}",
            f"船池：{label}",
            f"条件：{query.describe()}",
            f"候选：{len(matched)} 艘",
        ]
        return await self.card_reply(
            event,
            str(chosen["name"]),
            "本次随机舰船",
            lines,
            ship=chosen,
            source=label,
            condition=query.describe(),
            candidates=len(matched),
            verified=bool(record.get("verified")) if use_mine and record else None,
            icon_path=icon_path,
        )

    @filter.command("wwshelp")
    async def wws_help(self, event: AstrMessageEvent):
        """Show the local overview of the World of Warships tools."""
        try:
            result = await self.card_reply(
                event,
                "战舰世界工具",
                "指令总览",
                [
                    "随机抽船：/随机战舰 帮助",
                    "港口刷新：/随机战舰 更新港口",
                    "完整港口：/随机战舰 登录（支持重复验证）",
                    "单场纪录：/wws 帮助",
                    "开箱模拟：/开小箱 /开箱 /开超箱",
                    "加点配件：/加点",
                ],
                "wwshelp-" + VERSION,
            )
            if result is not None:
                yield result
        finally:
            _stop_event(event)
