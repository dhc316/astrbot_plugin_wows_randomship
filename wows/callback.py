"""Nonce-protected login callbacks and trusted server-to-server port sync."""

import html
import os
import secrets

from aiohttp import web

from .constants import VERSION
from .domain import UserError


class CallbackServer:
    """Expose a small authorization endpoint without sharing account storage."""

    def __init__(
        self, service, host: str, port: int, path: str, sync_token: str = ""
    ):
        self.service = service
        self.host = host
        self.port = port
        self.path = "/" + path.strip("/")
        self.sync_token = sync_token.strip()
        self.runner = None
        self.site = None

    async def complete(self, request: web.Request) -> web.Response:
        """Complete an authorization using a single-use state."""
        try:
            if request.method == "POST":
                body = await request.json()
                if not isinstance(body, dict):
                    raise UserError("授权参数无效。")
                user = str(body.pop("qq", ""))
                state = str(body.pop("state", ""))
            else:
                body = dict(request.query)
                user = request.match_info.get("qq", "")
                state = request.match_info.get("state", "")
            if not user or len(user) > 128 or not 20 <= len(state) <= 128:
                raise UserError("登录链接无效，请重新发送 /随机战舰 登录。")
            result = await self.service.verify(user, body, state=state, automatic=True)
            payload, status = {"ok": True, "result": result}, 200
        except (UserError, ValueError, TypeError, KeyError) as exc:
            payload = {
                "ok": False,
                "message": str(exc)
                if isinstance(exc, UserError)
                else "授权参数无效，请重新登录。",
            }
            status = 400
        except Exception:
            payload, status = (
                {"ok": False, "message": "授权处理暂时失败，请稍后重试。"},
                503,
            )
        headers = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}
        if request.method == "POST" or "application/json" in request.headers.get(
            "Accept", ""
        ):
            return web.json_response(payload, status=status, headers=headers)
        result = payload.get("result", {})
        message = (
            f"{result.get('nickname', '')} 的完整港口已更新，共 {result.get('count', 0)} 艘。"
            if payload["ok"]
            else payload["message"]
        )
        page = '<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>港口授权</title><body style="margin:0;padding:12vh 24px;background:#edf4f3;color:#173e48;font:18px/1.8 system-ui;text-align:center"><h1>'
        page += "港口已就绪" if payload["ok"] else "授权尚未完成"
        page += (
            "</h1><p>"
            + html.escape(message)
            + "</p><p>回到机器人发送 /随机战舰 我的 即可。</p><script>history.replaceState(null,'',location.pathname)</script></body></html>"
        )
        return web.Response(
            text=page, content_type="text/html", status=status, headers=headers
        )

    async def web_sync(self, request: web.Request) -> web.Response:
        """Accept a verified port from a local bridge or authenticated remote bridge."""
        headers = {"Cache-Control": "no-store"}
        try:
            # Unlike /complete, this endpoint receives no WG token or login nonce.
            secret = self.sync_token or os.environ.get("WOWS_WEB_SYNC_TOKEN")
            if secret:
                if not secrets.compare_digest(
                    request.headers.get("Authorization", "").encode(),
                    f"Bearer {secret}".encode(),
                ):
                    raise UserError("站点同步凭证无效。")
            elif request.remote not in {"127.0.0.1", "::1"} or any(
                key in request.headers
                for key in ("Origin", "Forwarded", "X-Forwarded-For", "X-Real-IP")
            ):
                raise UserError("仅允许本机站点服务同步，请配置站点同步凭证。")

            body = await request.json()
            if not isinstance(body, dict):
                raise UserError("港口同步参数无效。")
            result = await self.service.sync_from_web(
                server=body["server"],
                account_id=body["account_id"],
                nickname=body["nickname"],
                ships=body["ships"],
                qq=body.get("qq", ""),
            )
        except Exception as exc:
            message = (
                str(exc) if isinstance(exc, UserError) else "港口同步失败，请检查参数。"
            )
            return web.json_response(
                {"ok": False, "message": message}, status=400, headers=headers
            )
        return web.json_response({"ok": True, "result": result}, headers=headers)

    async def ping(self, request: web.Request) -> web.Response:
        """Expose service availability without account information."""
        return web.json_response(
            {"ok": True, "service": "wows-random-ship", "version": VERSION}
        )

    async def start(self) -> None:
        """Bind the configured local callback port."""
        app = web.Application(client_max_size=2 * 1024 * 1024)
        app.router.add_post(self.path + "/complete", self.complete)
        app.router.add_post(self.path + "/web-sync", self.web_sync)
        app.router.add_get(self.path + "/{qq}/{state}/", self.complete)
        app.router.add_get(self.path + "/{qq}/{state}", self.complete)
        app.router.add_get("/wows/ping", self.ping)
        self.runner = web.AppRunner(app, access_log=None)
        try:
            await self.runner.setup()
            self.site = web.TCPSite(self.runner, self.host, self.port)
            await self.site.start()
        except BaseException:
            await self.stop()
            raise

    async def stop(self) -> None:
        """Drain active callbacks and release the listener."""
        if self.runner is not None:
            await self.runner.cleanup()
        self.site = self.runner = None
