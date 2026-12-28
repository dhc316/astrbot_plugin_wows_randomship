"""Offline behavioral tests for accounts, catalog filtering, and callbacks."""

import asyncio
import hashlib
import importlib
import io
import json
import os
import sys
import tempfile
import time
import types
import unittest
import zipfile
from pathlib import Path
from unittest.mock import MagicMock, patch
from urllib.parse import parse_qs, urlsplit

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
package = types.ModuleType("randomship_test_package")
package.__path__ = [str(ROOT)]
sys.modules[package.__name__] = package
domain = importlib.import_module(package.__name__ + ".wows.domain")
storage = importlib.import_module(package.__name__ + ".wows.storage")
service_module = importlib.import_module(package.__name__ + ".wows.service")
cards = importlib.import_module(package.__name__ + ".wows.cards")
client_module = importlib.import_module(package.__name__ + ".wows.client")
pool_module = importlib.import_module(package.__name__ + ".wows.pool")

SHIP = {
    "ship_id": 1,
    "name": "测试战舰",
    "tier": 10,
    "nation": "usa",
    "type": "Battleship",
}
WEB_SHIP = {**SHIP, "ship_id": 2, "name": "未出战战舰", "is_special": True}
ICON_URL = "https://example.invalid/1.png"
ICON_PIXEL = (1, 2, 3)


def tiny_png():
    buffer = io.BytesIO()
    Image.new("RGB", (8, 4), ICON_PIXEL).save(buffer, "PNG")
    return buffer.getvalue()


class FakeAPI:
    application_id = "test-application"

    def __init__(self):
        self.public_calls = 0
        self.full_calls = 0
        self.fail = False

    async def find_account(self, server, nickname):
        return {"account_id": 42, "nickname": nickname}

    async def public_pool(self, *args):
        self.public_calls += 1
        if self.fail:
            raise domain.UserError("synthetic network failure")
        return [dict(SHIP)]

    async def full_pool(self, *args):
        self.full_calls += 1
        if self.fail:
            raise domain.UserError("synthetic token failure")
        return [dict(SHIP), {**SHIP, "ship_id": 2, "name": "未出战战舰"}]


class AccountTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.store = storage.AccountStore(Path(self.temporary.name))
        self.store.load()
        self.api = FakeAPI()
        self.service = service_module.PortService(
            self.store,
            self.api,
            types.SimpleNamespace(translate=lambda name: name),
            "https://example.invalid",
            "/wows/callback",
        )
        await self.service.bind("100", "asia", "test-player")

    async def asyncTearDown(self):
        self.temporary.cleanup()

    async def test_binding_reuses_only_same_region(self):
        await self.service.bind("100", "asia", "test-player")
        self.assertEqual(self.api.public_calls, 1)
        await self.service.bind("100", "eu", "test-player")
        self.assertEqual(self.api.public_calls, 2)
        self.assertEqual(self.store.get("100")["server"], "eu")

    async def test_web_sync_creates_explicit_binding_and_refreshes_existing_match(self):
        result = await self.service.sync_from_web(
            "asia", 42, "renamed", [SHIP, WEB_SHIP], qq="200"
        )
        self.assertCountEqual(result["synced_qqs"], ["100", "200"])
        self.assertEqual(result["count"], 2)
        reloaded = storage.AccountStore(self.store.path.parent)
        reloaded.load()
        for qq in ("100", "200"):
            record = reloaded.get(qq)
            self.assertEqual(record["qq"], qq)
            self.assertEqual((record["server"], record["account_id"]), ("asia", 42))
            self.assertEqual(record["nickname"], "renamed")
            self.assertIs(record["verified"], True)
            pool = record["pool"]
            self.assertEqual((pool["source"], pool["count"]), ("full", 2))
            self.assertEqual([s["ship_id"] for s in pool["ships"]], [1, 2])
            self.assertTrue(pool["ships"][1]["is_special"])

    async def test_web_sync_without_qq_replaces_only_matching_ports_on_disk(self):
        await self.service.bind("200", "asia", "second")
        await self.service.bind("300", "eu", "test-player")
        with patch.object(
            self.api,
            "find_account",
            return_value={"account_id": 43, "nickname": "other"},
        ):
            await self.service.bind("400", "asia", "other")
        before = self.store.all_players()
        result = await self.service.sync_from_web(
            "asia", 42, "renamed", [WEB_SHIP], qq=""
        )
        self.assertCountEqual(result["synced_qqs"], ["100", "200"])
        players = json.loads(self.store.path.read_text(encoding="utf-8"))["players"]
        self.assertEqual(players.keys(), before.keys())
        for qq in ("100", "200"):
            self.assertIs(players[qq]["verified"], True)
            pool = players[qq]["pool"]
            self.assertEqual(pool["source"], "full")
            self.assertEqual([s["ship_id"] for s in pool["ships"]], [2])
        for qq in ("300", "400"):
            self.assertEqual(players[qq], before[qq])

    async def test_web_sync_explicit_qq_updates_a_different_previous_binding(self):
        await self.service.sync_from_web("eu", 43, "new-player", [WEB_SHIP], qq="100")
        record = self.store.get("100")
        self.assertEqual((record["server"], record["account_id"]), ("eu", 43))
        self.assertIs(record["verified"], True)
        self.assertEqual(record["pool"]["source"], "full")
        self.assertEqual([s["ship_id"] for s in record["pool"]["ships"]], [2])

    async def test_full_login_then_public_refresh_then_second_full_login(self):
        for cycle in range(2):
            url = await self.service.login("100")
            redirect = parse_qs(urlsplit(url).query)["redirect_uri"][0]
            state = redirect.rstrip("/").rsplit("/", 1)[1]
            result = await self.service.verify(
                "100", {"access_token": "synthetic", "account_id": 42}, state, True
            )
            self.assertEqual(result["count"], 2)
            self.assertTrue(self.store.get("100")["verified"])
            self.assertNotIn("access_token", self.store.get("100"))
            if cycle == 0:
                await self.service.refresh_public("100")
                self.assertFalse(self.store.get("100")["verified"])
                self.assertEqual(self.store.get("100")["pool"]["count"], 1)
        self.assertEqual(self.api.full_calls, 2)

    async def test_verified_account_can_immediately_login_again(self):
        await self.service.verify("100", {"access_token": "synthetic"})
        first = await self.service.login("100")
        second = await self.service.login("100")
        self.assertNotEqual(first, second)

    async def test_callback_rejects_missing_wrong_and_expired_state(self):
        await self.service.login("100")
        for state in ("", "wrong-state"):
            with self.assertRaises(domain.UserError):
                await self.service.verify(
                    "100", {"access_token": "synthetic"}, state, True
                )
        record = self.store.get("100")
        state = record["login_state"]
        record["login_state_at"] = int(time.time()) - 901
        await self.store.put("100", record)
        with self.assertRaises(domain.UserError):
            await self.service.verify("100", {"access_token": "synthetic"}, state, True)
        self.assertEqual(self.api.full_calls, 0)

    async def test_callback_cannot_change_bound_account(self):
        await self.service.login("100")
        state = self.store.get("100")["login_state"]
        with self.assertRaises(domain.UserError):
            await self.service.verify(
                "100", {"access_token": "synthetic", "account_id": 99}, state, True
            )
        self.assertEqual(self.store.get("100")["account_id"], 42)
        self.assertEqual(self.api.full_calls, 0)

    async def test_successful_callback_retry_is_idempotent(self):
        await self.service.login("100")
        state = self.store.get("100")["login_state"]
        first = await self.service.verify(
            "100", {"access_token": "synthetic"}, state, True
        )
        second = await self.service.verify(
            "100", {"access_token": "synthetic"}, state, True
        )
        self.assertEqual(first, second)
        self.assertEqual(self.api.full_calls, 1)

    async def test_failed_network_and_write_keep_the_previous_snapshot(self):
        original = self.store.get("100")
        self.api.fail = True
        with self.assertRaises(domain.UserError):
            await self.service.refresh_public("100")
        self.api.fail = False
        with patch.object(
            self.store, "_write", side_effect=OSError("synthetic disk full")
        ):
            with self.assertRaises(domain.UserError):
                await self.service.refresh_public("100")
        self.assertEqual(original, self.store.get("100"))
        self.assertEqual(
            original,
            json.loads(self.store.path.read_text(encoding="utf-8"))["players"]["100"],
        )

    async def test_concurrent_users_and_restart_preserve_all_records(self):
        await asyncio.gather(
            *(
                self.service.bind(str(user), "asia", f"player-{user}")
                for user in range(20)
            )
        )
        reloaded = storage.AccountStore(self.store.path.parent)
        reloaded.load()
        self.assertEqual(len(reloaded.records), 21)

    async def test_unbind_invalidates_login(self):
        await self.service.login("100")
        state = self.store.get("100")["login_state"]
        await self.service.unbind("100")
        with self.assertRaises(domain.UserError):
            await self.service.verify("100", {"access_token": "synthetic"}, state, True)

    async def test_same_user_operations_are_serialized(self):
        entered, release = asyncio.Event(), asyncio.Event()

        async def delayed(*args):
            entered.set()
            await release.wait()
            return [dict(SHIP)]

        with patch.object(self.api, "public_pool", side_effect=delayed):
            refresh = asyncio.create_task(self.service.refresh_public("100"))
            await entered.wait()
            unbind = asyncio.create_task(self.service.unbind("100"))
            await asyncio.sleep(0)
            self.assertFalse(unbind.done())
            release.set()
            await asyncio.gather(refresh, unbind)
        self.assertIsNone(self.store.get("100"))


class LocalTests(unittest.TestCase):
    def test_group_parsing_and_aliases(self):
        query = domain.parse_query("我的 美 日 8-11 BB")
        self.assertEqual(query.tiers, {8, 9, 10, 11})
        self.assertEqual(query.nations, {"usa", "japan"})
        self.assertEqual(query.types, {"Battleship"})
        self.assertEqual(query.source, "mine")
        self.assertEqual(
            domain.parse_query("United Kingdom X级").nations, {"united_kingdom"}
        )
        with self.assertRaises(domain.UserError):
            domain.parse_query("我的 全部")
        with self.assertRaises(domain.UserError):
            domain.parse_query("12")

    def test_corrupt_store_is_not_overwritten(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "accounts.json"
            path.write_text("invalid JSON", encoding="utf-8")
            with self.assertRaises(domain.UserError):
                storage.AccountStore(Path(directory)).load()
            self.assertEqual(path.read_text(), "invalid JSON")

    def test_v3_account_migration(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "accounts.json"
            path.write_text(
                json.dumps(
                    {
                        "schema": 1,
                        "players": {
                            "1": {
                                "pool": {
                                    "ships": [{**SHIP, "nation": "uk", "tier": "10"}]
                                }
                            }
                        },
                    }
                )
            )
            store = storage.AccountStore(Path(directory))
            store.load()
            self.assertEqual(
                store.get("1")["pool"]["ships"][0]["nation"], "united_kingdom"
            )

    def test_seed_catalog_and_variant_rules(self):
        raw = json.loads((ROOT / "ships/ships.json").read_text(encoding="utf-8-sig"))
        self.assertGreater(len(pool_module.clean_catalog(raw)), 500)
        with self.assertRaises(domain.UserError):
            pool_module.clean_catalog({"ships": {}})

    def test_oauth_url_is_parsed_without_fetching_it(self):
        result = domain.oauth_params(
            "https://example.invalid/wows/callback/100/long-state-value-for-test/?access_token=synthetic&amp;account_id=42"
        )
        self.assertEqual(result["account_id"], "42")
        self.assertEqual(result["state"], "long-state-value-for-test")

    def test_card_uniqueness_and_deferred_cleanup(self):
        with tempfile.TemporaryDirectory() as directory:
            renderer = cards.Cards(
                Path(directory), Path(directory) / "font.ttf", ROOT / "logo.png"
            )
            for index in range(70):
                path = Path(directory) / f"card-old-{index}.png"
                path.write_bytes(b"old")
                os.utime(path, (time.time() - 700, time.time() - 700))
            first = renderer.render("测试", "港口", ["随机战舰"])
            second = renderer.render("测试", "港口", ["随机战舰"])
            self.assertNotEqual(first, second)
            self.assertTrue(first.exists() and second.exists())
            self.assertLessEqual(len(list(Path(directory).glob("card-*.png"))), 64)

    def test_bundled_font_and_long_ship_name_render_without_system_fonts(self):
        self.assertTrue(cards.BUNDLED_FONT.is_file())
        self.assertEqual(cards.font(24).path, str(cards.BUNDLED_FONT))
        with tempfile.TemporaryDirectory() as directory:
            renderer = cards.Cards(
                Path(directory), Path(directory) / "missing.ttf", ROOT / "logo.png"
            )
            path = renderer.render_ship(
                {
                    "name": "极长的舰船名称" * 12,
                    "tier": 11,
                    "type": "Battleship",
                    "nation": "usa",
                },
                "完整港口",
                "8/9/10/11级 / 美国/日本 / 战列舰" * 4,
                128,
                True,
            )
            with Image.open(path) as image:
                self.assertEqual(image.width, 1080)
                self.assertGreater(image.height, 810)
                image.verify()

    def test_ship_card_icon_fallback_and_gold_names(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            renderer = cards.Cards(root, root / "missing.ttf", ROOT / "logo.png")
            icon = root / "1.png"
            icon.write_bytes(tiny_png())
            cases = ((None, None), ("is_premium", icon), ("is_special", None))
            for flag, path in cases:
                ship = {**SHIP, flag: True} if flag else dict(SHIP)
                with (
                    self.subTest(flag=flag, icon=path),
                    patch.object(renderer, "text", wraps=renderer.text) as text,
                    patch.object(
                        cards,
                        "_draw_silhouette_fallback",
                        wraps=cards._draw_silhouette_fallback,
                    ) as fallback,
                ):
                    output = renderer.render_ship(
                        ship, "完整港口", "10级", 1, icon_path=path
                    )
                    # The tier is always gold; inspect only the actual name draw.
                    colors = [
                        c.args[4] for c in text.call_args_list if c.args[2] == SHIP["name"]
                    ]
                    self.assertEqual(len(colors), 1)
                    self.assertEqual(colors[0] == cards.GOLD, flag is not None)
                    with Image.open(output) as image:
                        self.assertEqual(image.format, "PNG")
                        image.load()
                        if path is None:
                            fallback.assert_called_once()
                        else:
                            fallback.assert_not_called()
                            pixels = image.getcolors(image.width * image.height)
                            self.assertIn(ICON_PIXEL, {rgb for _, rgb in pixels})


class ShipIconTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.icons = Path(self.enterContext(tempfile.TemporaryDirectory())) / "icons"
        self.api = client_module.WowsClient("synthetic")
        self.api.session = MagicMock(closed=False)
        self.get = self.api.session.get
        self.request = self.enterContext(patch.object(self.api, "request"))

    def respond(self, status, body):
        async def iter_chunked(size):
            yield body[:8]
            yield body[8:]

        self.get.return_value.__aenter__.return_value = types.SimpleNamespace(
            status=status,
            content_length=len(body),
            content=types.SimpleNamespace(iter_chunked=iter_chunked),
        )

    async def test_cache_miss_downloads_png_and_hit_skips_all_requests(self):
        png = tiny_png()
        self.request.return_value = {"1": {"images": {"medium": ICON_URL}}}
        self.respond(200, png)
        path = await self.api.ensure_ship_icon("asia", 1, self.icons)
        self.assertEqual(path, self.icons / "1.png")
        self.assertEqual(path.read_bytes(), png)
        self.assertEqual(await self.api.ensure_ship_icon("asia", "1", self.icons), path)
        self.request.assert_awaited_once()
        self.get.assert_called_once()
        self.assertEqual(self.get.call_args.args[0], ICON_URL)

    async def test_network_and_http_errors_leave_no_cached_file(self):
        self.respond(503, b"unavailable")
        for error in (ConnectionError("offline"), None):
            with self.subTest(error=error):
                self.get.reset_mock()
                self.get.side_effect = error
                path = await self.api.ensure_ship_icon("asia", 1, self.icons, ICON_URL)
                self.assertIsNone(path)
                self.get.assert_called_once()
                self.assertFalse((self.icons / "1.png").exists())
        self.request.assert_not_awaited()

    async def test_invalid_ship_ids_never_request_an_icon(self):
        for sid in (None, "", "not-a-number", 0, -1, True):
            with self.subTest(ship_id=sid):
                self.assertIsNone(
                    await self.api.ensure_ship_icon("asia", sid, self.icons, ICON_URL)
                )
        self.get.assert_not_called()
        self.request.assert_not_awaited()


class ClientTests(unittest.IsolatedAsyncioTestCase):
    async def test_private_null_is_not_an_empty_valid_port(self):
        api = client_module.WowsClient("synthetic")

        async def response(*args, **kwargs):
            return {"42": {"private": None}}

        with patch.object(api, "request", side_effect=response):
            with self.assertRaises(domain.UserError):
                await api.full_pool("asia", 42, "synthetic", lambda value: value)


class CatalogDownloadTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        from aiohttp import web
        from aiohttp.test_utils import TestServer

        self.temporary = tempfile.TemporaryDirectory()
        self.pool = pool_module.FleetPool(Path(self.temporary.name), ROOT / "ships")
        self.pool.load()
        self.blob = b""
        self.bad_hash = False

        async def info(request):
            return web.json_response(
                {
                    "update_server_enabled": True,
                    "shiplist_latest_url": str(self.server.make_url("/ships.zip")),
                    "shiplist_hash_validate_enabled": True,
                    "shiplist_latest_sha256": "invalid"
                    if self.bad_hash
                    else hashlib.sha256(self.blob).hexdigest(),
                }
            )

        async def download(request):
            response = web.StreamResponse()
            await response.prepare(request)
            for offset in range(0, len(self.blob), 17):
                await response.write(self.blob[offset : offset + 17])
                await asyncio.sleep(0.001)
            await response.write_eof()
            return response

        app = web.Application()
        app.router.add_get("/info", info)
        app.router.add_get("/ships.zip", download)
        self.server = TestServer(app)
        await self.server.start_server()
        self.urls = patch.object(
            pool_module, "UPDATE_URLS", (str(self.server.make_url("/info")),)
        )
        self.urls.start()

    async def asyncTearDown(self):
        self.urls.stop()
        await self.server.close()
        self.temporary.cleanup()

    def package(self, ships):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr(
                "ships.json",
                json.dumps({"version": "test", "date": "20261213", "ships": ships}),
            )
        self.blob = buffer.getvalue()

    async def test_fragmented_download_and_translation_survive_restart(self):
        self.package(
            {
                "1": {
                    "name_zh-cn": "新舰船",
                    "name_en-us": "New Ship",
                    "tier": 10,
                    "nation": "usa",
                    "type": "Battleship",
                }
            }
        )
        await self.pool.update()
        self.assertEqual(self.pool.ships[0]["name"], "新舰船")
        reloaded = pool_module.FleetPool(Path(self.temporary.name), ROOT / "ships")
        reloaded.load()
        self.assertEqual(reloaded.translate("New Ship"), "新舰船")

    async def test_failed_validation_keeps_the_disk_and_memory_snapshot(self):
        before = (self.pool.directory / "ships_clean.json").read_bytes()
        previous = list(self.pool.ships)
        self.package({})
        with self.assertRaises(domain.UserError):
            await self.pool.update()
        self.assertEqual(previous, self.pool.ships)
        self.assertEqual(
            before, (self.pool.directory / "ships_clean.json").read_bytes()
        )


if __name__ == "__main__":
    unittest.main()
