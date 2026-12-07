import asyncio
import json
import os
import sqlite3
import stat
import threading
import time
from contextlib import closing
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

import pyotp
import pytest
from cryptography.fernet import Fernet

import app
import backups
from analyses import Analyses
from auth import Auth, digest
from backups import BackupProblem, Backups, Maintenance
from chart_statistics import Statistics
from charts import FILE_LIMIT, Charts
from import_jobs import ImportJobs

TOKEN = "x" * 43
HEADERS = {"Origin": "http://localhost:7272", "Cookie": f"hitradar-local={TOKEN}"}


def seed(data):
    with closing(sqlite3.connect(data / "auth.sqlite3")) as db, db:
        db.execute("INSERT INTO accounts VALUES ('owner', ?, 'Owner', ?)", (b"handle", b"avatar-image"))
        db.execute("INSERT INTO passkeys VALUES (?, 'owner', ?, 1, 'Key')", (b"credential", b"public"))
        db.execute(
            "INSERT INTO sessions(token, expires, account_id) VALUES (?, ?, 'owner')",
            (digest(TOKEN), int(time.time()) + 3600),
        )
        db.execute("INSERT INTO oauth_clients VALUES ('client', 'App', '[]', 0)")
        db.execute(
            "INSERT INTO oauth_families VALUES ('family', 'client', 'owner', 'epoch', 'resource', 0, ?, 0)",
            (int(time.time()) + 3600,),
        )
        db.execute("INSERT INTO oauth_tokens VALUES ('token', 'family', 'access', ?, 0)", (2**40,))
    with closing(sqlite3.connect(data / "push.sqlite3")) as db, db:
        db.execute("CREATE TABLE push_tests (sent_at INTEGER NOT NULL)")
        db.execute("INSERT INTO push_tests VALUES (123)")
    (data / "images").mkdir()
    (data / "images" / "cover.webp").write_bytes(b"cover-image")


@pytest.fixture
def data(monkeypatch, tmp_path):
    monkeypatch.setenv("HITRADAR_DATA_DIR", str(tmp_path))

    async def initialize():
        async with app.create_app().test_app():
            seed(tmp_path)

    asyncio.run(initialize())
    return tmp_path


def rewrite(archive, target, *, replacement=None, extra=None, manifest_change=None):
    with ZipFile(archive) as original, ZipFile(target, "w", ZIP_DEFLATED) as changed:
        for name in original.namelist():
            content = original.read(name)
            if name == "manifest.json" and manifest_change:
                manifest = json.loads(content)
                manifest_change(manifest)
                content = json.dumps(manifest).encode()
            changed.writestr(name, replacement.get(name, content) if replacement else content)
        if extra:
            changed.writestr(*extra)


def test_data_backup_excludes_passwords_and_preserves_live_credentials(data, monkeypatch):
    auth = Auth(data / "auth.sqlite3", "http://localhost:7272", "localhost", None)
    auth.initialize()
    with closing(auth.connect()) as db, db:
        db.execute("UPDATE sessions SET step_up_until=?", (int(time.time()) + 120,))
    state, browser, secret, _ = auth.password_begin(
        {"phase": "manage", "username": "backup-owner", "password": "test-only-backup-password"}, TOKEN
    )
    token = auth.password_finish(state, browser, pyotp.TOTP(secret).now(), TOKEN)
    with closing(auth.connect()) as db, db:
        db.execute("DELETE FROM passkeys")
    auth.flow({"kind": "password", "secret": "test-only-transient"})
    store = Backups(data, app.VERSION)
    snapshot = store.create()
    with ZipFile(store.path(snapshot["name"])) as zipped:
        assert "auth.key" not in zipped.namelist()
        assert "auth.sqlite3" not in zipped.namelist()
        assert b"backup-owner" not in b"".join(zipped.read(name) for name in zipped.namelist())
    with closing(auth.connect()) as db:
        credentials = db.execute("SELECT * FROM password_credentials").fetchall()
        flows = db.execute("SELECT * FROM method_flows").fetchall()
    store.restore(snapshot["name"])
    assert auth.session_valid(token)
    assert auth.settings("owner")["password"] and not auth.settings("owner")["keys"]
    with closing(auth.connect()) as db:
        assert db.execute("SELECT * FROM password_credentials").fetchall() == credentials
        assert db.execute("SELECT * FROM method_flows").fetchall() == flows
    monkeypatch.setenv("HITRADAR_AUTH_KEY", Fernet.generate_key().decode())
    store.restore(snapshot["name"])  # No authentication-key dependency in a data restore.


def test_data_backup_excludes_oidc_secrets_and_preserves_live_provider(data, monkeypatch):
    auth = Auth(data / "auth.sqlite3", "http://localhost:7272", "localhost", None)
    auth.initialize()
    config = {
        "ISSUER": "https://identity.example",
        "CLIENT_ID": "synthetic-backup-client",
        "CLIENT_SECRET": "synthetic-backup-client-secret",
    }
    with closing(auth.connect()) as db, db:
        db.execute(
            "INSERT INTO auth_method_settings VALUES ('oidc_configuration', ?)",
            (auth.cipher.encrypt(json.dumps(config).encode()),),
        )
    store = Backups(data, app.VERSION)
    snapshot = store.create()
    with ZipFile(store.path(snapshot["name"])) as zipped:
        assert "auth.key" not in zipped.namelist()
        assert "auth.sqlite3" not in zipped.namelist()
    with closing(auth.connect()) as db:
        settings = db.execute("SELECT * FROM auth_method_settings").fetchall()
    store.restore(snapshot["name"])
    monkeypatch.setenv("HITRADAR_AUTH_KEY", Fernet.generate_key().decode())
    store.restore(snapshot["name"])
    with closing(auth.connect()) as db:
        assert db.execute("SELECT * FROM auth_method_settings").fetchall() == settings


def test_zip_snapshot_round_trip_and_safety_backup(data):
    store = Backups(data, app.VERSION)
    (data / "backup" / "unrelated.zip").write_bytes(b"do not recurse")
    (data / "backups").mkdir()
    (data / "backups" / "old.png").write_bytes(b"excluded")
    (data / ".env").write_bytes(b"excluded")
    snapshot = store.create()
    path = store.path(snapshot["name"])
    assert path.parent == data / "backup"
    assert backups.NAME.fullmatch(path.name)
    with ZipFile(path) as zipped:
        assert set(zipped.namelist()) == {
            "charts.sqlite3",
            "images/cover.webp",
            "manifest.json",
        }
        assert zipped.read("images/cover.webp") == b"cover-image"
        assert json.loads(zipped.read("manifest.json"))["format"] == 2
    with closing(sqlite3.connect(data / "auth.sqlite3")) as db, db:
        db.execute("UPDATE accounts SET name = 'Changed'")
        db.execute("INSERT INTO accounts VALUES ('new-member', ?, 'New member', NULL)", (b"member",))
        db.execute("INSERT INTO passkeys VALUES (?, 'new-member', ?, 1, 'New key')", (b"new", b"key"))
    (data / "images" / "cover.webp").write_bytes(b"changed")
    (data / "images" / "new.png").write_bytes(b"new")
    with closing(sqlite3.connect(data / "push.sqlite3")) as db, db:
        db.execute("UPDATE push_tests SET sent_at=456")
    safety = store.restore(snapshot["name"])
    assert safety["name"] != snapshot["name"]
    assert store.path(safety["name"]).is_file()
    with closing(sqlite3.connect(data / "auth.sqlite3")) as db:
        assert db.execute("SELECT name, avatar FROM accounts WHERE id='owner'").fetchone() == (
            "Changed",
            b"avatar-image",
        )
        assert db.execute("SELECT COUNT(*) FROM sessions").fetchone() == (1,)
        assert db.execute("SELECT COUNT(*) FROM oauth_tokens").fetchone() == (1,)
        assert db.execute("SELECT name FROM accounts WHERE id='new-member'").fetchone() == ("New member",)
        assert db.execute("SELECT name FROM passkeys WHERE account_id='new-member'").fetchone() == (
            "New key",
        )
    assert (data / "images" / "cover.webp").read_bytes() == b"cover-image"
    assert not (data / "images" / "new.png").exists()
    with closing(sqlite3.connect(data / "push.sqlite3")) as db:
        assert db.execute("SELECT sent_at FROM push_tests").fetchone() == (456,)
    # The automatic safety ZIP preserves the state immediately before restoration.
    with ZipFile(store.path(safety["name"])) as zipped:
        assert zipped.read("images/cover.webp") == b"changed"
        assert zipped.read("images/new.png") == b"new"


def test_data_restore_does_not_replace_account_analysis_definitions(data):
    store = Backups(data, app.VERSION)
    # Model a pre-feature database, then apply the additive analysis migration.
    with closing(sqlite3.connect(data / "auth.sqlite3")) as db, db:
        db.execute("DROP TABLE saved_analyses")
    before_upgrade = store.create()
    charts = Charts(data / "charts.sqlite3")
    auth = Auth(data / "auth.sqlite3", "http://localhost:7272", "localhost", "")
    analyses = Analyses(charts, auth)
    analyses.initialize()
    store.restore(before_upgrade["name"])
    charts.save("Synthetic analysis backup", 2025, 0, [{"position": 1, "artist": "Example", "title": "One"}])
    chart_id = next(e["chart_id"] for e in charts.editions() if e["name"] == "Synthetic analysis backup")
    definition = {
        "version": 1,
        "chart_id": chart_id,
        "cadence": "annual",
        "start": {"year": 2025, "week": 0},
        "end": {"year": 2025, "week": 0},
        "calculation": "artists",
        "top_n": 25,
        "threshold": 2,
        "limit": 10,
        "track_ids": [],
        "presentation": "both",
    }
    analysis_id = analyses.save("owner", {"name": "Synthetic saved definition", "definition": definition})
    snapshot = store.create()
    analyses.save("owner", {"name": "Changed locally", "definition": definition}, analysis_id)
    store.restore(snapshot["name"])
    assert analyses.saved("owner")[0]["name"] == "Changed locally"
    assert analyses.saved("owner")[0]["definition"] == definition
    assert not list(data.glob(".restore-*"))


def test_data_restore_keeps_current_account_statistics_definitions(data):
    store = Backups(data, app.VERSION)
    with closing(sqlite3.connect(data / "auth.sqlite3")) as db, db:
        db.execute("DROP TABLE saved_statistics")
    old_backup = store.create()
    stats = Statistics(
        Charts(data / "charts.sqlite3"),
        Auth(data / "auth.sqlite3", "http://localhost:7272", "localhost", ""),
    )
    stats.initialize()
    store.restore(old_backup["name"])
    definition = {
        "version": 1,
        "metric": "artists",
        "limit": 10,
        "presentation": "both",
        "filters": [{"type": "artist", "value": "Example"}, {"type": "years", "min": 2024, "max": 2026}],
    }
    stats.save("owner", {"name": "Ordered filters", "definition": definition})
    snapshot = store.create()
    identifier = stats.saved("owner")[0]["id"]
    stats.save("owner", {"name": "Current filters", "definition": definition}, identifier)
    store.restore(snapshot["name"])
    assert stats.saved("owner")[0]["definition"] == definition
    assert stats.saved("owner")[0]["name"] == "Current filters"


def test_restore_recovers_chart_metadata_logo_and_deleted_editions(data):
    charts = Charts(data / "charts.sqlite3")
    edition = charts.save(
        "Original import name",
        2026,
        10,
        [
            {"position": 1, "artist": "Example", "title": "Track"},
        ],
    )
    identifier = charts.catalog()[0]["id"]
    charts.update_chart(identifier, "Visible chart name", "Description\nSecond line", "IT", b"logo-bytes")
    with closing(charts.connect()) as db, db:
        db.execute(
            """UPDATE track_metadata SET release_date = '1975-10', genres = '["rock"]',
            recording_mbid = 'b1a9c0e9-d987-4042-ae91-78d6a3267d69',
            status = 'ok', checked_at = 123, retry_at = 456"""
        )
        metadata = tuple(db.execute("SELECT * FROM track_metadata").fetchone())
    store = Backups(data, app.VERSION)
    snapshot = store.create()
    charts.delete_chart(identifier, {"confirmed": True, "name": "Visible chart name", "editions": 1})
    with closing(charts.connect()) as db, db:
        db.execute("UPDATE track_metadata SET genres = '[]', release_date = NULL, retry_at = 0")
    assert charts.catalog() == []
    store.restore(snapshot["name"])
    with closing(charts.connect()) as db:
        assert tuple(db.execute("SELECT * FROM track_metadata").fetchone()) == metadata
    restored = charts.catalog()[0]
    assert (
        restored["id"],
        restored["import_name"],
        restored["name"],
        restored["description"],
        restored["country"],
        restored["editions"],
    ) == (
        identifier,
        "Original import name",
        "Visible chart name",
        "Description\nSecond line",
        "IT",
        1,
    )
    assert charts.chart_logo(identifier) == b"logo-bytes"
    assert charts.editions()[0]["id"] == edition
    assert charts.entries(edition, "", 0)["rows"][0]["title"] == "Track"


@pytest.mark.parametrize("format_version,expected", [(1, "incompatible"), (2, "invalid")])
def test_archives_cannot_restore_authentication_database(data, format_version, expected):
    store = Backups(data, app.VERSION)
    snapshot = store.create()
    credentials = (data / "auth.sqlite3").read_bytes()

    def include_auth(manifest):
        manifest["format"] = format_version
        manifest["files"]["auth.sqlite3"] = {
            "size": len(credentials),
            "sha256": backups.hashlib.sha256(credentials).hexdigest(),
        }

    unsafe = data / "account-backup.zip"
    rewrite(
        store.path(snapshot["name"]),
        unsafe,
        extra=("auth.sqlite3", credentials),
        manifest_change=include_auth,
    )
    with pytest.raises(BackupProblem, match=expected):
        store.upload(unsafe)
    # Even an archive already on disk cannot bypass the data-only allowlist.
    store.path(snapshot["name"]).write_bytes(unsafe.read_bytes())
    with pytest.raises(BackupProblem, match=expected):
        store.restore(snapshot["name"])
    assert (data / "auth.sqlite3").read_bytes() == credentials
    assert (data / "images" / "cover.webp").read_bytes() == b"cover-image"
    assert len(store.list()) == 1


@pytest.mark.parametrize(
    "attack", ["traversal", "duplicate", "symlink", "corrupt", "future", "size", "schema"]
)
def test_invalid_uploads_leave_live_data_and_backup_list_unchanged(data, tmp_path, monkeypatch, attack):
    store = Backups(data, app.VERSION)
    snapshot = store.create()
    malicious = tmp_path / "malicious.zip"
    options = {}
    expected = "invalid"
    if attack == "traversal":
        options["extra"] = ("../outside.png", b"no")
    elif attack == "duplicate":
        options["extra"] = ("IMAGES/cover.webp", b"no")
    elif attack == "symlink":
        item = ZipInfo("linked.png")
        item.external_attr = (stat.S_IFLNK | 0o777) << 16
        options["extra"] = (item, b"../../outside")
    elif attack == "corrupt":
        options["replacement"] = {"images/cover.webp": b"tampered"}
    elif attack == "future":
        options["manifest_change"] = lambda manifest: manifest.update(version="99.0.0")
        expected = "incompatible"
    elif attack == "size":
        monkeypatch.setattr(backups, "EXPANDED_LIMIT", 1)
        expected = "size"
    elif attack == "schema":
        foreign = tmp_path / "foreign.sqlite3"
        with closing(sqlite3.connect(foreign)) as db:
            db.execute("CREATE TABLE foreign_app (id INTEGER)")
        raw = foreign.read_bytes()
        options["replacement"] = {"charts.sqlite3": raw}
        options["manifest_change"] = lambda manifest: manifest["files"].update(
            {
                "charts.sqlite3": {"size": len(raw), "sha256": store.digest(foreign)},
            }
        )
        expected = "incompatible"
    rewrite(store.path(snapshot["name"]), malicious, **options)
    with pytest.raises(BackupProblem, match=expected):
        store.upload(malicious)
    assert len(store.list()) == 1
    assert (data / "images" / "cover.webp").read_bytes() == b"cover-image"
    assert not (data.parent / "outside.png").exists()
    assert not list((data / "backup").glob(".validate-*"))


def test_failed_replacement_rolls_back_and_restart_recovers_interrupted_restore(data, monkeypatch):
    store = Backups(data, app.VERSION)
    snapshot = store.create()
    (data / "images" / "cover.webp").write_bytes(b"latest")
    original_replace = os.replace

    def fail(source, target):
        if Path(source).name == "cover.webp" and "incoming" in Path(source).parts:
            raise OSError("Simulated disk failure")
        original_replace(source, target)

    monkeypatch.setattr(backups.os, "replace", fail)
    with pytest.raises(OSError, match="Simulated"):
        store.restore(snapshot["name"])
    assert (data / "images" / "cover.webp").read_bytes() == b"latest"
    assert len(store.list()) == 2
    monkeypatch.setattr(backups.os, "replace", original_replace)
    interrupted = data / ".restore-interrupted"
    saved = interrupted / "original" / "images"
    saved.mkdir(parents=True)
    (interrupted / "journal.json").write_text(
        json.dumps({"images/cover.webp": True, "images/new.png": False}), encoding="utf-8"
    )
    original_replace(data / "images" / "cover.webp", saved / "cover.webp")
    (data / "images" / "cover.webp").write_bytes(b"partial restore")
    (data / "images" / "new.png").write_bytes(b"partial new")
    store.initialize()
    assert (data / "images" / "cover.webp").read_bytes() == b"latest"
    assert not (data / "images" / "new.png").exists()
    assert not interrupted.exists()


def test_owner_browser_upload_download_restore_and_locales(data):
    async def check():
        instance = app.create_app()
        async with instance.test_app():
            client = instance.test_client(use_cookies=False)
            for locale in app.MESSAGES:
                assert app.BACKUP_MESSAGES[locale].keys() == app.BACKUP_MESSAGES["en"].keys()
                page = await client.get(f"/settings?tab=backups&lang={locale}", headers=HEADERS)
                assert 'id="backup-panel"' in await page.get_data(as_text=True)
            assert (await client.get("/api/backups")).status_code == 401
            assert (
                await client.post("/api/backups", headers={"Cookie": HEADERS["Cookie"]})
            ).status_code == 403
            with closing(sqlite3.connect(data / "auth.sqlite3")) as db, db:
                db.execute("INSERT INTO accounts VALUES ('member', ?, 'Member', NULL)", (b"member",))
                db.execute(
                    "INSERT INTO sessions(token, expires, account_id) VALUES (?, ?, 'member')",
                    (digest("m" * 43), int(time.time()) + 3600),
                )
            member = {**HEADERS, "Cookie": f"hitradar-local={'m' * 43}"}
            for method, url in [
                ("GET", "/api/backups"),
                ("POST", "/api/backups"),
                ("POST", "/api/backups/upload"),
                ("POST", "/api/backups/restore"),
                ("DELETE", "/api/backups/hitradar-20261206T000000000000Z.zip"),
            ]:
                assert (await client.open(url, method=method, headers=member)).status_code == 403
            page = await client.get("/settings", headers=member)
            assert 'id="backup-panel"' not in await page.get_data(as_text=True)
            # A valid archive larger than the chart-import limit must still upload.
            (data / "images" / "large.png").write_bytes(os.urandom(FILE_LIMIT + 1024))
            created = await client.post("/api/backups", headers=HEADERS)
            assert created.status_code == 201
            backup = await created.get_json()
            response = await client.get(f"/api/backups/{backup['name']}", headers=HEADERS)
            assert response.status_code == 200
            assert response.headers["Content-Type"] == "application/zip"
            assert backup["name"] in response.headers["Content-Disposition"]
            assert response.headers["Cache-Control"] == "no-store"
            raw = await response.get_data()
            assert len(raw) > FILE_LIMIT
            assert (
                await client.post(
                    "/api/backups/upload",
                    headers={**HEADERS, "Content-Type": "application/zip"},
                    data=raw,
                )
            ).status_code == 201
            listed = await (await client.get("/api/backups", headers=HEADERS)).get_json()
            assert len(listed["backups"]) == 2
            assert (await client.get("/api/backups/not-hitradar.zip", headers=HEADERS)).status_code == 404
            assert (
                await client.post(
                    "/api/backups/restore",
                    headers=HEADERS,
                    json={"name": backup["name"]},
                )
            ).status_code == 400
            result = await client.post(
                "/api/backups/restore",
                headers=HEADERS,
                json={"name": backup["name"], "confirmed": True},
            )
            assert result.status_code == 200
            assert (await result.get_json())["safety_backup"]
            assert "Set-Cookie" not in result.headers
            assert (await client.get("/api/backups", headers=HEADERS)).status_code == 200
            assert (await client.get("/api/backups", headers=member)).status_code == 403
            assert (await client.get("/", headers=member)).status_code == 200

    asyncio.run(check())


def test_owner_deletes_created_and_uploaded_archives_without_changing_data(data):
    async def check():
        instance = app.create_app()
        async with instance.test_app():
            store = Backups(data, app.VERSION)
            created = store.create()
            uploaded = store.upload(store.path(created["name"]))
            client = instance.test_client(use_cookies=False)
            auth_before = (data / "auth.sqlite3").read_bytes()
            for archive in (created, uploaded):
                url = f"/api/backups/{archive['name']}"
                assert (await client.delete(url, json={"confirmed": True})).status_code == 403
                assert (
                    await client.delete(url, headers={"Cookie": HEADERS["Cookie"]}, json={"confirmed": True})
                ).status_code == 403
                assert (
                    await client.delete(url, headers=HEADERS, json={"confirmed": False})
                ).status_code == 400
                assert store.path(archive["name"]).exists()
                result = await client.delete(url, headers=HEADERS, json={"confirmed": True})
                assert result.status_code == 200
                assert await result.get_json() == {"ok": True}
                assert (
                    await client.delete(url, headers=HEADERS, json={"confirmed": True})
                ).status_code == 404
            assert store.list() == []
            for name in ("auth.sqlite3", "..%2Fauth.sqlite3", ".operation.json"):
                assert (
                    await client.delete(f"/api/backups/{name}", headers=HEADERS, json={"confirmed": True})
                ).status_code == 404
            assert (data / "auth.sqlite3").read_bytes() == auth_before
            assert (data / "images" / "cover.webp").read_bytes() == b"cover-image"
            assert (await client.get("/", headers=HEADERS)).status_code == 200

    asyncio.run(check())


def test_delete_refuses_archives_during_active_backup_operation(data):
    async def check():
        instance = app.create_app()
        async with instance.test_app():
            store = Backups(data, app.VERSION)
            archive = store.create()
            operations = instance.extensions["backup_operations"]
            operations.start("upload", TOKEN, size=1)
            client = instance.test_client(use_cookies=False)
            result = await client.delete(
                f"/api/backups/{archive['name']}", headers=HEADERS, json={"confirmed": True}
            )
            assert result.status_code == 503
            assert (await result.get_json())["error"] == "busy"
            assert store.path(archive["name"]).exists()

    asyncio.run(check())


def test_archive_list_preserves_original_creation_time_after_upload(data, caplog):
    store = Backups(data, app.VERSION)
    archive = store.create()
    original = store.created_at(store.path(archive["name"]))
    uploaded = store.upload(store.path(archive["name"]))
    dates = {item["name"]: item["created"] for item in store.list()}
    assert dates[archive["name"]] == dates[uploaded["name"]] == original
    store.path(uploaded["name"]).write_bytes(b"damaged ZIP")
    dates = {item["name"]: item["created"] for item in store.list()}
    assert dates[uploaded["name"]] is None
    assert "Invalid creation time" in caplog.text
    store.delete(uploaded["name"])
    assert len(store.list()) == 1


def test_startup_can_roll_back_legacy_authentication_journal(data):
    store = Backups(data, app.VERSION)
    original = (data / "auth.sqlite3").read_bytes()
    interrupted = data / ".restore-legacy"
    saved = interrupted / "original"
    saved.mkdir(parents=True)
    (saved / "auth.sqlite3").write_bytes(original)
    (interrupted / "journal.json").write_text(json.dumps({"auth.sqlite3": True}), encoding="utf-8")
    (data / "auth.sqlite3").write_bytes(b"interrupted legacy replacement")
    with pytest.raises(BackupProblem, match="unsafe_path"):
        store.safe_target("auth.sqlite3")
    store.initialize()
    assert (data / "auth.sqlite3").read_bytes() == original
    assert not interrupted.exists()


def test_maintenance_drains_whole_import_item_and_blocks_new_requests(data, monkeypatch):
    started, release = threading.Event(), threading.Event()
    original_process = ImportJobs.process

    def process(self, item):
        started.set()
        assert release.wait(5)
        return original_process(self, item)

    monkeypatch.setattr(ImportJobs, "process", process)

    async def check():
        instance = app.create_app()
        async with instance.test_app():
            jobs = instance.extensions["import_jobs"]
            job = jobs.create("owner", "upload")
            jobs.stage(
                "owner",
                job,
                "top40.csv",
                {"chart": "Top 40", "year": "2025", "week": "1"},
                b"Position,Artist,Title\n1,Artist,Song\n",
            )
            jobs.change("owner", job, "start")
            assert await asyncio.to_thread(started.wait, 3)
            client = instance.test_client(use_cookies=False)
            pending = asyncio.create_task(client.post("/api/backups", headers=HEADERS))
            try:
                await asyncio.sleep(0.1)
                assert not pending.done()
                assert (await client.get("/api/charts", headers=HEADERS)).status_code == 503
            finally:
                release.set()
            response = await pending
            assert response.status_code == 201
            snapshot = (await response.get_json())["name"]
            with ZipFile(data / "backup" / snapshot) as zipped:
                raw = zipped.read("charts.sqlite3")
            inspected = data / "inspected.sqlite3"
            inspected.write_bytes(raw)
            with closing(sqlite3.connect(inspected)) as db:
                assert db.execute("SELECT state FROM import_items").fetchone() == ("review",)

    asyncio.run(check())


def test_cancelled_writer_releases_maintenance_and_does_not_starve_readers():
    async def check():
        guard = Maintenance()
        await guard.enter()

        async def writer():
            async with guard.exclusive():
                pytest.fail("A reader is still active")

        task = asyncio.create_task(writer())
        await asyncio.sleep(0)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        await guard.leave()
        async with guard.shared():
            assert not guard.busy

    asyncio.run(check())


def test_cancelled_request_waits_for_database_thread_before_restore():
    started, release = threading.Event(), threading.Event()

    def database_work():
        started.set()
        assert release.wait(5)

    async def check():
        guard = Maintenance()

        async def reader():
            async with guard.shared():
                await backups.finish_thread(database_work)

        async def writer():
            async with guard.exclusive():
                assert release.is_set()

        request = asyncio.create_task(reader())
        assert await asyncio.to_thread(started.wait, 3)
        request.cancel()
        await asyncio.sleep(0)
        request.cancel()
        restore = asyncio.create_task(writer())
        try:
            await asyncio.sleep(0.05)
            assert not request.done() and not restore.done()
        finally:
            release.set()
        with pytest.raises(asyncio.CancelledError):
            await request
        await restore

    asyncio.run(check())


@pytest.mark.parametrize(
    "name", ["../outside.png", "C:/outside.png", "backup/nested.png", "images/a/../b.png"]
)
def test_manifest_cannot_authorize_unsafe_paths(data, name):
    store = Backups(data, app.VERSION)
    snapshot = store.create()
    source = data / "unsafe.zip"
    content = b"unsafe"

    def add(manifest):
        manifest["files"][name] = {
            "size": len(content),
            "sha256": backups.hashlib.sha256(content).hexdigest(),
        }

    rewrite(store.path(snapshot["name"]), source, extra=(name, content), manifest_change=add)
    with pytest.raises(BackupProblem, match="invalid"):
        store.upload(source)


@pytest.mark.parametrize("kind", ["create", "restore"])
def test_background_operation_survives_navigation_and_reports_real_progress(data, monkeypatch, kind):
    store = Backups(data, app.VERSION)
    archive = store.create()
    started, release = threading.Event(), threading.Event()
    original = getattr(Backups, kind)

    def blocked(self, *args, **kwargs):
        started.set()
        assert release.wait(10)
        return original(self, *args, **kwargs)

    monkeypatch.setattr(Backups, kind, blocked)

    async def check():
        instance = app.create_app()
        async with instance.test_app():
            client = instance.test_client(use_cookies=False)
            payload = {"kind": kind, "name": archive["name"], "confirmed": True}
            response = await client.post("/api/backups/operations", headers=HEADERS, json=payload)
            assert response.status_code == 202
            operation = await response.get_json()
            url = f"/api/backups/operations/{operation['id']}"
            try:
                assert await asyncio.to_thread(started.wait, 3)
                state = await (await client.get(url, headers=HEADERS)).get_json()
                assert state["state"] == "running"
                assert state["phase"] == "waiting"
                assert "session" not in state
                assert (await client.get(url)).status_code == 404
                for path in ("/settings?tab=general", "/charts", "/statistics"):
                    page = await client.get(path, headers=HEADERS)
                    assert page.status_code == 200
                    assert 'id="backup-progress"' in await page.get_data(as_text=True)
                assert (await client.get("/static/backups.js", headers=HEADERS)).status_code == 200
                assert (await client.get("/api/charts", headers=HEADERS)).status_code == 503
                assert (await client.get("/healthz")).status_code == 200
            finally:
                release.set()
            await instance.extensions["backup_operations"].task
            state = await (await client.get(url, headers=HEADERS)).get_json()
            assert state["state"] == "done"
            assert state["steps"] > 0 and state["step"] == state["steps"]
            if kind == "restore":
                assert state["result"]["safety_backup"]
                assert (await client.get("/api/backups", headers=HEADERS)).status_code == 200
                page = await client.get("/", headers=HEADERS)
                assert 'id="backup-progress"' in await page.get_data(as_text=True)
                assert (await client.post(f"{url}/dismiss", headers=HEADERS)).status_code == 200
                assert (await (await client.get(url, headers=HEADERS)).get_json())["state"] == "dismissed"
            else:
                downloaded = await client.get(
                    f"/api/backups/{state['result']['name']}",
                    headers={**HEADERS, "Range": "bytes=0-99"},
                )
                assert downloaded.status_code == 206
                assert downloaded.headers["Content-Range"] == f"bytes 0-99/{state['result']['size']}"
                assert len(await downloaded.get_data()) == 100

    asyncio.run(check())


def test_resumable_upload_retries_chunks_and_validates_in_background(data):
    store = Backups(data, app.VERSION)
    snapshot = store.create()
    raw = store.path(snapshot["name"]).read_bytes()

    async def check():
        instance = app.create_app()
        async with instance.test_app():
            client = instance.test_client(use_cookies=False)
            for headers, expected in (({}, 403), ({"Origin": HEADERS["Origin"]}, 401)):
                assert (
                    await client.post(
                        "/api/backups/operations", headers=headers, json={"kind": "upload", "size": len(raw)}
                    )
                ).status_code == expected
            response = await client.post(
                "/api/backups/operations",
                headers=HEADERS,
                json={"kind": "upload", "size": len(raw), "id": "a" * 32},
            )
            state = await response.get_json()
            duplicate = await client.post(
                "/api/backups/operations",
                headers=HEADERS,
                json={"kind": "upload", "size": len(raw), "id": "a" * 32},
            )
            assert duplicate.status_code == 202
            assert (await duplicate.get_json())["id"] == state["id"]
            url = f"/api/backups/operations/{state['id']}"
            assert (
                await client.post("/api/backups/operations", headers=HEADERS, json={"kind": "create"})
            ).status_code == 503
            chunk_headers = {**HEADERS, "Content-Type": "application/zip", "Upload-Offset": "0"}
            for _ in range(2):
                result = await client.put(f"{url}/upload", headers=chunk_headers, data=raw[:100])
                assert result.status_code == 200
                assert (await result.get_json())["step"] == 100
            assert (
                await client.put(f"{url}/upload", headers=chunk_headers, data=b"tampered")
            ).status_code == 400
            assert (await client.post(f"{url}/finish", headers=HEADERS)).status_code == 400
            # A different page/request resumes at the acknowledged offset.
            assert (await client.get("/charts", headers=HEADERS)).status_code == 200
            result = await client.put(
                f"{url}/upload", headers={**chunk_headers, "Upload-Offset": "100"}, data=raw[100:]
            )
            assert (await result.get_json())["step"] == len(raw)
            assert (await client.post(f"{url}/finish", headers=HEADERS)).status_code == 202
            await instance.extensions["backup_operations"].task
            result = await (await client.get(url, headers=HEADERS)).get_json()
            assert result["state"] == "done"
            assert result["step"] == result["steps"] > 0
            assert store.path(result["result"]["name"]).read_bytes() == raw
            assert not instance.extensions["backup_operations"].upload_path.exists()

    asyncio.run(check())


def test_background_upload_failure_restart_and_cancellation_are_visible(data):
    async def check():
        instance = app.create_app()
        async with instance.test_app():
            client = instance.test_client(use_cookies=False)
            state = await (
                await client.post(
                    "/api/backups/operations", headers=HEADERS, json={"kind": "upload", "size": 3}
                )
            ).get_json()
            url = f"/api/backups/operations/{state['id']}"
            await client.put(
                f"{url}/upload",
                headers={**HEADERS, "Content-Type": "application/zip", "Upload-Offset": "0"},
                data=b"bad",
            )
            await client.post(f"{url}/finish", headers=HEADERS)
            await instance.extensions["backup_operations"].task
            result = await (await client.get(url, headers=HEADERS)).get_json()
            assert result["state"] == "failed" and result["error"] == "invalid"
            operations = instance.extensions["backup_operations"]
            state = operations.start("upload", TOKEN, size=5)
            url = f"/api/backups/operations/{state['id']}"
            assert (await client.post(f"{url}/cancel", headers=HEADERS)).status_code == 200
            assert not operations.busy and not operations.upload_path.exists()
            operations.start("create", TOKEN)
            restarted = backups.BackupOperations(operations.store)
            restarted.initialize()
            assert restarted.public()["state"] == "failed"
            assert restarted.public()["error"] == "interrupted"

    asyncio.run(check())
