"""Django-to-plugin integration tests using real loopback HTTP and fake WG."""

import asyncio
import importlib
import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import URLError
from urllib.parse import parse_qs, urlencode, urlsplit

import django
from django.conf import settings

BASE = Path(__file__).resolve().parent
PLUGIN = BASE.parent
sys.path.insert(0, str(PLUGIN / "tests"))
from test_core import FakeAPI, service_module, storage

if not settings.configured:
    settings.configure(
        SECRET_KEY="isolated-test-secret",
        ROOT_URLCONF=__name__,
        ALLOWED_HOSTS=["testserver"],
        MIDDLEWARE=["django.middleware.csrf.CsrfViewMiddleware"],
        TEMPLATES=[
            {
                "BACKEND": "django.template.backends.django.DjangoTemplates",
                "DIRS": [str(BASE / "templates")],
            }
        ],
    )
django.setup()

from django.test import Client, override_settings
from django.urls import path
from wows_callback_bridge import wows_callback_complete, wows_callback_view

urlpatterns = [
    path("wows/callback/<str:qq>/", wows_callback_view),
    path("wows/callback/<str:qq>/<str:state>/", wows_callback_view),
    path("wows/callback/<str:qq>/<str:state>/complete/", wows_callback_complete),
]


class BridgeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory()
        cls.loop = asyncio.new_event_loop()
        cls.thread = threading.Thread(target=cls.loop.run_forever, daemon=True)
        cls.thread.start()

        async def start():
            cls.store = storage.AccountStore(Path(cls.temporary.name))
            cls.store.load()
            cls.api = FakeAPI()
            cls.service = service_module.PortService(
                cls.store,
                cls.api,
                type("Pool", (), {"translate": staticmethod(lambda name: name)})(),
                "http://testserver",
                "/wows/callback",
            )
            callback_module = importlib.import_module(
                "randomship_test_package.wows.callback"
            )
            cls.callback = callback_module.CallbackServer(
                cls.service, "127.0.0.1", 0, "/wows/callback"
            )
            await cls.callback.start()
            cls.port = cls.callback.site._server.sockets[0].getsockname()[1]

        asyncio.run_coroutine_threadsafe(start(), cls.loop).result(10)

    @classmethod
    def tearDownClass(cls):
        asyncio.run_coroutine_threadsafe(cls.callback.stop(), cls.loop).result(10)
        cls.loop.call_soon_threadsafe(cls.loop.stop)
        cls.thread.join(5)
        cls.loop.close()
        cls.temporary.cleanup()

    def setUp(self):
        self.client = Client(enforce_csrf_checks=True)
        self.user = self._testMethodName
        self.submit(self.service.bind(self.user, "asia", "test-player"))
        self.options = override_settings(
            WOWS_PLUGIN_CALLBACK=f"http://127.0.0.1:{self.port}/wows/callback"
        )
        self.options.enable()
        self.addCleanup(self.options.disable)

    def submit(self, coroutine):
        return asyncio.run_coroutine_threadsafe(coroutine, self.loop).result(10)

    def login(self):
        url = self.submit(self.service.login(self.user))
        redirect = parse_qs(urlsplit(url).query)["redirect_uri"][0]
        path = urlsplit(redirect).path
        response = self.client.get(
            path
            + "?"
            + urlencode(
                {"status": "ok", "access_token": "synthetic-not-real", "account_id": 42}
            )
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Cache-Control"], "no-store, private")
        return path

    def complete(self, path, **fields):
        data = {"access_token": "synthetic-not-real", "account_id": "42", **fields}
        return self.client.post(
            path + "complete/",
            json.dumps(data),
            content_type="application/json",
            HTTP_X_CSRFTOKEN=self.client.cookies["csrftoken"].value,
        )

    def test_real_django_plugin_round_trip_and_second_login(self):
        for attempt in range(2):
            path = self.login()
            response = self.complete(path)
            self.assertEqual(response.status_code, 200)
            self.assertTrue(response.json()["ok"])
            self.assertEqual(response.json()["result"]["count"], 2)
            self.assertNotIn("access_token", response.content.decode())
            if attempt == 0:
                self.submit(self.service.refresh_public(self.user))
                self.assertFalse(self.store.get(self.user)["verified"])

    def test_missing_state_is_a_friendly_error_page(self):
        response = self.client.get(
            f"/wows/callback/{self.user}/?access_token=synthetic"
        )
        self.assertEqual(response.status_code, 400)
        self.assertContainsText(response, "旧的或不完整")

    def assertContainsText(self, response, text):
        self.assertIn(text, response.content.decode("utf-8"))

    def test_post_requires_csrf(self):
        path = self.login()
        response = Client(enforce_csrf_checks=True).post(
            path + "complete/", "{}", content_type="application/json"
        )
        self.assertEqual(response.status_code, 403)

    def test_wrong_account_does_not_replace_binding(self):
        response = self.complete(self.login(), account_id="999")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.store.get(self.user)["account_id"], 42)
        self.assertFalse(self.store.get(self.user)["verified"])

    def test_network_failure_has_manual_recovery_without_internal_details(self):
        path = self.login()
        with patch(
            "wows_callback_bridge.urlopen",
            side_effect=URLError("synthetic private address failure"),
        ):
            response = self.complete(path)
        self.assertEqual(response.status_code, 503)
        self.assertTrue(response.json()["retryable"])
        self.assertNotIn("private address", response.content.decode())

    def test_malformed_json_is_rejected(self):
        path = self.login()
        response = self.client.post(
            path + "complete/",
            "[]",
            content_type="application/json",
            HTTP_X_CSRFTOKEN=self.client.cookies["csrftoken"].value,
        )
        self.assertEqual(response.status_code, 400)

    def test_unsafe_url_values_are_script_escaped(self):
        path = self.login()
        response = self.client.get(
            path
            + "?"
            + urlencode({"access_token": "</script><script>alert(1)</script>"})
        )
        self.assertNotIn(
            "</script><script>alert(1)</script>", response.content.decode()
        )
        self.assertIn(b"\\u003C", response.content)


if __name__ == "__main__":
    unittest.main()
