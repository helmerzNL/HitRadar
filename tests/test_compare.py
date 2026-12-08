import asyncio
import json
import shutil
import subprocess
from html import unescape
from pathlib import Path

import pytest

import app
from auth import Auth
from charts import Charts


def rows(*titles):
    return [
        {"position": index, "artist": "Artist " + title, "title": title}
        for index, title in enumerate(titles, 1)
    ]


def test_compare_follows_records_across_editions_including_outside_the_range(tmp_path):
    store = Charts(tmp_path / "charts.sqlite3")
    store.initialize()
    first = store.save("Top", 1990, 0, rows("A", "B", "C", "D"))
    second = store.save("Top", 1991, 0, rows("C", "A", "E", "F", "B"))
    third = store.save("Other", 1992, 0, rows("B", "Z"))
    result = store.compare([first, second, third], 1, 2)
    assert [edition["id"] for edition in result["editions"]] == [first, second, third]
    assert result["editions"][0]["entries"] == 4
    assert [row["title"] for row in result["editions"][1]["rows"]] == ["C", "A"]
    assert result["editions"][0]["rows"][0]["artists"] == ["Artist A"]
    by_title = {
        row["title"]: result["positions"][row["track_id"]]
        for edition in result["editions"]
        for row in edition["rows"]
    }
    assert by_title["A"] == {first: 1, second: 2}
    assert by_title["B"] == {first: 2, second: 5, third: 1}
    assert by_title["C"] == {first: 3, second: 1}
    assert set(by_title) == {"A", "B", "C", "Z"}
    assert store.compare([first, "0" * 32], 1, 10) is None
    assert store.compare([first, second], 99, 10)["editions"][0]["rows"] == []


def test_compare_api_validates_input_and_requires_an_account(monkeypatch, tmp_path):
    monkeypatch.setenv("HITRADAR_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(
        Auth,
        "account_for_token",
        lambda _, token: (
            {"id": token, "name": token, "avatar": False, "owner": False} if token == "member" else None
        ),
    )

    async def check():
        async with app.create_app().test_app() as instance:
            store = instance.app.extensions["import_jobs"].charts
            one = store.save("Top", 1990, 0, rows("A", "B"))
            two = store.save("Top", 1991, 0, rows("B", "A"))
            three = store.save("Top", 1992, 0, rows("B"))
            many = [store.save("Many", 1950 + number, 0, rows("A")) for number in range(31)]
            client = instance.app.test_client(use_cookies=False)
            member = {"Cookie": "hitradar-local=member"}

            def query(*ids, **extra):
                return "/api/charts/compare?" + "&".join(
                    [f"edition={i}" for i in ids] + [f"{k}={v}" for k, v in extra.items()]
                )

            assert (await client.get(query(one, two))).status_code == 401
            response = await client.get(query(one, two, three, limit=1), headers=member)
            assert response.status_code == 200
            assert response.headers["Cache-Control"] == "no-store"
            data = await response.get_json()
            assert [len(edition["rows"]) for edition in data["editions"]] == [1, 1, 1]
            for bad in (
                query(one),
                query(*many),
                query(one, one),
                query(one, "nothex"),
                query(one, two, start=0),
                query(one, two, limit=0),
                query(one, two, limit=201),
                query(one, two, start="x"),
            ):
                assert (await client.get(bad, headers=member)).status_code == 400, bad
            thirty = await client.get(query(*many[:30], limit=1), headers=member)
            assert thirty.status_code == 200
            assert len((await thirty.get_json())["editions"]) == 30
            assert (await client.get(query(one, "0" * 32), headers=member)).status_code == 404
            assert (await client.get(query(one, two), headers={})).status_code == 401

    asyncio.run(check())


def test_compare_page_is_localized_in_every_language(monkeypatch, tmp_path):
    monkeypatch.setenv("HITRADAR_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(
        Auth,
        "account_for_token",
        lambda _, token: (
            {"id": token, "name": token, "avatar": False, "owner": False} if token == "member" else None
        ),
    )

    async def check():
        async with app.create_app().test_app() as instance:
            client = instance.app.test_client(use_cookies=False)
            member = {"Cookie": "hitradar-local=member"}
            assert 'id="compare-form"' not in await (await client.get("/compare")).get_data(as_text=True)
            for locale, copy in app.CHART_MESSAGES.items():
                response = await client.get("/compare?lang=" + locale, headers=member)
                html = await response.get_data(as_text=True)
                assert response.status_code == 200
                assert response.headers["Cache-Control"] == "no-store"
                assert f'<h1 id="chart-compare-title">{copy["compare"]}</h1>' in html
                assert 'src="/static/compare.js' in html and 'aria-current="page"' in html
                assert 'id="compare-slots"' in html and "{{" not in html

    asyncio.run(check())


@pytest.mark.parametrize("key", ["compare", "compare_help", "compare_slot", "compare_range", "compare_to"])
def test_compare_texts_exist_in_all_languages(key):
    assert all(key in copy and copy[key] for copy in app.CHART_MESSAGES.values())


@pytest.mark.skipif(not shutil.which("node"), reason="Node.js is needed to exercise the comparison export")
def test_comparison_export_picks_paper_and_draws_lines_with_the_chosen_colours():
    source = Path("static/compare_export.js").read_text(encoding="utf-8")
    harness = r"""
const vm = require("node:vm");
const assert = require("node:assert/strict");
const window = {};
vm.runInNewContext(SOURCE, { window, TextEncoder, Blob, URL, Image: class {}, document: {} });
const { svg, pdf, paper, clip } = window.CompareExport;
const measure = (value, size) => String(value).length * size * 0.5;
const rows = (...ids) => ids.map((id, index) => ({ position: index + 1, track_id: id, title: "T" + id, artist: "A" }));
const colours = { big_up: "#00ff00", small_up: "#0000ff", big_down: "#ff0000", small_down: "#ffff00" };
const legend = [["up-big", "Big up"], ["same", "Same"]];
const model = (count, size, extra = {}) => ({
  title: "Compare", subtitle: "x", brand: "HitRadar", start: 1, limit: size, colours, threshold: 3, legend,
  range: "1-" + size, positions: {},
  columns: Array.from({ length: count }, (_, i) => ({ id: "e" + i, chart: "Chart " + i, label: "L" + i,
    rows: rows(...Array.from({ length: size }, (_, k) => "t" + ((k + i * 2) % size))) })),
  ...extra,
});
assert.deepEqual([paper(3, 25).name, paper(3, 25).orientation], ["A3", "landscape"]);
assert.deepEqual([paper(3, 50).name, paper(3, 50).orientation], ["A3", "portrait"]);
assert.deepEqual([paper(8, 40).name, paper(8, 40).orientation], ["A2", "landscape"]);
const huge = paper(30, 200);
assert.equal(huge.name, "A2");
assert.ok(huge.scale < 0.5 && huge.scale > 0);
assert.equal(clip("abcdefghij", 30, 10, 400, measure), "abcde…".slice(0, 5) + "…");
assert.equal(clip("abc", 30, 10, 400, measure), "abc");

const positions = {
  a: { e0: 1, e1: 5 }, b: { e0: 2, e1: 3 }, c: { e0: 3, e1: 2 }, d: { e0: 4, e1: 8 },
  x: { e0: 5, e1: 1 }, w: { e0: 9, e1: 4 },
};
const two = {
  ...model(2, 5), positions,
  columns: [
    { id: "e0", chart: "One", label: "1990", rows: rows("a", "b", "c", "d", "x") },
    { id: "e1", chart: "Two", label: "1991", rows: rows("x", "c", "b", "w", "a") },
  ],
};
const made = svg(two, measure);
assert.equal(made.sheet.name, "A3");
assert.match(made.text, /^<svg [^>]*width="420mm" height="297mm"/);
const pathsWith = (needle) => (made.text.match(/<path d="M[^>]*>/g) || []).filter((path) => path.includes(needle));
assert.equal(pathsWith('stroke="#00ff00"').length, 2, "x rose four places (plus the legend sample)");
assert.equal(pathsWith('stroke="#ff0000"').length, 1, "a fell four places");
assert.equal(pathsWith('stroke="#0000ff"').length, 1, "c rose one place");
assert.equal(pathsWith('stroke="#ffff00"').length, 1, "b fell one place");
assert.equal(pathsWith("stroke-dasharray=\"2 3\"").length, 2, "d and w sit outside the shown range of the other edition");
const loud = svg({ ...two, threshold: 1 }, measure).text;
assert.ok(loud.includes('stroke="#ff0000"') && loud.includes('stroke="#ffff00"') === false);
assert.ok(!/<script|onload/i.test(svg({ ...two, title: "<script>alert(1)</script>" }, measure).text.replace(/&lt;script&gt;/g, "")));
assert.ok(svg({ ...two, title: "<b>&" }, measure).text.includes("&lt;b&gt;&amp;"));

const bytes = pdf({ data: new Uint8Array([1, 2, 3]), width: 10, height: 10 }, { width: 1123, height: 1587 }, "Titel é").arrayBuffer();
bytes.then((buffer) => {
  const text = Buffer.from(buffer).toString("latin1");
  assert.ok(text.startsWith("%PDF-1.4"));
  assert.match(text, /\/MediaBox \[0 0 842\.25 1190\.25\]/);
  assert.ok(text.trimEnd().endsWith("%%EOF"));
  assert.match(text, /xref\n0 7\n/);
});
"""
    subprocess.run(["node", "-e", "const SOURCE=" + json.dumps(source) + ";" + harness], check=True)


def test_comparison_page_offers_both_exports_in_every_language(monkeypatch, tmp_path):
    monkeypatch.setenv("HITRADAR_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(
        Auth,
        "account_for_token",
        lambda _, token: (
            {"id": token, "name": token, "avatar": False, "owner": False} if token == "member" else None
        ),
    )

    async def check():
        async with app.create_app().test_app() as instance:
            client = instance.app.test_client(use_cookies=False)
            member = {"Cookie": "hitradar-local=member"}
            for locale, copy in app.CHART_MESSAGES.items():
                html = await (await client.get("/compare?lang=" + locale, headers=member)).get_data(
                    as_text=True
                )
                assert 'id="compare-export-svg"' in html and 'id="compare-export-pdf"' in html
                assert 'src="/static/compare_export.js' in html
                assert f'data-compare-export-failed="{copy["compare_export_failed"]}"' in unescape(html)

    asyncio.run(check())


def test_back_link_keeps_a_fallback_and_a_translated_label_for_returning(monkeypatch, tmp_path):
    monkeypatch.setenv("HITRADAR_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(
        Auth,
        "account_for_token",
        lambda _, token: (
            {"id": token, "name": token, "avatar": False, "owner": False} if token == "member" else None
        ),
    )

    async def check():
        async with app.create_app().test_app() as instance:
            store = instance.app.extensions["import_jobs"].charts
            edition = store.save("Top", 1990, 0, rows("A"))
            track_id = store.entries(edition, "", 0)["rows"][0]["track_id"]
            client = instance.app.test_client(use_cookies=False)
            member = {"Cookie": "hitradar-local=member"}
            pages = ("/track?id=" + track_id, "/artist?name=Artist%20A")
            for locale, copy in app.CHART_MESSAGES.items():
                for page in pages:
                    html = unescape(
                        await (await client.get(f"{page}&lang={locale}", headers=member)).get_data(
                            as_text=True
                        )
                    )
                    assert f'href="/?lang={locale}" data-previous="{copy["back_previous"]}"' in html
                    assert f"<span>{copy['back']}</span>" in html

    asyncio.run(check())


def test_compare_search_finds_artist_or_title_positions(tmp_path):
    store = Charts(tmp_path / "charts.sqlite3")
    store.initialize()
    edition = store.save(
        "Top",
        1990,
        0,
        [
            {"position": 1, "artist": "Abba", "title": "Waterloo"},
            {"position": 2, "artist": "Queen", "title": "Bohemian Rhapsody"},
            {"position": 3, "artist": "Abba", "title": "Fernando"},
        ],
    )
    assert store.compare_search(edition, "abba") == {"positions": [1, 3], "more": False}
    assert store.compare_search(edition, "Rhapsody")["positions"] == [2]
    assert store.compare_search(edition, "abba", limit=1) == {"positions": [1], "more": True}
    assert store.compare_search(edition, "nobody")["positions"] == []
    assert store.compare_search(edition, "   ")["positions"] == []


def test_compare_search_api_validates_input(monkeypatch, tmp_path):
    monkeypatch.setenv("HITRADAR_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(
        Auth,
        "account_for_token",
        lambda _, token: (
            {"id": token, "name": token, "avatar": False, "owner": False} if token == "member" else None
        ),
    )

    async def check():
        async with app.create_app().test_app() as instance:
            store = instance.app.extensions["import_jobs"].charts
            one = store.save("Top", 1990, 0, rows("A", "B"))
            client = instance.app.test_client(use_cookies=False)
            member = {"Cookie": "hitradar-local=member"}
            url = f"/api/charts/compare/search?edition={one}&q="
            assert (await client.get(url + "A")).status_code == 401
            response = await client.get(url + "Artist%20B", headers=member)
            assert response.status_code == 200
            assert (await response.get_json())["positions"] == [2]
            for bad in (
                url,
                url + "x" * 101,
                "/api/charts/compare/search?q=a",
                "/api/charts/compare/search?edition=zz&q=a",
            ):
                assert (await client.get(bad, headers=member)).status_code == 400, bad

    asyncio.run(check())
