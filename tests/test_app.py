import asyncio
import base64
import logging
import re
import shutil
import sqlite3
import struct
import subprocess
import sys
from pathlib import Path

import pytest
import requests
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from py_vapid import Vapid

import app
from auth import Auth
from updates import RELEASES, ReleaseCheck, latest_release


def b64(raw):
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def test_installation_assets_and_locales(monkeypatch, tmp_path):
    monkeypatch.setenv("HITRADAR_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("HITRADAR_TAG", "beta")
    monkeypatch.setenv("HITRADAR_COMMIT", "abcde")

    async def check():
        instance = app.create_app()
        await instance.startup()
        client = instance.test_client()
        for locale in ("nl", "en", "it", "fr", "de", "es"):
            assert app.MESSAGES[locale].keys() == app.MESSAGES["en"].keys()
            page = await client.get(f"/?lang={locale}")
            assert f'<html lang="{locale}">' in await page.get_data(as_text=True)
            assert "<title>HitRadar beta</title>" in await page.get_data(as_text=True)
        manifest_response = await client.get("/manifest.webmanifest")
        manifest = await manifest_response.get_json(force=True)
        assert manifest["display"] == "standalone"
        assert manifest["name"] == "HitRadar beta"
        for icon in manifest["icons"]:
            image = await (await client.get(icon["src"])).get_data()
            assert image.startswith(b"\x89PNG\r\n\x1a\n")
            assert struct.unpack_from("!II", image, 16) == tuple(map(int, icon["sizes"].split("x")))
        worker = await client.get("/sw.js")
        assert worker.headers["Cache-Control"] == "no-store"
        assert "HitRadar build abcde" in await worker.get_data(as_text=True)
        assert (await (await client.get("/api/version")).get_json())["channel"] == "beta"
        assert (await client.get("/api/update")).status_code == 401

    asyncio.run(check())


def test_refresh_does_not_cache_pages_or_application_assets(monkeypatch, tmp_path):
    monkeypatch.setenv("HITRADAR_DATA_DIR", str(tmp_path))

    async def check():
        instance = app.create_app()
        await instance.startup()
        client = instance.test_client()
        login = await client.get("/")
        login_html = await login.get_data(as_text=True)
        assert login.headers["Cache-Control"] == "no-store"
        monkeypatch.setattr(
            Auth,
            "account_for_token",
            lambda *_: {"id": "owner", "name": "Owner", "avatar": False, "owner": True},
        )
        page = await client.get("/")
        page_html = await page.get_data(as_text=True)
        assert page.headers["Cache-Control"] == "no-store"
        for html in (login_html, page_html):
            assets = re.findall(r'(?:href|src)="(/static/[^"]+\.(?:css|js)[^"]*)"', html)
            assert assets
            for url in assets:
                assert re.search(r"\?v=[a-f0-9]{64}$", url)
                response = await client.get(url)
                assert response.status_code == 200
                assert response.headers["Cache-Control"] == "no-store"
        for url in ("/static/passkey.js", "/sw.js", "/manifest.webmanifest"):
            assert (await client.get(url)).headers["Cache-Control"] == "no-store"

    asyncio.run(check())


def test_native_account_and_import_pages_with_side_menu(monkeypatch, tmp_path):
    monkeypatch.setenv("HITRADAR_DATA_DIR", str(tmp_path))

    async def check(owner):
        instance = app.create_app()
        async with instance.test_app():
            client = instance.test_client()
            monkeypatch.setattr(
                Auth,
                "account_for_token",
                lambda *_: {"id": "u", "name": "U", "avatar": False, "owner": owner},
            )
            pages = {}
            for url in ("/", "/import", "/profile", "/settings"):
                response = await client.get(url, headers={"Cookie": "__Host-hitradar=x"})
                pages[url] = (response.status_code, await response.get_data(as_text=True))
        return pages

    pages = asyncio.run(check(True))
    assert all(status == 200 for status, _ in pages.values())
    assert 'id="chart-files"' in pages["/import"][1] and 'id="chart-files"' not in pages["/"][1]
    assert 'id="profile-form"' in pages["/profile"][1] and 'id="add-passkey"' in pages["/settings"][1]
    assert 'class="sidenav"' in pages["/"][1] and 'href="/import?lang=' in pages["/"][1]
    assert '<dialog class="account-dialog"' not in pages["/"][1]
    member = asyncio.run(check(False))
    assert member["/import"][0] in {401, 403}
    assert 'href="/import?lang=' not in member["/"][1]


def test_asset_urls_change_after_same_version_rebuild(monkeypatch, tmp_path):
    shutil.copytree(app.ROOT / "static", tmp_path / "static")
    monkeypatch.setattr(app, "ROOT", tmp_path)
    monkeypatch.setenv("HITRADAR_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("HITRADAR_COMMIT", "same-commit")

    async def stylesheet_url():
        instance = app.create_app()
        async with instance.test_app():
            page = await instance.test_client().get("/")
            return re.search(r'href="(/static/style.css[^"]*)"', await page.get_data(as_text=True))[1]

    first = asyncio.run(stylesheet_url())
    assert asyncio.run(stylesheet_url()) == first
    with (tmp_path / "static" / "style.css").open("a", encoding="utf-8") as stylesheet:
        stylesheet.write("\nbody { color: red; }\n")
    second = asyncio.run(stylesheet_url())
    assert second != first
    with (tmp_path / "static" / "passkey.js").open("a", encoding="utf-8") as module:
        module.write("\n// Changed module dependency\n")
    assert asyncio.run(stylesheet_url()) != second


def test_push_uses_real_encryption_and_test_delivery_policy(monkeypatch, tmp_path):
    vapid = Vapid()
    vapid.generate_keys()
    monkeypatch.setenv(
        "HITRADAR_VAPID_PRIVATE_KEY", b64(vapid.private_key.private_numbers().private_value.to_bytes(32))
    )
    monkeypatch.setenv("HITRADAR_VAPID_SUBJECT", "mailto:test@example.com")
    monkeypatch.setenv("HITRADAR_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("HITRADAR_ORIGIN", "https://hitradar.example.com")
    monkeypatch.setattr(
        Auth, "account_for_token", lambda *_: {"id": "owner", "name": "Owner", "avatar": False, "owner": True}
    )
    point = b64(vapid.public_key.public_bytes(Encoding.X962, PublicFormat.UncompressedPoint))
    payload = {
        "subscription": {
            "endpoint": "https://fcm.googleapis.com/fcm/send/example",
            "keys": {"p256dh": point, "auth": b64(bytes(16))},
        },
        "locale": "nl",
    }
    sent = []

    def post(self, url, **kwargs):
        response = requests.Response()
        response.status_code = 201
        response._content = b""
        sent.append((url, kwargs))
        return response

    monkeypatch.setattr(requests.Session, "post", post)

    async def check():
        client = app.create_app().test_client()
        headers = {"Origin": "https://hitradar.example.com"}
        page = await client.get("/")
        assert f'data-vapid="{point}"' in await page.get_data(as_text=True)
        assert (await client.post("/api/push/test", json=payload)).status_code == 403
        invalid = {
            **payload,
            "subscription": {**payload["subscription"], "endpoint": "https://example.com/a"},
        }
        assert (await client.post("/api/push/test", json=invalid, headers=headers)).status_code == 400
        for _ in range(5):
            assert (await client.post("/api/push/test", json=payload, headers=headers)).status_code == 204
        assert (await client.post("/api/push/test", json=payload, headers=headers)).status_code == 429

    asyncio.run(check())
    assert len(sent) == 5
    url, options = sent[0]
    assert url == payload["subscription"]["endpoint"]
    assert options["allow_redirects"] is False
    assert options["headers"]["ttl"] == "300"
    assert options["headers"]["Urgency"] == "normal"
    assert options["headers"]["Topic"] == "hitradar-test"
    assert options["headers"]["Content-Encoding"] == "aes128gcm"
    assert not options["data"].startswith(b'{"title"')


def test_release_cache_keeps_newer_version_during_github_outage():
    time = [0]
    calls = []

    def fetch():
        calls.append(time[0])
        if time[0] > 0:
            raise requests.Timeout
        return "v1.10.0"

    check = ReleaseCheck("1.9.9", True, logging.getLogger(__name__), fetch=fetch, clock=lambda: time[0])
    assert check.status()["url"] == f"{RELEASES}/tag/v1.10.0"
    time[0] = 3599
    check.status()
    assert calls == [0]
    time[0] = 21600
    assert check.status()["error"] == "Timeout"
    assert check.status()["available"]
    assert calls == [0, 21600]


@pytest.mark.parametrize(
    ("location", "expected"),
    [(f"{RELEASES}/tag/v1.2.3", "v1.2.3"), ("/helmerzNL/HitRadar/releases", None)],
)
def test_github_release_redirect(monkeypatch, location, expected):
    def get(url, **kwargs):
        assert url == f"{RELEASES}/latest"
        assert kwargs["allow_redirects"] is False
        response = requests.Response()
        response.status_code = 302
        response.headers["Location"] = location
        return response

    monkeypatch.setattr(requests, "get", get)
    assert latest_release() == expected


def test_backup_is_a_restorable_snapshot(monkeypatch, tmp_path):
    monkeypatch.setenv("HITRADAR_DATA_DIR", str(tmp_path))
    assert app.reserve_test(tmp_path / "push.sqlite3")
    script = Path(app.__file__).parent / "scripts" / "backup.py"
    subprocess.run([sys.executable, str(script)], check=True)
    (backup,) = (tmp_path / "backups").glob("*.sqlite3")
    assert app.reserve_test(tmp_path / "push.sqlite3")
    with sqlite3.connect(backup) as connection:
        assert connection.execute("SELECT COUNT(*) FROM push_tests").fetchone() == (1,)
