import asyncio
import csv
import io
import json
from datetime import date, timedelta

import pytest
import requests
from werkzeug.datastructures import FileStorage

import app
from auth import Auth
from charts import ImportProblem, edition_fields, parse_file
from sources import ARCHIVE_LIMIT, BILLBOARD_ARCHIVE, NPO, TOP40, Sources, billboard_archive


def npo_catalog():
    data = {
        "props": {
            "pageProps": {
                "contentItems": [
                    {"payload": {"slug": "other"}},
                    {
                        "payload": {
                            "slug": "top-2000",
                            "allCmsChartEditions": [
                                {"chartDate": f"{year}-12-25 00:00:00", "slug": f"top-2000-van-{year}-12-25"}
                                for year in (1999, 2024)
                            ],
                        }
                    },
                ]
            }
        }
    }
    return f'<html><script id="__NEXT_DATA__" type="application/json">{json.dumps(data)}</script></html>'.encode()


def npo_edition(year=1999):
    return {
        "slug": f"top-2000-van-{year}-12-25",
        "chartDate": f"{year}-12-25 00:00:00",
        "positions": [
            {
                "position": {"current": rank},
                "track": {"artist": "\ufeffExample Artist", "title": f"\ufeffSong\u00a0{rank}"},
            }
            for rank in range(1, 2001)
        ],
    }


def weekly_page(year=2022, week=53, count=40):
    rows = "".join(
        f'<div class="top40-list__item"><div class="top40-list__item__info__position">'
        f"<div><span>{rank}</span></div><svg><title>Icon</title></svg></div>"
        f'<a class="top40-list__item__title"><h2 class="top40-list__item__title">Song &amp; {rank}</h2></a>'
        '<a class="top40-list__item__credit"><p class="top40-list__item__credit">'
        "Example / Example feat. Guest</p></a></div>"
        for rank in range(1, count + 1)
    )
    return (
        f"<html><head><title>Top 40-lijst van week {week}, {year}</title></head><body>{rows}"
        '<div class="top40-list__item"><div class="top40-list__item__info__position">-</div>'
        '<h2 class="top40-list__item__title">Departed</h2><p class="top40-list__item__credit">Artist</p></div>'
        "</body></html>"
    ).encode()


def billboard_csv(dates, *, broken=None, large=False):
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer)
    writer.writerow(("chart_week", "current_week", "title", "performer", "last_week"))
    for chart_date in dates:
        for rank in range(1, 101):
            writer.writerow(
                (
                    chart_date,
                    1 if broken == chart_date and rank == 100 else rank,
                    "T" * 290 if large else f'Song {rank}, "live"',
                    "A" * 290 if large else "Artist Featuring Guest",
                    "NA",
                )
            )
    return ("\ufeff" + buffer.getvalue()).encode("utf-8")


def test_billboard_archive_above_upload_limit_splits_unsorted_dates_and_caches(monkeypatch):
    dates = [(date(2021, 1, 2) + timedelta(weeks=n)).isoformat() for n in range(75)]
    content = billboard_csv(reversed(dates), large=True)
    assert 4 * 1024 * 1024 < len(content) < ARCHIVE_LIMIT
    downloads = []

    def download(_, url):
        downloads.append(url)
        assert url == BILLBOARD_ARCHIVE
        return content

    monkeypatch.setattr(Sources, "download", download)
    sources = Sources("test")
    assert sources.catalog("billboard") == {"chart": "Billboard Hot 100", "dates": dates}
    items = sources.billboard_items(dates[0], dates[-1])
    assert len(items) == 75
    assert (items[0]["year"], items[0]["week"], items[0]["chart_date"]) == ("2020", "53", "2021-01-02")
    for item in items:
        assert len(item["content"]) < 4 * 1024 * 1024
        assert [row["position"] for row in parse_file("edition.csv", item["content"])] == list(range(1, 101))
    assert downloads == [BILLBOARD_ARCHIVE]


def test_billboard_preserves_credits_and_marks_only_invalid_editions():
    dates = ["2021-01-02", "2021-01-09", "2021-01-16"]
    editions = billboard_archive(billboard_csv(dates, broken=dates[1]))
    assert editions[dates[1]] == {"source_error": "source_layout"}
    assert list(editions) == dates
    row = parse_file("edition.csv", editions[dates[0]]["content"])[0]
    assert row == {"position": 1, "artist": "Artist Featuring Guest", "title": 'Song 1, "live"'}
    incomplete = billboard_csv([dates[0]]).splitlines(keepends=True)
    assert billboard_archive(b"".join(incomplete[:-1]))[dates[0]] == {"source_error": "source_layout"}


@pytest.mark.parametrize(
    "content",
    [
        b"date,rank,song,artist\n2021-01-02,1,Song,Artist\n",
        b"chart_week,current_week,title,performer\n2021-02-30,1,Song,Artist\n",
        b"chart_week,current_week,title,performer\n",
        billboard_csv(["2021-01-02", "2021-01-03"]),
    ],
)
def test_billboard_rejects_unknown_layout_invalid_dates_and_week_collisions(content):
    with pytest.raises(ImportProblem, match="source_layout"):
        billboard_archive(content)


@pytest.mark.parametrize(
    "start,end",
    [
        (None, "2021-01-09"),
        (1, "2021-01-09"),
        ("2021-1-2", "2021-01-09"),
        ("2021-02-30", "2021-03-01"),
        ("2021-01-09", "2021-01-02"),
        ("2020-12-31", "2021-01-09"),
        ("2021-01-02", "2021-01-10"),
        ("2021-01-03", "2021-01-08"),
    ],
)
def test_billboard_rejects_invalid_or_empty_selections(monkeypatch, start, end):
    monkeypatch.setattr(Sources, "download", lambda *_: billboard_csv(["2021-01-02", "2021-01-09"]))
    with pytest.raises(ImportProblem, match="edition"):
        Sources("test").billboard_items(start, end)


@pytest.mark.parametrize("archive", [False, True])
@pytest.mark.parametrize("excess", [0, 1])
def test_archive_download_limit_is_exact_and_does_not_raise_ordinary_limit(monkeypatch, archive, excess):
    limit = ARCHIVE_LIMIT if archive else 4 * 1024 * 1024
    response = requests.Response()
    response.status_code = 200
    response.raw = io.BytesIO(b"x" * (limit + excess))

    def get(url, **options):
        assert options["allow_redirects"] is False
        assert options["timeout"] == (5, 20) and options["stream"] is True
        return response

    monkeypatch.setattr(requests, "get", get)
    url = BILLBOARD_ARCHIVE if archive else f"{NPO}/top2000"
    if excess:
        with pytest.raises(ImportProblem, match="source_archive_size" if archive else "source_layout"):
            Sources("test").download(url)
    else:
        assert len(Sources("test").download(url)) == limit


def test_sources_discover_archives_normalize_and_reuse_catalog(monkeypatch):
    urls = []

    def download(_, url):
        urls.append(url)
        if url == f"{NPO}/top2000":
            return npo_catalog()
        if url == f"{TOP40}/top40":
            return weekly_page()
        if "/api/charts/" in url:
            return json.dumps(npo_edition()).encode()
        return weekly_page()

    monkeypatch.setattr(Sources, "download", download)
    sources = Sources("test")
    assert sources.catalog("top2000")["years"] == [1999, 2024]
    annual = sources.fetch("top2000", 1999, 0)
    assert annual["count"] == 2000 and len(annual["rows"]) == 20
    assert annual["rows"][0]["title"] == "Song 1"
    assert len(parse_file("source.csv", annual["content"].encode())) == 2000
    assert urls.count(f"{NPO}/top2000") == 1
    weekly = sources.fetch("top40", 2022, 53)
    assert weekly["count"] == 40
    assert weekly["rows"][0] == {"position": 1, "artist": "Example feat. Guest", "title": "Song & 1"}
    assert urls[-1] == f"{TOP40}/top40/2022/week-53"
    assert edition_fields({"chart": "Top 40", "year": "2022", "week": "53"}) == ("Top 40", 2022, 53)
    with pytest.raises(ImportProblem, match="edition"):
        edition_fields({"chart": "Other", "year": "2022", "week": "53"})


@pytest.mark.parametrize("year", [1964, 9999])
def test_top40_rejects_unbounded_publisher_catalog(monkeypatch, year):
    monkeypatch.setattr(Sources, "download", lambda *_: weekly_page(year=year))
    with pytest.raises(ImportProblem, match="source_layout"):
        Sources("test").catalog("top40")


@pytest.mark.parametrize("problem", ["wrong_year", "incomplete", "duplicate", "null_artist"])
def test_npo_refuses_mismatched_or_invalid_complete_editions(monkeypatch, problem):
    data = npo_edition()
    if problem == "wrong_year":
        data["chartDate"] = "2024-12-25 00:00:00"
    elif problem == "incomplete":
        data["positions"].pop()
    elif problem == "duplicate":
        data["positions"][-1]["position"]["current"] = 1
    else:
        data["positions"][0]["track"]["artist"] = None
    monkeypatch.setattr(
        Sources,
        "download",
        lambda _, url: npo_catalog() if url.endswith("/top2000") else json.dumps(data).encode(),
    )
    with pytest.raises(ImportProblem, match="source_layout"):
        Sources("test").fetch("top2000", 1999, 0)


@pytest.mark.parametrize(
    "year,week,count,code", [(2022, 52, 40, "source_missing"), (2022, 53, 39, "source_layout")]
)
def test_top40_refuses_wrong_week_and_partial_pages(monkeypatch, year, week, count, code):
    monkeypatch.setattr(
        Sources,
        "download",
        lambda _, url: weekly_page() if url.endswith("/top40") else weekly_page(year, week, count),
    )
    with pytest.raises(ImportProblem, match=code):
        Sources("test").fetch("top40", 2022, 53)


@pytest.mark.parametrize(
    "status,code", [(404, "source_missing"), (302, "source_unavailable"), (503, "source_unavailable")]
)
def test_source_http_failures_are_explicit_and_redirects_disabled(monkeypatch, status, code):
    response = requests.Response()
    response.status_code = status
    response.raw = io.BytesIO(b"")

    def get(url, **options):
        assert options["allow_redirects"] is False
        assert options["timeout"] == (5, 20) and options["stream"] is True
        return response

    monkeypatch.setattr(requests, "get", get)
    with pytest.raises(ImportProblem, match=code):
        Sources("test").catalog("top2000")


def test_download_rejects_oversized_body_and_timeout(monkeypatch):
    response = requests.Response()
    response.status_code = 200
    response.raw = io.BytesIO(b"x" * (4 * 1024 * 1024 + 1))
    monkeypatch.setattr(requests, "get", lambda *args, **kwargs: response)
    with pytest.raises(ImportProblem, match="source_layout"):
        Sources("test").download(f"{NPO}/top2000")

    def timeout(*args, **kwargs):
        raise requests.Timeout("provider timed out")

    monkeypatch.setattr(requests, "get", timeout)
    with pytest.raises(ImportProblem, match="source_unavailable"):
        Sources("test").catalog("top2000")


def test_source_preview_requires_owner_and_save_uses_exact_download(monkeypatch, tmp_path):
    monkeypatch.setenv("HITRADAR_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(
        Auth,
        "account_for_token",
        lambda _, token: {"id": token, "owner": token == "owner"} if token in {"owner", "member"} else None,
    )
    downloads = []

    def download(_, url):
        downloads.append(url)
        if url == f"{TOP40}/top40":
            return weekly_page()
        if "week-52" in url:
            raise ImportProblem("source_missing")
        return weekly_page()

    monkeypatch.setattr(Sources, "download", download)

    async def check():
        instance = app.create_app()
        async with instance.test_app():
            client = instance.test_client(use_cookies=False)
            path = "/api/charts/sources/top40"
            owner = {"Origin": "http://localhost:7272", "Cookie": "hitradar-local=owner"}
            assert (await client.get(path)).status_code == 401
            assert (await client.get(path, headers={"Cookie": "hitradar-local=member"})).status_code == 403
            assert (
                await client.post(
                    path, headers={"Cookie": "hitradar-local=owner"}, form={"year": "2022", "week": "53"}
                )
            ).status_code == 403
            assert (
                await client.post(path, headers=owner, form={"year": "2022", "week": "0"})
            ).status_code == 400
            fetched = await client.post(path, headers=owner, form={"year": "2022", "week": "53"})
            assert fetched.status_code == 200
            data = await fetched.get_json()
            assert await (await client.get("/api/charts", headers=owner)).get_json() == []
            missing = await client.post(path, headers=owner, form={"year": "2022", "week": "52"})
            assert (await missing.get_json())["error"] == "source_missing"

            def upload():
                return {
                    "form": {name: str(data[name]) for name in ("chart", "year", "week")},
                    "files": {
                        "file": FileStorage(
                            stream=io.BytesIO(data["content"].encode()), filename="source.csv"
                        )
                    },
                }

            before = len(downloads)
            saved = await client.post("/api/charts/import/save", headers=owner, **upload())
            assert saved.status_code == 200
            edition = (await saved.get_json())["edition"]
            again = await client.post("/api/charts/import/save", headers=owner, **upload())
            assert (await again.get_json())["edition"] == edition
            assert len(downloads) == before
            entries = await (await client.get(f"/api/charts/{edition}/entries", headers=owner)).get_json()
            assert len(entries["rows"]) == 40
            assert entries["rows"][0]["artist"] == data["rows"][0]["artist"]
            assert len(await (await client.get("/api/charts", headers=owner)).get_json()) == 1

    asyncio.run(check())


def test_source_auto_import_continues_after_missing_and_partial_weeks(monkeypatch, tmp_path):
    monkeypatch.setenv("HITRADAR_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(Auth, "account_for_token", lambda _, token: {"id": "owner", "owner": True})

    def download(_, url):
        if url == f"{TOP40}/top40":
            return weekly_page(2025, 52)
        week = int(url.rsplit("-", 1)[1])
        if week == 3:
            raise ImportProblem("source_missing")
        return weekly_page(2025, week, 39 if week == 4 else 40)

    monkeypatch.setattr(Sources, "download", download)

    async def check():
        instance = app.create_app()
        async with instance.test_app():
            client = instance.test_client(use_cookies=False)
            path = "/api/charts/sources/top40"
            owner = {"Origin": "http://localhost:7272", "Cookie": "hitradar-local=owner"}
            results = []
            for week in range(1, 53):
                response = await client.post(
                    path, headers=owner, form={"year": "2025", "week": str(week), "mode": "auto"}
                )
                results.append(await response.get_json())
            assert results[2]["error"] == "source_missing"
            assert results[3]["error"] == "source_layout"
            assert sum(row.get("state") == "saved" for row in results) == 50
            editions = await (await client.get("/api/charts", headers=owner)).get_json()
            assert len(editions) == 50
            again = await client.post(path, headers=owner, form={"year": "2025", "week": "1", "mode": "auto"})
            data = await again.get_json()
            assert data == {"state": "skipped", "count": 0}
            assert len(await (await client.get("/api/charts", headers=owner)).get_json()) == 50

    asyncio.run(check())
