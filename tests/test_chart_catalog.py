import asyncio
import io
import json
import re
import shutil
import sqlite3
import subprocess
from contextlib import closing
from html import unescape
from urllib.parse import parse_qs, urlsplit

import pytest
from PIL import Image
from werkzeug.datastructures import FileStorage

import app
from auth import AVATAR_LIMIT, Auth
from charts import Charts, ImportProblem

ROWS = [{"position": 1, "artist": "Example artist", "title": "Shared track"}]


def logo():
    buffer = io.BytesIO()
    Image.new("RGBA", (320, 160), (255, 0, 0, 128)).save(buffer, "PNG")
    return buffer.getvalue()


def test_existing_chart_database_upgrades_without_changing_import_identity(tmp_path):
    path = tmp_path / "charts.sqlite3"
    with closing(sqlite3.connect(path)) as db, db:
        db.execute(
            "CREATE TABLE charts(id TEXT PRIMARY KEY, name TEXT NOT NULL, name_key TEXT NOT NULL UNIQUE)"
        )
        db.execute("INSERT INTO charts VALUES (?, 'Top 40', 'top 40')", ("a" * 32,))
    store = Charts(path)
    store.initialize()
    fresh = Charts(tmp_path / "fresh.sqlite3")
    fresh.initialize()
    with closing(store.connect()) as upgraded, closing(fresh.connect()) as clean:
        tables = [row[0] for row in clean.execute("SELECT name FROM sqlite_master WHERE type = 'table'")]
        for table in tables:
            assert [tuple(row) for row in upgraded.execute(f"PRAGMA table_info({table})")] == [
                tuple(row) for row in clean.execute(f"PRAGMA table_info({table})")
            ]
    edition = store.save("Top 40", 2026, 10, ROWS)
    identifier = store.editions()[0]["chart_id"]
    assert identifier == "a" * 32
    assert store.catalog()[0]["country"] == ""
    assert store.update_chart(identifier, "Nederlandse Top 40", "First line\nSecond line", "NL", b"logo")
    store.initialize()
    store.save("TOP 40", 2026, 11, ROWS)
    assert len(store.catalog()) == 1
    details = store.catalog()[0]
    assert (details["name"], details["description"], details["country"], details["logo"]) == (
        "Nederlandse Top 40",
        "First line\nSecond line",
        "NL",
        1,
    )
    assert (details["editions"], details["first_week"], details["last_week"]) == (2, 10, 11)
    assert store.exists("Top 40", 2026, 10)
    assert store.editions()[0]["import_name"] == "Top 40"
    track_id = store.entries(edition, "", 0)["rows"][0]["track_id"]
    assert store.track_stats(track_id)["appearances"][0]["chart"] == "Nederlandse Top 40"
    assert store.artist_tracks("Example artist")[0]["appearances"][0]["chart"] == "Nederlandse Top 40"
    assert store.library({}, "year", True, 0)["rows"][0]["charts"] == ["Nederlandse Top 40"]
    assert store.update_chart(identifier, "New name", "", "GB")
    assert store.chart_logo(identifier) == b"logo"
    assert store.update_chart(identifier, "New name", "", "GB", remove_logo=True)
    assert store.chart_logo(identifier) is None


def test_confirmed_delete_is_atomic_and_keeps_other_charts_and_shared_tracks(tmp_path):
    store = Charts(tmp_path / "charts.sqlite3")
    store.initialize()
    first = store.save("To delete", 2024, 0, ROWS)
    store.save("To delete", 2026, 9, ROWS)
    other = store.save("Keep", 2025, 0, ROWS)
    identifier = next(row["chart_id"] for row in store.editions() if row["id"] == first)
    store.update_chart(identifier, "Visible name", "Description", "NL", b"logo")
    confirm = {"confirmed": True, "name": "Visible name", "editions": 2}
    for invalid in (
        {},
        {**confirm, "confirmed": False},
        {**confirm, "name": "To delete"},
        {**confirm, "editions": 1},
        {**confirm, "editions": True},
    ):
        with pytest.raises(ImportProblem, match="chart_confirmation"):
            store.delete_chart(identifier, invalid)
        assert store.catalog(identifier)[0]["editions"] == 2
    with closing(store.connect()) as db, db:
        db.execute("""CREATE TRIGGER fail_delete BEFORE DELETE ON charts BEGIN
            SELECT RAISE(ABORT, 'simulated failure'); END""")
    with pytest.raises(sqlite3.IntegrityError, match="simulated failure"):
        store.delete_chart(identifier, confirm)
    assert store.summary()["entries"] == 3
    assert store.catalog(identifier)[0]["editions"] == 2
    assert store.chart_logo(identifier) == b"logo"
    with closing(store.connect()) as db, db:
        db.execute("DROP TRIGGER fail_delete")
    assert store.delete_chart(identifier, confirm)
    assert store.catalog(identifier) == []
    assert store.chart_logo(identifier) is None
    assert store.entries(first, "", 0)["rows"] == []
    assert len(store.entries(other, "", 0)["rows"]) == 1
    assert store.summary()["tracks"] == store.summary()["entries"] == store.summary()["editions"] == 1
    assert not store.delete_chart(identifier, confirm)


def test_chart_editions_are_complete_scoped_and_newest_first(tmp_path):
    store = Charts(tmp_path / "charts.sqlite3")
    store.initialize()
    annual = store.save("Annual", 2025, 0, ROWS)
    for week in range(1, 54):
        store.save("Weekly", 2026, week, ROWS)
    store.save("Weekly", 2025, 52, ROWS)
    identifier = next(row["id"] for row in store.catalog() if row["name"] == "Weekly")
    editions = store.chart_editions(identifier)
    assert len(editions) == 54
    assert [(row["year"], row["week"]) for row in editions] == [(2026, week) for week in range(53, 0, -1)] + [
        (2025, 52)
    ]
    assert all(row["entries"] == 1 for row in editions)
    assert annual not in {row["id"] for row in editions}
    assert store.chart_editions("0" * 32) == []
    with closing(store.connect()) as db, db:
        db.execute("DELETE FROM entries WHERE edition_id = ?", (editions[0]["id"],))
    assert store.chart_editions(identifier)[0]["entries"] == 0
    assert store.chart_editions(identifier)[0]["top"] == []


def test_edition_previews_are_paged_scoped_and_keep_dates_and_individual_artists(tmp_path):
    store = Charts(tmp_path / "charts.sqlite3")
    store.initialize()
    rows = [
        {"position": position, "artist": "First Artist feat. Guest", "title": f"Track {position}"}
        for position in range(1, 7)
    ]
    dated = store.save("Weekly", 2020, 53, rows, chart_date="2021-01-02")
    for week in range(1, 15):
        store.save("Weekly", 2021, week, rows[::-1])
    store.save("Other", 2021, 15, ROWS)
    identifier = next(row["id"] for row in store.catalog() if row["name"] == "Weekly")
    assert store.chart_edition_years(identifier) == [
        {"year": 2021, "weekly": 1, "editions": 14},
        {"year": 2020, "weekly": 1, "editions": 1},
    ]
    first = store.chart_editions(identifier, 2021, 0)
    second = store.chart_editions(identifier, 2021, 12)
    assert [edition["week"] for edition in first] == list(range(14, 2, -1))
    assert [edition["week"] for edition in second] == [2, 1]
    assert all(edition["entries"] == 6 for edition in first + second)
    for edition in first + second:
        assert [track["position"] for track in edition["top"]] == [1, 2, 3, 4, 5]
        assert [track["title"] for track in edition["top"]] == [f"Track {n}" for n in range(1, 6)]
        assert all(track["artists"] == ["First Artist", "Guest"] for track in edition["top"])
    assert store.chart_editions(identifier, 2021, 24) == []
    edition = store.chart_editions(identifier, 2020, 0)[0]
    assert (edition["id"], edition["chart_date"]) == (dated, "2021-01-02")


def test_chart_edition_page_is_localized_scoped_and_readable_by_members(monkeypatch, tmp_path):
    monkeypatch.setenv("HITRADAR_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(
        Auth,
        "account_for_token",
        lambda _, token: (
            {"id": token, "name": token, "avatar": False, "owner": token == "owner"}
            if token in {"owner", "member"}
            else None
        ),
    )

    async def check():
        async with app.create_app().test_app() as instance:
            store = instance.app.extensions["import_jobs"].charts
            annual = store.save("Annual", 2024, 0, ROWS)
            weekly = store.save("Weekly", 2026, 10, ROWS)
            store.save("Weekly", 2026, 11, ROWS)
            identifier = next(row["id"] for row in store.catalog() if row["name"] == "Weekly")
            store.update_chart(identifier, '<"Display">', "<Description>", "NL")
            client = instance.app.test_client(use_cookies=False)
            url = f"/charts/{identifier}"
            assert (await client.get(url)).status_code == 401
            for user in ("owner", "member"):
                headers = {"Cookie": f"hitradar-local={user}"}
                for locale in app.MESSAGES:
                    response = await client.get(url + "?lang=" + locale, headers=headers)
                    html = await response.get_data(as_text=True)
                    assert response.status_code == 200
                    assert response.headers["Cache-Control"] == "no-store"
                    assert 'id="chart-editions-title">&lt;&#34;Display&#34;&gt;</h1>' in html
                    assert "&lt;Description&gt;" in html
                    assert app.CHART_MESSAGES[locale]["chart_editions_help"] in unescape(html)
                    assert html.count('data-edition="') == 2
                    assert 'class="edition-year-filter"' not in html
                    assert 'class="edition-top"' in html
                    assert f'data-edition="{weekly}"' in html
                    assert annual not in html
                    assert 'id="chart-entries"' not in html
                    assert 'data-chart-country="NL"' in html
                    assert 'aria-current="page"' in html
                for bad_id in ("not-an-id", "0" * 32):
                    assert (await client.get("/charts/" + bad_id, headers=headers)).status_code == 404
            annual_id = next(row["id"] for row in store.catalog() if row["name"] == "Annual")
            headers = {"Cookie": "hitradar-local=member"}
            html = await (await client.get(f"/charts/{annual_id}?lang=en", headers=headers)).get_data(
                as_text=True,
            )
            assert '<th scope="col">Week</th>' not in html
            with closing(store.connect()) as db, db:
                db.execute("DELETE FROM entries WHERE edition_id = ?", (annual,))
                db.execute("DELETE FROM editions WHERE id = ?", (annual,))
            html = await (await client.get(f"/charts/{annual_id}?lang=en", headers=headers)).get_data(
                as_text=True,
            )
            assert app.CHART_MESSAGES["en"]["chart_editions_empty"] in html
            assert 'id="chart-editions-table"' not in html

    asyncio.run(check())


def test_edition_cards_link_exact_filters_and_page_with_the_selected_year(monkeypatch, tmp_path):
    monkeypatch.setenv("HITRADAR_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(
        Auth,
        "account_for_token",
        lambda _, token: {"id": "member", "name": "Member", "avatar": False, "owner": False},
    )

    async def check():
        async with app.create_app().test_app() as instance:
            store = instance.app.extensions["import_jobs"].charts
            rows = [
                {"position": n, "artist": "Artist One feat. Guest & Friend", "title": f"<Track {n}>"}
                for n in range(1, 7)
            ]
            dated = store.save("Hot 100", 2020, 53, rows, chart_date="2021-01-02")
            for week in range(1, 15):
                store.save("Hot 100", 2021, week, rows)
            identifier = store.catalog()[0]["id"]
            client = instance.app.test_client(use_cookies=False)
            headers = {"Cookie": "hitradar-local=member"}
            url = f"/charts/{identifier}?lang=en"
            html = await (await client.get(url, headers=headers)).get_data(as_text=True)
            assert html.count('data-edition="') == 12
            assert '<option value="2021" selected>' in html
            assert 'rel="prev"' not in html
            next_url = unescape(re.search(r'rel="next" href="([^"]+)"', html)[1])
            assert parse_qs(urlsplit(next_url).query) == {"year": ["2021"], "offset": ["12"], "lang": ["en"]}
            second = await (await client.get(next_url, headers=headers)).get_data(as_text=True)
            assert second.count('data-edition="') == 2
            assert 'rel="next"' not in second
            assert 'rel="prev"' in second
            html = await (await client.get(url + "&year=2020&offset=0", headers=headers)).get_data(
                as_text=True
            )
            assert f'data-edition="{dated}"' in html
            assert '<time datetime="2021-01-02">2021-01-02</time>' in html
            assert "&lt;Track 5&gt;" in html
            assert "&lt;Track 6&gt;" not in html
            link = unescape(re.search(r'href="(/\?chart=[^"]+)"', html)[1])
            assert parse_qs(urlsplit(link).query) == {
                "chart": [identifier],
                "year_from": ["2020"],
                "year_to": ["2020"],
                "week_from": ["53"],
                "week_to": ["53"],
                "lang": ["en"],
            }
            track_link = unescape(re.search(r'href="(/track\?[^"]+)"', html)[1])
            artist_links = [unescape(link) for link in re.findall(r'href="(/artist\?[^"]+)"', html)]
            assert {parse_qs(urlsplit(link).query)["name"][0] for link in artist_links} == {
                "Artist One",
                "Guest",
                "Friend",
            }
            assert (await client.get(track_link, headers=headers)).status_code == 200
            assert all(
                [(await client.get(link, headers=headers)).status_code == 200 for link in artist_links]
            )
            for invalid in ("year=2022", "year=x", "offset=-1", "offset=1000000", "offset=x"):
                assert (await client.get(url + "&" + invalid, headers=headers)).status_code == 400

    asyncio.run(check())


@pytest.mark.skipif(not shutil.which("node"), reason="Node.js is needed to exercise chart country filtering")
def test_chart_country_filter_uses_only_present_countries_and_hides_when_not_useful():
    source = (app.ROOT / "static" / "chart_catalog.js").read_text(encoding="utf-8")
    harness = r"""
const vm = require("node:vm");
const assert = require("node:assert/strict");
class Element {
  constructor(tag) { this.tag = tag; this.children = []; this.listeners = {}; this.value = ""; }
  append(...children) { this.children.push(...children); }
  replaceChildren(...children) { this.children = children; this.value = ""; }
  setAttribute(key, value) { this[key] = value; }
  addEventListener(key, handler) { this.listeners[key] = handler; }
}
function Option(label, value) { const result = new Element("option"); result.textContent=label;
  result.value=value; return result; }
async function check(countries, visible) {
  const ids = {};
  for (const id of ["chart-catalog-copy","chart-country-filter","chart-country-filter-label",
      "chart-catalog-list","chart-catalog-status"]) ids[id] = new Element("div");
  ids["chart-catalog-copy"].dataset = {locale:"nl",owner:"false",saved:"Saved",
      chartCountryNone:"Not specified",chartAllCountries:"Alle landen",statEmpty:"Empty",
      chartViewEditions:"Bekijk edities"};
  const rows = countries.map((country, index) => ({id:String(index),name:"Chart "+index,
      country,logo:false,description:"",editions:1,first_year:2026,last_year:2026,
      first_week:0,last_week:0}));
  vm.runInNewContext(SOURCE, {
    document:{getElementById:id=>ids[id]||null,createElement:tag=>new Element(tag)},
    Intl, Option, URLSearchParams, location:{search:""},
    fetch:async()=>({ok:true,json:async()=>rows}),
  });
  await new Promise(resolve=>setImmediate(resolve));
  const filter = ids["chart-country-filter"];
  assert.equal(ids["chart-country-filter-label"].hidden, !visible);
  assert.deepEqual(filter.children.map(option=>option.value).sort(),
      ["", ...new Set(countries.filter(Boolean))].sort());
  assert.equal(ids["chart-catalog-list"].children.length, countries.length);
  for (const country of [...new Set(countries.filter(Boolean))]) {
    filter.value=country; filter.listeners.change();
    assert.equal(ids["chart-catalog-list"].children.length, countries.filter(c=>c===country).length);
  }
  filter.value="";filter.listeners.change();
  assert.equal(ids["chart-catalog-list"].children.length, countries.length);
  if (rows.length) {
    const link=ids["chart-catalog-list"].children[0].children[0].children[1].children[0];
    assert.equal(link.href, "/?chart=0&lang=nl");
    assert.equal(link.className, "artist-link chart-tile-link");
    const editionsLink=ids["chart-catalog-list"].children[0].children[2];
    assert.equal(editionsLink.href, "/charts/0?lang=nl");
    assert.equal(editionsLink.textContent, "Bekijk edities");
  }
}
(async()=>{
  await check([],false);
  await check([""],false);
  await check(["NL","NL"],false);
  await check(["NL",""],false);
  await check(["NL","US","NL",""],true);
})().catch(error=>{console.error(error);process.exitCode=1;});
"""
    subprocess.run(["node", "-e", "const SOURCE=" + json.dumps(source) + ";" + harness], check=True)


def test_catalog_api_permissions_locales_and_persistent_logo(monkeypatch, tmp_path):
    monkeypatch.setenv("HITRADAR_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(
        Auth,
        "account_for_token",
        lambda _, token: (
            {"id": token, "name": token, "avatar": False, "owner": token == "owner"}
            if token in {"owner", "member"}
            else None
        ),
    )

    async def check():
        instance = app.create_app()
        async with instance.test_app():
            store = Charts(tmp_path / "charts.sqlite3")
            store.save("Original", 2024, 52, ROWS)
            store.save("Original", 2025, 1, ROWS)
            identifier = store.catalog()[0]["id"]
            url = f"/api/charts/catalog/{identifier}"
            owner = {"Origin": "http://localhost:7272", "Cookie": "hitradar-local=owner"}
            member = {**owner, "Cookie": "hitradar-local=member"}
            guest = {"Origin": owner["Origin"]}
            client = instance.test_client(use_cookies=False)
            form = {"name": 'Display <"name">', "description": "First\nSecond", "country": "IT"}
            confirm = {"confirmed": True, "name": form["name"], "editions": 2}
            for headers, status in ((guest, 401), (member, 403)):
                assert (await client.post(url, headers=headers, form=form)).status_code == status
                assert (
                    await client.post(url + "/delete", headers=headers, json=confirm)
                ).status_code == status
            assert (await client.get("/api/charts/catalog", headers=guest)).status_code == 401
            assert (await client.get(url + "/logo", headers=guest)).status_code == 401
            assert (
                await client.post(url, headers={**owner, "Origin": "https://other.example"}, form=form)
            ).status_code == 403
            assert (
                await client.post(
                    url + "/delete", headers={**owner, "Origin": "https://other.example"}, json=confirm
                )
            ).status_code == 403
            assert (await client.get(f"/charts/{identifier}/edit", headers=member)).status_code == 403
            response = await client.post(
                url,
                headers=owner,
                form=form,
                files={
                    "logo": FileStorage(
                        stream=io.BytesIO(logo()), filename="logo.png", content_type="image/png"
                    ),
                },
            )
            assert response.status_code == 200
            image_response = await client.get(url + "/logo", headers=member)
            assert image_response.content_type == "image/webp"
            assert image_response.headers["Cache-Control"] == "no-store"
            with Image.open(io.BytesIO(await image_response.get_data())) as image:
                assert image.size == (192, 96)
                assert image.mode == "RGBA"
            assert (await client.post(url, headers=owner, form=form)).status_code == 200
            assert (await client.get(url + "/logo", headers=owner)).status_code == 200
            for locale in app.MESSAGES:
                assert app.CHART_MESSAGES[locale].keys() == app.CHART_MESSAGES["en"].keys()
                page = await client.get(f"/charts?lang={locale}", headers=owner)
                html = unescape(await page.get_data(as_text=True))
                assert page.status_code == 200
                assert page.headers["Cache-Control"] == "no-store"
                assert app.CHART_MESSAGES[locale]["chart_delete_next"] in html
                assert 'id="chart-delete-form" class="stack" hidden' in html
                assert 'id="chart-delete-final" disabled' in html
                page = await client.get(f"/charts/{identifier}/edit?lang={locale}", headers=owner)
                html = await page.get_data(as_text=True)
                assert page.status_code == 200 and 'value="IT" selected' in html
                assert "Display &lt;&#34;name&#34;&gt;" in html
                assert 'id="chart-country" name="country"' in html
                assert app.CHART_MESSAGES[locale]["chart_edit"] in unescape(html)
            html = await (await client.get("/charts", headers=member)).get_data(as_text=True)
            assert 'href="/charts?lang=' in html and 'id="chart-delete"' not in html
            assert 'data-owner="false"' in html
            assert (
                await client.post(url, headers=owner, form={**form, "remove_logo": "true"})
            ).status_code == 200
            assert (await client.get(url + "/logo", headers=owner)).status_code == 404
            assert (await client.post(url + "/delete", headers=owner, json={})).status_code == 409
            assert (await client.post(url + "/delete", headers=owner, json=confirm)).status_code == 200
            assert (await client.get("/api/charts/catalog", headers=member)).status_code == 200
            assert (await client.get(f"/charts/{identifier}/edit", headers=owner)).status_code == 404
            assert (await client.post(url, headers=owner, form=form)).status_code == 404

    asyncio.run(check())


@pytest.mark.parametrize(
    "change",
    [
        {"name": ""},
        {"name": "x" * 101},
        {"name": "line\nbreak"},
        {"description": "x" * 2001},
        {"description": "\x00"},
        {"country": "ZZ"},
        {"country": "nl"},
        {"remove_logo": "yes"},
    ],
)
def test_catalog_rejects_invalid_metadata_without_changes(monkeypatch, tmp_path, change):
    monkeypatch.setenv("HITRADAR_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(Auth, "account_for_token", lambda *_: {"id": "owner", "owner": True})

    async def check():
        instance = app.create_app()
        async with instance.test_app():
            store = instance.extensions["import_jobs"].charts
            store.save("Example", 2026, 0, ROWS)
            identifier = store.catalog()[0]["id"]
            response = await instance.test_client().post(
                f"/api/charts/catalog/{identifier}",
                headers={"Origin": "http://localhost:7272"},
                form={"name": "Valid", "description": "Valid", "country": "NL", **change},
            )
            assert response.status_code == 400
            assert store.catalog()[0]["name"] == "Example"

    asyncio.run(check())


def test_bad_logos_and_import_previews_block_destructive_changes(monkeypatch, tmp_path):
    monkeypatch.setenv("HITRADAR_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(Auth, "account_for_token", lambda *_: {"id": "owner", "owner": True})

    async def check():
        instance = app.create_app()
        async with instance.test_app():
            jobs = instance.extensions["import_jobs"]
            store = jobs.charts
            store.save("Example", 2026, 0, ROWS)
            identifier = store.catalog()[0]["id"]
            headers = {"Origin": "http://localhost:7272"}
            url = f"/api/charts/catalog/{identifier}"
            client = instance.test_client()
            oversized_confirmation = await client.post(
                url + "/delete",
                headers=headers,
                json={"name": "x" * 8192},
            )
            assert oversized_confirmation.status_code == 413
            oversized_metadata = await client.post(
                url,
                headers=headers,
                form={"name": "New", "description": "x" * (AVATAR_LIMIT + 16 * 1024)},
            )
            assert oversized_metadata.status_code == 413
            for raw, status in ((b"<svg/>", 400), (b"x" * (AVATAR_LIMIT + 1), 413)):
                response = await client.post(
                    url,
                    headers=headers,
                    form={"name": "New", "country": "NL"},
                    files={
                        "logo": FileStorage(
                            stream=io.BytesIO(raw),
                            filename="logo.png",
                        )
                    },
                )
                assert response.status_code == status
                assert store.catalog()[0]["name"] == "Example"
            job = jobs.create("owner", "upload")
            item = jobs.stage(
                "owner",
                job,
                "Example-2026.csv",
                {"chart": "Example", "year": "2026", "week": ""},
                b"Position,Artist,Title\n1,Example,Track\n",
            )
            confirm = {"confirmed": True, "name": "Example", "editions": 1}
            response = await client.post(url + "/delete", headers=headers, json=confirm)
            assert response.status_code == 409
            assert (await response.get_json())["error"] == "chart_import_busy"
            with closing(store.connect()) as db, db:
                db.execute("UPDATE import_jobs SET state = 'completed' WHERE id = ?", (job,))
                db.execute("UPDATE import_items SET state = 'review' WHERE id = ?", (item,))
            assert (await client.post(url + "/delete", headers=headers, json=confirm)).status_code == 409
            jobs.change("owner", job, "delete")
            assert (await client.post(url + "/delete", headers=headers, json=confirm)).status_code == 200

    asyncio.run(check())
