"""AstrBot handler tests with isolated data and no WG requests."""

import importlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from test_core import FakeAPI

main = importlib.import_module("randomship_test_package.main")


class Event:
    def __init__(self, text="随机战舰", private=True, admin=False):
        self.text = text
        self.private = private
        self.admin = admin
        self.sent = []
        self.stopped = False

    def get_message_str(self):
        return self.text

    def get_sender_id(self):
        return "100"

    def is_private_chat(self):
        return self.private

    def is_admin(self):
        return self.admin

    def plain_result(self, text):
        return text

    def image_result(self, path):
        return path

    async def send(self, result):
        self.sent.append(result)

    def stop_event(self):
        self.stopped = True


class CommandTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        with patch.object(
            main.StarTools, "get_data_dir", return_value=Path(self.temporary.name)
        ):
            self.plugin = main.WowsRandomShip(
                None,
                {
                    "result_style": "text",
                    "auto_update_pool": False,
                    "callback_enabled": False,
                    "callback_public_base": "https://example.invalid",
                },
            )
        self.api = FakeAPI()
        self.plugin.service.client = self.api

    async def asyncTearDown(self):
        await self.plugin.terminate()
        self.temporary.cleanup()

    async def test_handler_accepts_both_normalized_and_slash_commands(self):
        for text in ("随机战舰 全部 10 战列舰", "/随机战舰 全部 10 战列舰"):
            event = Event(text)
            replies = [reply async for reply in self.plugin.random_ship(event)]
            self.assertIn("全部船池", replies[0])
            self.assertTrue(event.stopped)

    async def test_help_status_list_draw_and_unbind(self):
        event = Event()
        self.assertIn("更新港口", await self.plugin.dispatch(event, "100", "帮助"))
        self.assertIn("尚未绑定", await self.plugin.dispatch(event, "100", "状态"))
        await self.plugin.dispatch(event, "100", "绑定 亚服 test-player")
        self.assertIn("公开船池", await self.plugin.dispatch(event, "100", "我的 10"))
        self.assertIn(
            "测试战舰", await self.plugin.dispatch(event, "100", "列表 我的 10")
        )
        self.assertIn("已解绑", await self.plugin.dispatch(event, "100", "解绑"))

    async def test_update_port_and_repeated_verification(self):
        event = Event()
        await self.plugin.dispatch(event, "100", "绑定 亚服 test-player")
        for command in ("更新港口", "刷新港口", "refresh_port"):
            self.assertIn(
                "公开船池已更新", await self.plugin.dispatch(event, "100", command)
            )
        for attempt in range(2):
            self.assertIn(
                "redirect_uri", await self.plugin.dispatch(event, "100", "登录")
            )
            token = "a" * 32
            self.assertIn(
                "验证成功", await self.plugin.dispatch(event, "100", "验证 " + token)
            )
        self.assertEqual(self.api.full_calls, 2)

    async def test_group_credentials_are_rejected_before_parsing(self):
        with self.assertRaises(main.UserError):
            await self.plugin.dispatch(Event(private=False), "100", "验证 " + "a" * 32)
        self.assertEqual(self.api.full_calls, 0)

    async def test_status_image_error_has_a_working_plain_text_fallback(self):
        self.plugin.config["result_style"] = "image"
        with patch.object(
            self.plugin.cards, "render", side_effect=RuntimeError("synthetic failure")
        ):
            result = await self.plugin.dispatch(Event(), "100", "状态")
        self.assertIn("尚未绑定", result)

    async def test_default_draw_sends_an_image_without_yielding_empty_results(self):
        self.plugin.config.pop("result_style")
        event = Event("/随机战舰 全部 10 战列舰")
        replies = [reply async for reply in self.plugin.random_ship(event)]
        self.assertEqual(replies, [])
        self.assertEqual(len(event.sent), 1)
        self.assertTrue(Path(event.sent[0]).is_file())
        self.assertTrue(event.stopped)

    async def test_image_delivery_failure_falls_back_to_the_full_draw_text(self):
        self.plugin.config["result_style"] = "image"
        event = Event("/随机战舰 全部 10 战列舰")

        async def fail_send(_):
            raise ConnectionError("synthetic adapter rejection")

        event.send = fail_send
        replies = [reply async for reply in self.plugin.random_ship(event)]
        self.assertEqual(len(replies), 1)
        self.assertIn("本次随机舰船", replies[0])
        self.assertIn("全部船池", replies[0])
        self.assertIn("候选", replies[0])
        self.assertTrue(event.stopped)

    async def test_draw_render_failure_falls_back_before_sending(self):
        self.plugin.config["result_style"] = "image"
        event = Event("/随机战舰 全部 10 战列舰")
        with patch.object(
            self.plugin.cards,
            "render_ship",
            side_effect=OSError("synthetic disk error"),
        ):
            replies = [reply async for reply in self.plugin.random_ship(event)]
        self.assertIn("全部船池", replies[0])
        self.assertEqual(event.sent, [])

    async def test_global_update_permission_and_independent_pool(self):
        self.plugin.config["update_admin_only"] = True
        with self.assertRaises(main.UserError):
            await self.plugin.dispatch(Event(admin=False), "100", "更新")

        async def update():
            return "全船池已更新"

        with patch.object(self.plugin.pool, "update", side_effect=update):
            self.assertIn(
                "全船池", await self.plugin.dispatch(Event(admin=True), "100", "更新")
            )
        self.assertIsNone(self.plugin.store.get("100"))

    async def test_wwshelp(self):
        event = Event()
        replies = [reply async for reply in self.plugin.wws_help(event)]
        self.assertIn("/wws 帮助", replies[0])
        self.assertTrue(event.stopped)

    async def test_initialize_and_terminate_can_repeat(self):
        for _ in range(2):
            await self.plugin.initialize()
            self.assertFalse(self.plugin.client.session.closed)
            await self.plugin.terminate()
            self.assertTrue(self.plugin.client.session.closed)
