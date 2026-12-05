import asyncio
import io
import sqlite3
import time
from contextlib import closing
from types import SimpleNamespace

from PIL import Image
from webauthn.helpers import bytes_to_base64url

import app
import auth


def test_setup_consumes_challenges_and_locks_after_first_owner(monkeypatch, tmp_path):
    code = "first-run-only-" * 3
    origin = "https://hitradar.example.com"
    monkeypatch.setenv("HITRADAR_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("HITRADAR_SETUP_CODE", code)
    monkeypatch.setenv("HITRADAR_ORIGIN", origin)
    monkeypatch.setattr(
        auth,
        "verify_registration_response",
        lambda **_: SimpleNamespace(credential_id=b"id", credential_public_key=b"key", sign_count=0),
    )

    async def check():
        instance = app.create_app()
        await instance.startup()
        owner = instance.test_client()
        guest = instance.test_client()
        options = "/api/auth/setup/options"
        verify = "/api/auth/setup/verify"
        headers = {"Origin": origin}
        assert (await guest.post(options, json={"code": code})).status_code == 403
        assert (await guest.post(options, json={"code": "wrong"}, headers=headers)).status_code == 401
        assert (await guest.get("/api/update")).status_code == 401
        pending = []
        for _ in range(2):
            issued = await owner.post(options, json={"code": code}, headers=headers)
            assert issued.status_code == 200
            pending.append({"ticket": (await issued.get_json())["ticket"], "credential": {"id": "aWQ"}})
        enrolled = await owner.post(verify, json=pending[0], headers=headers)
        assert enrolled.status_code == 200
        cookie = enrolled.headers["Set-Cookie"]
        assert cookie.startswith("__Host-hitradar=")
        assert all(flag in cookie for flag in ("Secure", "HttpOnly", "SameSite=Strict", "Path=/"))
        for payload in pending:
            assert (await guest.post(verify, json=payload, headers=headers)).status_code == 401
        assert (await guest.post(options, json={"code": code}, headers=headers)).status_code == 409
        assert (await owner.post("/api/auth/logout", headers=headers)).status_code == 200
        assert (await owner.get("/api/update")).status_code == 401

    asyncio.run(check())


def test_expired_challenge_cannot_enroll_owner(monkeypatch, tmp_path):
    clock = [1_000]
    monkeypatch.setattr(auth.time, "time", lambda: clock[0])
    code = "first-run-only-" * 3
    store = auth.Auth(tmp_path / "auth.sqlite3", "https://hitradar.example.com", "hitradar.example.com", code)
    store.initialize()
    status, issued = store.issue("setup", code)
    assert status == 200
    clock[0] += auth.CHALLENGE_AGE
    assert store.finish("setup", issued["ticket"], {}) is None
    assert not store.owner()


def test_legacy_owner_can_add_named_passkey_and_revoke_member(monkeypatch, tmp_path):
    path = tmp_path / "auth.sqlite3"
    session = "a" * 43
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript("""
            CREATE TABLE owner (singleton INTEGER PRIMARY KEY, credential BLOB, public_key BLOB, sign_count INTEGER);
            CREATE TABLE sessions (token BLOB PRIMARY KEY, expires INTEGER NOT NULL);
        """)
        db.execute("INSERT INTO owner VALUES (1, ?, ?, 0)", (b"old-key", b"public"))
        db.execute("INSERT INTO sessions VALUES (?, ?)", (auth.digest(session), int(time.time()) + 600))
    monkeypatch.setenv("HITRADAR_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("HITRADAR_ORIGIN", "http://localhost:7272")
    monkeypatch.setattr(auth, "verify_authentication_response", lambda **_: SimpleNamespace(new_sign_count=1))
    monkeypatch.setattr(
        auth,
        "verify_registration_response",
        lambda credential, **_: SimpleNamespace(
            credential_id=credential["id"].encode(), credential_public_key=b"public", sign_count=0
        ),
    )

    async def check():
        instance = app.create_app()
        await instance.startup()
        owner = instance.test_client(use_cookies=False)
        guest = instance.test_client(use_cookies=False)
        origin = {"Origin": "http://localhost:7272"}
        headers = {**origin, "Cookie": f"hitradar-local={session}"}
        root = "/api/auth/"
        assert (await owner.get("/", headers=headers)).status_code == 200
        assert (
            await owner.post(root + "add/options", headers=headers, json={"name": "Laptop"})
        ).status_code == 403
        authn = await owner.post(root + "authorize/options", headers=headers, json={})
        proof = {
            "ticket": (await authn.get_json())["ticket"],
            "credential": {"id": bytes_to_base64url(b"old-key")},
        }
        assert (await owner.post(root + "authorize/verify", headers=headers, json=proof)).status_code == 200
        add = await owner.post(root + "add/options", headers=headers, json={"name": "Laptop"})
        added = {"ticket": (await add.get_json())["ticket"], "credential": {"id": "new-key"}}
        assert (await guest.post(root + "add/verify", headers=origin, json=added)).status_code == 401
        assert (await owner.post(root + "add/verify", headers=headers, json=added)).status_code == 200
        assert (
            await owner.post(root + "add/options", headers=headers, json={"name": "Other"})
        ).status_code == 403
        assert (await (await owner.get(root + "settings", headers=headers)).get_json())["keys"] == [
            "Laptop",
            "Passkey",
        ]
        result = await owner.post(root + "invites", headers=headers, json={"name": "Guest"})
        code = (await result.get_json())["url"].split("#invite=")[1]
        options = await guest.post(root + "invite/options", headers=origin, json={"code": code})
        joined = await guest.post(
            root + "invite/verify",
            headers=origin,
            json={"ticket": (await options.get_json())["ticket"], "credential": {"id": "guest-key"}},
        )
        assert joined.status_code == 200
        cookies = {**origin, "Cookie": joined.headers["Set-Cookie"].split(";", 1)[0]}
        assert (
            await guest.post(root + "invites", headers=cookies, json={"name": "Other"})
        ).status_code == 403
        assert (await guest.post("/api/charts/import/save", headers=cookies)).status_code == 403
        assert (
            await guest.post(root + "invite/options", headers=origin, json={"code": code})
        ).status_code == 401
        assert (
            await guest.post(root + "profile", headers=cookies, json={"name": "Listener"})
        ).status_code == 200
        avatar = io.BytesIO()
        Image.new("RGB", (240, 240)).save(avatar, "PNG")
        assert (await guest.post(root + "avatar", headers=cookies, data=avatar.getvalue())).status_code == 200
        photo = await guest.get(root + "avatar", headers=cookies)
        assert photo.content_type == "image/webp"
        assert Image.open(io.BytesIO(await photo.get_data())).size == (192, 192)
        owner_settings = await (await owner.get(root + "settings", headers=headers)).get_json()
        member = next(user for user in owner_settings["users"] if user["name"] == "Listener")
        assert (await owner.post(root + f"users/{member['id']}/remove", headers=headers)).status_code == 200
        assert (await guest.get(root + "settings", headers=cookies)).status_code == 401

    asyncio.run(check())
