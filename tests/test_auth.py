import asyncio
from types import SimpleNamespace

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
