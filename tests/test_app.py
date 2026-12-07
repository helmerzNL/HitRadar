import asyncio
import base64
import logging
import os
import re
import shlex
import shutil
import sqlite3
import struct
import subprocess
import sys
from html import unescape
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
import requests
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from py_vapid import Vapid

import app
from auth import Auth
from charts import Charts
from updates import RELEASES, ReleaseCheck, latest_release


@pytest.mark.skipif(not shutil.which("node"), reason="Node.js is needed to exercise backup UI behavior")
def test_backup_drop_validation_and_inline_progress_controls():
    script = r"""
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
function setup(active, backups = [], operationState = "running") {
  const ids = {};
  const nodes = [];
  const element = () => ({ dataset: {}, hidden: true, disabled: false, textContent: "", files: [],
    handlers: {}, attributes: {}, addEventListener(name, handler) { this.handlers[name] = handler; },
    setAttribute(name, value) { this.attributes[name] = value; }, removeAttribute() {},
    replaceChildren() {}, append() {}, prepend() {}, classList: { toggle() {} } });
  for (const id of ["backup-copy", "backup-panel", "backup-list", "backup-progress",
    "backup-progress-bar", "backup-status", "backup-detail", "backup-retry",
    "backup-dismiss", "backup-save", "backup-create", "backup-upload", "backup-drop", "backup-file"]) {
    ids[id] = element();
  }
  ids["backup-copy"].dataset = { invalid: "Invalid", single: "One file", size: "Too large",
    replacing: "Restoring", storage: "Storage unavailable", delete: "Delete", created: "Created",
    delete_confirm: "Delete permanently?", deleted: "Deleted" };
  ids["backup-panel"].querySelectorAll = () =>
    [ids["backup-create"], ids["backup-file"], ids["backup-retry"], ids["backup-dismiss"]];
  ids["backup-progress"].contains = control =>
    [ids["backup-retry"], ids["backup-dismiss"]].includes(control);
  let requests = 0;
  let deletes = 0;
  let confirm = false;
  let saved = active;
  vm.runInNewContext(fs.readFileSync("static/backups.js", "utf8"), {
    document: { getElementById: id => ids[id], createElement: () => { const node = element(); nodes.push(node); return node; },
      createElementNS: element,
      documentElement: { lang: "en" }, body: {dataset: {owner: "false"}} },
    sessionStorage: { getItem: () => JSON.stringify(saved),
      setItem: (_key, value) => {saved = JSON.parse(value);}, removeItem: () => {saved = null;} },
    navigator: {locks: {request: async (_name, work) => work()}},
    fetch: async (_url, options) => { requests++; if (options?.method === "DELETE") {
      assert.deepEqual(JSON.parse(options.body), {confirmed: true});
      deletes++; backups = [];
    } return {ok: true, json: async () => active && _url !== "/api/backups"
      ? {state: operationState, kind: active.kind, phase: "replacing", step: 1, steps: 3} : {backups}}; },
    setTimeout() {}, console: {warn() {}}, window: {confirm: () => confirm}, Intl, Error,
    crypto: {randomUUID: () => "test-id"},
  });
  return {ids, nodes, requests: () => requests, deletes: () => deletes,
    saved: () => saved, confirm: () => {confirm = true;}};
}
(async () => {
  const busy = setup({id: "job", kind: "restore"});
  await new Promise(setImmediate);
  assert.equal(busy.ids["backup-status"].textContent, "Restoring");
  assert.equal(busy.ids["backup-create"].disabled, true);
  assert.equal(busy.ids["backup-file"].disabled, true);
  assert.equal(busy.ids["backup-retry"].disabled, false);
  assert.equal(busy.ids["backup-dismiss"].disabled, false);
  const idle = setup(null);
  await new Promise(setImmediate);
  const drop = files => idle.ids["backup-drop"].handlers.drop({
    preventDefault() {}, dataTransfer: {files},
  });
  drop([{name: "one.zip", size: 1}, {name: "two.zip", size: 1}]);
  assert.equal(idle.ids["backup-status"].textContent, "One file");
  drop([{name: "chart.csv", size: 1}]);
  assert.equal(idle.ids["backup-status"].textContent, "Invalid");
  idle.ids["backup-file"].files = [{name: "large.zip", size: 1024 ** 3 + 1}];
  idle.ids["backup-file"].handlers.change();
  assert.equal(idle.ids["backup-status"].textContent, "Too large");
  assert.equal(idle.requests(), 1); // Rejected files never start a server operation.
  drop([{name: "valid.zip", size: 1}]);
  await new Promise(setImmediate);
  assert.equal(idle.ids["backup-status"].textContent, "Storage unavailable");
  assert.equal(idle.ids["backup-create"].disabled, false);
  assert.equal(idle.ids["backup-file"].disabled, false);
  const archives = setup(null, [{name: "archive.zip", size: 100}]);
  await new Promise(setImmediate);
  const remove = archives.nodes.find(node => node.textContent === "Delete");
  assert.equal(remove.attributes["aria-label"], "Delete archive.zip");
  await remove.handlers.click();
  assert.equal(archives.deletes(), 0);
  archives.confirm();
  await remove.handlers.click();
  assert.equal(archives.deletes(), 1);
  assert.equal(archives.ids["backup-status"].textContent, "Deleted");
  assert.equal(archives.ids["backup-file"].disabled, false);
  const complete = setup({id: "finished", kind: "create"}, [], "done");
  await new Promise(setImmediate);
  assert.equal(complete.ids["backup-status"].textContent, "Created");
  assert.equal(complete.ids["backup-create"].disabled, false);
  assert.equal(complete.ids["backup-file"].disabled, false);
  complete.ids["backup-create"].handlers.click();
  await new Promise(setImmediate);
  assert.equal(complete.saved().id, "testid");
  assert.equal(complete.saved().done, true);
  assert.equal(complete.ids["backup-create"].disabled, false);
  const dated = setup(null, [{name: "dated.zip", size: 1, created: "2026-12-06T22:05:00+00:00"}]);
  await new Promise(setImmediate);
  const timestamp = dated.nodes.find(node => node.dateTime);
  assert.equal(timestamp.dateTime, "2026-12-06T22:05:00+00:00");
  assert.equal(timestamp.textContent, "06-12-2026 - 22:05");
})().catch(error => { console.error(error); process.exitCode = 1; });
"""
    subprocess.run(["node", "-e", script], cwd=app.ROOT, env={**os.environ, "TZ": "UTC"}, check=True)


def b64(raw):
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def test_docker_runtime_files_can_import_application(tmp_path):
    runtime = tmp_path / "image"
    runtime.mkdir()
    for line in (app.ROOT / "Dockerfile").read_text().splitlines():
        if not line.startswith("COPY ") or "--from=" in line:
            continue
        *sources, destination = shlex.split(line)[1:]
        for name in sources:
            source = app.ROOT / name
            target = runtime / destination
            if source.is_dir():
                shutil.copytree(source, target)
            else:
                if len(sources) > 1 or destination.endswith("/"):
                    target /= source.name
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, target)
    environment = {
        **os.environ,
        "PYTHONPATH": "",
        "HITRADAR_DATA_DIR": str(tmp_path / "data"),
        "HITRADAR_ORIGIN": "http://localhost:7272",
        "HITRADAR_ARTIST_LOOKUP": "false",
        "HITRADAR_UPDATE_CHECK": "false",
    }
    subprocess.run([sys.executable, "-c", "import app"], cwd=runtime, env=environment, check=True)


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
            for url in ("/", "/charts", "/import", "/profile", "/settings"):
                response = await client.get(url, headers={"Cookie": "__Host-hitradar=x"})
                pages[url] = (response.status_code, await response.get_data(as_text=True))
        return pages

    pages = asyncio.run(check(True))
    assert all(status == 200 for status, _ in pages.values())
    assert 'id="chart-files"' in pages["/import"][1] and 'id="chart-files"' not in pages["/"][1]
    assert 'id="profile-form"' in pages["/profile"][1] and 'id="appearance-form"' in pages["/settings"][1]
    assert 'class="sidenav"' in pages["/"][1] and 'href="/import?lang=' not in pages["/"][1]
    assert 'href="/import?lang=' in pages["/charts"][1]
    assert (
        'href="/import?lang='
        not in pages["/charts"][1].split('<nav class="sidenav"', 1)[1].split("</nav>", 1)[0]
    )
    assert '<dialog class="account-dialog"' not in pages["/"][1]
    member = asyncio.run(check(False))
    assert member["/import"][0] in {401, 403}
    assert 'href="/import?lang=' not in member["/"][1]
    assert 'href="/import?lang=' not in member["/charts"][1]
    for status, html in (*pages.values(), *member.values()):
        if status != 200:
            continue
        menu = html.split('<details class="profile-menu"', 1)[1].split("</details>", 1)[0]
        main = html.split('<main class="page"', 1)[1].split("</main>", 1)[0]
        assert '<div id="reload" hidden>' in menu
        assert 'id="reload-now"' in menu
        assert 'id="reload"' not in main
        assert 'id="reload-now"' not in main
        assert html.count('id="reload-now"') == 1


def test_spotlight_pages_keep_real_track_identity_and_accessible_controls(monkeypatch, tmp_path):
    monkeypatch.setenv("HITRADAR_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(
        Auth,
        "account_for_token",
        lambda *_: {"id": "owner", "name": "Owner", "avatar": False, "owner": True},
    )

    async def check():
        instance = app.create_app()
        await instance.startup()
        store = Charts(tmp_path / "charts.sqlite3")
        name, title = 'Artist <"test">', 'Track <"test">'
        store.save("Example", 2024, 0, [{"position": 4, "artist": name, "title": title}])
        track_id = store.artist_tracks(name)[0]["track_id"]
        client = instance.test_client()
        for locale in app.MESSAGES:
            artist = await client.get("/artist", query_string={"name": name, "lang": locale})
            html = await artist.get_data(as_text=True)
            assert artist.status_code == 200
            assert 'class="spotlight-stage"' in html
            assert f'data-locale="{locale}"' in html
            assert "Artist &lt;&#34;test&#34;&gt;" in html and name not in html
            assert app.CHART_MESSAGES[locale]["spotlight_artist"] in html
            assert 'id="artist-info" role="status"' in html
            assert 'id="artist-audio"' in html and 'id="artist-timeline"' in html
            assert html.index("/static/chart_history.js?") < html.index("/static/artist.js?")
            for key in (
                "chart_journey",
                "artist_chart_help",
                "chart_help_label",
            ):
                assert f'data-{key.replace("_", "-")}="' in html
                assert unescape(app.CHART_MESSAGES[locale][key]) in unescape(html)
            assert 'data-entries-shown="' not in html and 'data-more="' not in html
            assert 'data-chart-journey-help="' not in html
            track = await client.get(f"/track?id={track_id}&lang={locale}")
            html = await track.get_data(as_text=True)
            assert track.status_code == 200
            assert "Track &lt;&#34;test&#34;&gt;" in html and title not in html
            assert 'id="track-play" disabled' in html and 'aria-pressed="false"' in html
            assert 'for="track-history-chart"' in html and 'id="track-appearances"' in html
            assert 'class="record-disc"' in html and 'id="track-audio"' in html
            assert app.CHART_MESSAGES[locale]["chart_journey"] in html
            assert html.index("/static/chart_history.js?") < html.index("/static/track.js?")
            assert "Midnight Frequency" not in html
        assert (await client.get("/track?id=" + "0" * 32)).status_code == 404

    asyncio.run(check())


def test_appearance_settings_use_labelled_native_controls_in_every_locale(monkeypatch, tmp_path):
    monkeypatch.setenv("HITRADAR_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(
        Auth,
        "account_for_token",
        lambda *_: {"id": "member", "name": "Member", "avatar": False, "owner": False},
    )

    async def check():
        instance = app.create_app()
        await instance.startup()
        client = instance.test_client()
        for locale in app.MESSAGES:
            response = await client.get("/settings?lang=" + locale)
            html = unescape(await response.get_data(as_text=True))
            assert response.status_code == 200
            assert '<form class="stack" id="appearance-form" aria-describedby="appearance-help">' in html
            assert html.count('type="radio" name="mode"') == 3
            assert html.count('type="radio" name="accent"') == 3
            assert "<legend>" + app.ACCOUNT_MESSAGES[locale]["theme_mode"] + "</legend>" in html
            assert 'type="checkbox" name="contrast"' in html
            assert 'type="checkbox" name="reduceMotion"' in html
            assert 'id="appearance-status" role="status"' in html
            assert 'href="#main-content"' in html and 'id="main-content" tabindex="-1"' in html
            assert app.ACCOUNT_MESSAGES[locale]["skip_content"] in html

    asyncio.run(check())


@pytest.mark.parametrize("owner", [True, False])
def test_settings_tabs_render_only_selected_controls_and_keep_locale(monkeypatch, tmp_path, owner):
    monkeypatch.setenv("HITRADAR_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(
        Auth,
        "account_for_token",
        lambda *_: {"id": "u", "name": "U", "avatar": False, "owner": owner},
    )
    controls = {
        "general": {"appearance-form"},
        "passkeys": {"add-passkey"},
        "device": {"push-status", "install"},
        "users": {"create-invite"},
        "backups": {"backup-panel"},
        "about": {"about-panel"},
    }

    async def check():
        instance = app.create_app()
        async with instance.test_app():
            client = instance.test_client()
            tabs = (
                controls
                if owner
                else {key: controls[key] for key in ("general", "passkeys", "device", "about")}
            )
            for locale in app.MESSAGES:
                assert app.ACCOUNT_MESSAGES[locale]["settings_device"].strip()
                for tab, expected in tabs.items():
                    response = await client.get(f"/settings?tab={tab}&lang={locale}")
                    html = await response.get_data(as_text=True)
                    assert response.status_code == 200
                    assert response.headers["Cache-Control"] == "no-store"
                    nav = html.split('<nav class="profile-tabs"', 1)[1].split("</nav>", 1)[0]
                    assert nav.count('aria-current="page"') == 1
                    assert f'href="/settings?tab={tab}&amp;lang={locale}" aria-current="page"' in nav
                    assert nav.count('class="mdi-icon"') == len(tabs)
                    assert nav.count("aria-label=") == len(tabs) + 1
                    for link in controls:
                        assert (f'href="/settings?tab={link}&amp;lang={locale}"' in nav) == (link in tabs)
                    for control in set().union(*controls.values()):
                        assert (f'id="{control}"' in html) == (control in expected)
                    assert ('src="/static/backups.js?' in html) == owner
                    assert ('id="backup-progress"' in html) == owner
                    if owner and tab != "backups":
                        assert "data-background-backup hidden" in html
                    if owner and tab == "backups":
                        panel_start = html.index('id="backup-panel"')
                        progress_start = html.index('id="backup-progress"')
                        assert panel_start < progress_start < html.index("</section>", panel_start)
                        assert html.count('id="backup-progress"') == 1
                        assert "backup-progress--inline" in html
                        assert "data-background-backup hidden" not in html
                        assert 'id="backup-drop" class="drop-zone"' in html
                        assert 'id="backup-file"' in html
                    if tab == "general":
                        for language in app.MESSAGES:
                            assert f'href="/settings?tab=general&amp;lang={language}"' in html
                    if tab == "device":
                        assert 'id="subscribe"' in html and 'id="unsubscribe"' in html
                        assert 'id="test-push"' in html
            default = await (await client.get("/settings")).get_data(as_text=True)
            assert 'href="/settings?tab=general&amp;lang=en" aria-current="page"' in default
            assert (await client.get("/settings?tab=unknown")).status_code == 404
            if not owner:
                for tab in ("users", "backups"):
                    assert (await client.get(f"/settings?tab={tab}")).status_code == 403

    asyncio.run(check())


def test_language_menu_preserves_page_filters_and_build_details(monkeypatch, tmp_path):
    monkeypatch.setenv("HITRADAR_DATA_DIR", str(tmp_path))
    build = "abcdef1234567890abcdef1234567890abcdef1234"
    monkeypatch.setenv("HITRADAR_COMMIT", build)
    monkeypatch.setattr(
        Auth,
        "account_for_token",
        lambda *_: {"id": "member", "name": "Member", "avatar": False, "owner": False},
    )

    class Links(HTMLParser):
        def __init__(self):
            super().__init__()
            self.languages = []

        def handle_starttag(self, tag, attrs):
            attrs = dict(attrs)
            if tag == "a" and "lang" in attrs:
                self.languages.append(attrs)

    async def check():
        instance = app.create_app()
        async with instance.test_app():
            client = instance.test_client()
            for path, query in (
                ("/settings", {"tab": ["about"], "lang": ["nl"]}),
                ("/", {"chart": ["one", "two"], "year_from": ["2020"], "lang": ["nl", "en"]}),
                ("/statistics", {"lang": ["nl"]}),
            ):
                response = await client.get(
                    path, query_string=[(name, value) for name, values in query.items() for value in values]
                )
                html = await response.get_data(as_text=True)
                assert response.status_code == 200
                menu = html.split('id="language-menu"', 1)[1].split("</details>", 1)[0]
                summary = menu.split("</summary>", 1)[0]
                assert summary.count('class="language-flag"') == 1
                assert "#nl" in summary and "Nederlands" not in summary
                links = Links()
                links.feed(menu)
                assert len(links.languages) == 6
                for link in links.languages:
                    target = urlsplit(link["href"])
                    assert target.path == path
                    assert parse_qs(target.query) == {**query, "lang": [link["lang"]]}
                    translated = await client.get(link["href"])
                    assert translated.status_code == 200
                    assert f'<html lang="{link["lang"]}">' in await translated.get_data(as_text=True)
                assert 'id="navigation-toggle"' in html and 'aria-controls="navigation-links"' in html
                navigation = html.split('id="navigation-links">', 1)[1].split("</div>", 1)[0]
                assert re.search(
                    r'href="/statistics\?lang=nl"(?: aria-current="page")? aria-label=', navigation
                )
                assert navigation.count('class="sidenav__label"') == 5
                footer = html.split('<footer class="sidenav__footer">', 1)[1].split("</footer>", 1)[0]
                assert f"v{app.VERSION}" in footer and build in footer
            about = await (await client.get("/settings?tab=about&lang=nl")).get_data(as_text=True)
            assert build in about and "charts.sqlite3" in about and "SQLite" in about
            assert 'data-stat-count="0"' in about
            monkeypatch.setattr(Auth, "account_for_token", lambda *_: None)
            login = await (await client.get("/settings?tab=about")).get_data(as_text=True)
            assert 'id="about-panel"' not in login and "charts.sqlite3" not in login

    asyncio.run(check())


@pytest.mark.parametrize("mode", ["login", "setup", "invite", "unconfigured"])
def test_login_uses_shared_flag_menu_inside_card(monkeypatch, tmp_path, mode):
    monkeypatch.setenv("HITRADAR_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("HITRADAR_SETUP_CODE", "x" * 32 if mode == "setup" else "")
    monkeypatch.setattr(Auth, "owner", lambda *_: {"id": "owner"} if mode == "login" else None)

    async def check():
        instance = app.create_app()
        async with instance.test_app():
            client = instance.test_client()
            for locale in app.MESSAGES:
                query = {"lang": locale, "next": "/oauth/authorize?client_id=example"}
                if mode == "invite":
                    query["join"] = "1"
                response = await client.get("/", query_string=query)
                html = await response.get_data(as_text=True)
                assert response.status_code == 200
                card = html.split('<section class="auth-card">', 1)[1].split("</section>", 1)[0]
                menu = card.split('id="language-menu"', 1)[1].split("</details>", 1)[0]
                summary = menu.split("</summary>", 1)[0]
                assert f"#{locale}" in summary
                assert f'aria-label="{app.MESSAGES[locale]["language"]}"' in summary
                assert menu.count('class="language-flag"') == 7
                assert menu.count('aria-current="page"') == 1
                assert 'class="lang-switch"' not in html
                assert "/static/navigation.js?v=" in html
                if mode != "unconfigured":
                    assert f'data-phase="{mode}"' in card
                for code, name in app.LANGUAGES:
                    match = re.search(r'<a [^>]*href="([^"]+)" lang="' + code + '"', menu)
                    assert match
                    target = urlsplit(unescape(match[1]))
                    assert target.path == "/"
                    assert parse_qs(target.query) == {**{k: [v] for k, v in query.items()}, "lang": [code]}
                    assert name in menu and f"#{code}" in menu

    asyncio.run(check())


def test_navigation_collapse_persistence_and_language_menu_keyboard_behavior():
    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js is required for the browser script regression")
    script = r"""
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
class Element {
  constructor() {
    this.events = {}; this.dataset = {}; this.attrs = {}; this.hidden = true; this.open = false;
    this.classes = new Set();
    this.classList = {
      contains: (name) => this.classes.has(name),
      toggle: (name, active) => active ? this.classes.add(name) : this.classes.delete(name),
    };
  }
  addEventListener(name, handler) { this.events[name] = handler; }
  setAttribute(name, value) { this.attrs[name] = value; }
  contains(target) { return target === this; }
  querySelector() { return { focus: () => this.focused = true }; }
}
for (const stored of [null, "true", "false"]) {
  for (const blocked of [false, true]) {
    const ids = Object.fromEntries(["sidenav", "navigation-toggle", "navigation-status",
      "profile-menu", "language-menu"].map((id) => [id, new Element()]));
    ids["navigation-toggle"].dataset = { collapse: "Collapse", expand: "Expand" };
    ids["navigation-toggle"].setAttribute("aria-expanded", "true");
    ids["navigation-status"].dataset.failed = "Storage failed";
    const count = new Element(); count.dataset.statCount = "12345";
    const events = {}; const storage = new Map();
    storage.set("hitradar.navigationCollapsed", stored);
    const warnings = [];
    vm.runInNewContext(fs.readFileSync("static/navigation.js", "utf8"), {
      console: { warn: (...args) => warnings.push(args) },
      Intl,
      document: {
        documentElement: { lang: "nl" }, getElementById: (id) => ids[id],
        querySelectorAll: () => [count], querySelector: () => null,
        addEventListener: (name, handler) => events[name] = handler,
      },
      localStorage: {
        getItem: (key) => { if (blocked) throw Error("blocked"); return storage.get(key); },
        setItem: (key, value) => { if (blocked) throw Error("blocked"); storage.set(key, value); },
      },
    });
    const initial = !blocked && stored === "true";
    const toggle = ids["navigation-toggle"]; const sidebar = ids.sidenav;
    assert.equal(toggle.hidden, false);
    assert.equal(sidebar.classList.contains("is-collapsed"), initial);
    assert.equal(toggle.attrs["aria-expanded"], String(!initial));
    toggle.events.click();
    assert.equal(sidebar.classList.contains("is-collapsed"), !initial);
    assert.equal(toggle.attrs["aria-expanded"], String(initial));
    assert.equal(toggle.attrs["aria-label"], initial ? "Collapse" : "Expand");
    if (blocked) {
      assert.equal(ids["navigation-status"].hidden, false);
      assert.equal(ids["navigation-status"].textContent, "Storage failed");
      assert.equal(warnings.length, 2);
    } else assert.equal(storage.get("hitradar.navigationCollapsed"), String(!initial));
    toggle.events.click();
    assert.equal(sidebar.classList.contains("is-collapsed"), initial);
    assert.equal(count.textContent, "12.345");
    const language = ids["language-menu"]; const profile = ids["profile-menu"];
    profile.open = language.open = true;
    language.events.toggle();
    assert.equal(profile.open, false);
    events.keydown({ key: "Escape" });
    assert.equal(language.open, false);
    assert.equal(language.focused, true);
    language.open = true;
    events.click({ target: language });
    assert.equal(language.open, true);
    events.click({ target: {} });
    assert.equal(language.open, false);
  }
}
const language = new Element();
const events = {};
vm.runInNewContext(fs.readFileSync("static/navigation.js", "utf8"), {
  Intl,
  document: {
    documentElement: { lang: "en" },
    getElementById: (id) => id === "language-menu" ? language : null,
    querySelectorAll: () => [], querySelector: () => null,
    addEventListener: (name, handler) => events[name] = handler,
  },
});
language.open = true;
language.events.toggle();
events.click({ target: language });
assert.equal(language.open, true);
events.keydown({ key: "Escape" });
assert.equal(language.open, false);
assert.equal(language.focused, true);
language.open = true;
events.click({ target: {} });
assert.equal(language.open, false);
"""
    subprocess.run([node, "-e", script], cwd=Path(__file__).resolve().parents[1], check=True)


def test_account_settings_script_handles_separate_passkeys_and_users_tabs():
    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js is required for the browser script regression")
    script = r"""
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const raw = fs.readFileSync("static/account.js", "utf8");
const source = raw.split("\n").filter(line => !line.includes("await import(")).join("\n");
class Element {
  constructor() { this.children = []; this.dataset = {}; this.events = {}; this.textContent = ""; }
  addEventListener(event, callback) { this.events[event] = callback; }
  replaceChildren(...children) { this.children = children; }
  append(child) { this.children.push(child); }
}
async function check(tab, owner, fail = false) {
  const ids = { "account-copy": new Element(), "profile-menu": new Element() };
  ids["account-copy"].dataset = { failed: "Failed", owner: "Owner", member: "Member" };
  if (tab === "passkeys") {
    for (const id of ["account-keys", "keys-status", "add-passkey"]) ids[id] = new Element();
  } else if (tab === "users") {
    for (const id of ["account-users", "account-invites", "users-status", "create-invite"])
      ids[id] = new Element();
  }
  let requests = 0;
  const warnings = [];
  const context = {
    authorize: async () => {},
    Blob, console: { warn: (...args) => warnings.push(args) },
    document: {
      getElementById: id => ids[id] || null, addEventListener() {},
      createElement: () => new Element()
    },
    fetch: async path => {
      assert.equal(path, "/api/auth/settings");
      requests++;
      return {
        ok: !fail, status: fail ? 503 : 200,
        json: async () => ({
          keys: ["Laptop"],
          users: owner ? [{ id: "owner", name: "Owner" }, { id: "member", name: "Member" }] : null,
          invites: owner ? [{ id: "invite", name: "Invite" }] : null
        })
      };
    }
  };
  vm.runInNewContext(source, context);
  for (let i = 0; i < 4; i++) await new Promise(resolve => setImmediate(resolve));
  assert.equal(requests, ["passkeys", "users"].includes(tab) ? 1 : 0);
  if (fail) {
    assert.equal(ids[tab === "users" ? "users-status" : "keys-status"].textContent, "Failed");
    assert.equal(warnings.length, 1);
  } else {
    assert.equal(warnings.length, 0);
    if (tab === "passkeys") assert.equal(ids["account-keys"].children[0].textContent, "Laptop");
    if (tab === "users") {
      assert.equal(ids["account-users"].children.length, 2);
      assert.equal(ids["account-users"].children[1].children.length, 1);
      assert.equal(ids["account-invites"].children[0].textContent, "Invite");
    }
  }
}
(async () => {
  await check("passkeys", true);
  await check("passkeys", false);
  await check("users", true);
  await check("passkeys", true, true);
  await check("users", true, true);
  await check("general", true);
})().catch(error => { console.error(error); process.exitCode = 1; });
"""
    subprocess.run([node, "-e", script], cwd=app.ROOT, check=True)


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
