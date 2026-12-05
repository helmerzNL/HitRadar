import asyncio
import io
import json
import threading
import time
from contextlib import closing

import pytest
from quart.testing.app import LifespanError
from test_sources import billboard_csv
from werkzeug.datastructures import FileStorage

import app
from artists import Lookup
from auth import Auth
from charts import FILE_LIMIT, Charts, ImportProblem
from import_jobs import ITEM_LIMIT, JOB_LIMIT, PAGE_SIZE, RETENTION, ImportJobs
from sources import Sources

OWNER = {"Origin": "http://localhost:7272", "Cookie": "hitradar-local=owner"}
OTHER = {**OWNER, "Cookie": "hitradar-local=other"}


def test_import_worker_backfills_existing_and_new_tracks_without_browser(configured, monkeypatch):
    monkeypatch.setenv("HITRADAR_ARTIST_LOOKUP", "true")
    charts = Charts(configured / "charts.sqlite3")
    charts.initialize()
    charts.save("Legacy", 2024, 0, [{"position": 1, "artist": "Queen", "title": "Bohemian Rhapsody"}])
    done = threading.Event()
    processed = []
    original = Lookup.backfill_one

    def metadata(self, artist, title):
        return {
            "status": "ok",
            "release_date": "1975",
            "genres": ["rock"],
            "recording_mbid": "b1a9c0e9-d987-4042-ae91-78d6a3267d69",
        }

    def backfill(self):
        result = original(self)
        if result:
            processed.append(result)
            if len(processed) == 2:
                done.set()
        return result

    monkeypatch.setattr(Lookup, "track_metadata", metadata)
    monkeypatch.setattr(Lookup, "backfill_one", backfill)

    async def check():
        application = app.create_app()
        async with application.test_app():
            jobs = application.extensions["import_jobs"]
            identifier = jobs.create("owner", "upload")
            jobs.stage(
                "owner",
                identifier,
                "tracks.csv",
                {"chart": "Top 40", "year": "2025", "week": "1"},
                (
                    "position,artist,title\n" + "".join(f"{n},Queen,Radio Ga Ga\n" for n in range(1, 41))
                ).encode(),
            )
            jobs.change("owner", identifier, "start")
            assert await asyncio.to_thread(done.wait, 10)
            assert jobs.list("owner", identifier)[0]["items"][0]["state"] == "saved"
            tracks = charts.artist_tracks("Queen")
            assert len(tracks) == 2
            assert all(track["release_date"] == "1975" and track["genres"] == ["rock"] for track in tracks)
        restarted = app.create_app()
        async with restarted.test_app():
            assert not await asyncio.to_thread(restarted.extensions["import_jobs"].lookup.backfill_one)

    asyncio.run(check())


@pytest.fixture
def configured(monkeypatch, tmp_path):
    monkeypatch.setenv("HITRADAR_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(
        Sources,
        "catalog",
        lambda _, source: {
            "years": list(range(1965 if source == "top40" else 1999, 2026)),
            "latest_week": 52,
        },
    )
    monkeypatch.setattr(
        Auth,
        "account_for_token",
        lambda _, token: (
            {"id": token, "owner": token != "member"} if token in {"owner", "other", "member"} else None
        ),
    )
    return tmp_path


def csv(count=40, title="Song"):
    return (
        "Position,Artist,Title\n" + "".join(f"{n},Artist,{title} {n}\n" for n in range(1, count + 1))
    ).encode()


def upload(week="1", content=None, chart="Top 40", filename="edition.csv", year="2025"):
    return {
        "form": {"chart": chart, "year": year, "week": week},
        "files": {
            "file": FileStorage(stream=io.BytesIO(csv() if content is None else content), filename=filename)
        },
    }


def selection(first=1, last=2, preview=False):
    return {
        "kind": "source",
        "source": "top40",
        "year_from": 2025,
        "year_to": 2025,
        "week_from": first,
        "week_to": last,
        "preview_only": preview,
    }


def source_data(year, week):
    return {
        "chart": "Top 40",
        "year": year,
        "week": week,
        "content": csv().decode(),
        "url": f"https://www.top40.nl/top40/{year}/week-{week}",
    }


def finished_after(monkeypatch, total):
    done = threading.Event()
    original = ImportJobs.finish
    receipts = []

    def finish(self, item, result):
        original(self, item, result)
        receipts.append(result["state"])
        if len(receipts) == total:
            done.set()

    monkeypatch.setattr(ImportJobs, "finish", finish)
    return done, receipts


@pytest.mark.parametrize("preview_only", [False, True])
def test_billboard_snapshot_survives_restart_and_review_preserves_chart_date(
    monkeypatch, tmp_path, preview_only
):
    monkeypatch.setenv("HITRADAR_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(
        Auth,
        "account_for_token",
        lambda _, token: {"id": token, "owner": token == "owner"} if token else None,
    )
    dates = ["2021-01-02", "2021-01-09", "2021-01-16"]
    downloads = []

    def download(_, url):
        downloads.append(url)
        return billboard_csv(dates, broken=dates[-1])

    monkeypatch.setattr(Sources, "download", download)
    original_next = ImportJobs.next_item
    monkeypatch.setattr(ImportJobs, "next_item", lambda _: None)
    done, receipts = finished_after(monkeypatch, 3)

    async def check():
        first = app.create_app()
        async with first.test_app():
            client = first.test_client(use_cookies=False)
            path = "/api/charts/sources/billboard"
            assert (await client.get(path)).status_code == 401
            assert (
                await client.get(path, headers={**OWNER, "Cookie": "hitradar-local=member"})
            ).status_code == 403
            assert (await client.get(path, headers=OWNER)).status_code == 200
            payload = {
                "kind": "source",
                "source": "billboard",
                "date_from": dates[0],
                "date_to": dates[-1],
                "preview_only": preview_only,
            }
            assert (
                await client.post("/api/charts/jobs", headers={"Cookie": OWNER["Cookie"]}, json=payload)
            ).status_code == 403
            response = await client.post("/api/charts/jobs", headers=OWNER, json=payload)
            assert response.status_code == 201
            identifier = (await response.get_json())["id"]
            with closing(first.extensions["import_jobs"].charts.connect()) as db:
                assert (
                    db.execute("SELECT COUNT(*) FROM import_items WHERE content IS NOT NULL").fetchone()[0]
                    == 2
                )
        assert len(downloads) == 1

        def no_network(*_):
            pytest.fail("A staged Billboard job must not download the archive again")

        monkeypatch.setattr(Sources, "download", no_network)
        monkeypatch.setattr(ImportJobs, "next_item", original_next)
        second = app.create_app()
        async with second.test_app():
            assert await asyncio.to_thread(done.wait, 6)
            assert receipts == (
                ["review", "review", "failed"] if preview_only else ["saved", "saved", "failed"]
            )
            client = second.test_client(use_cookies=False)
            base = f"/api/charts/jobs/{identifier}"
            job = await (await client.get(base, headers=OWNER)).get_json()
            assert (job["state"], job["review"], job["failed"], job["saved"]) == (
                "completed",
                2 if preview_only else 0,
                1,
                0 if preview_only else 2,
            )
            assert job["items"][2]["error"] == "source_layout"
            for item in job["items"][:2] if preview_only else []:
                assert item["rows"][0]["chart_date"] == item["fields"]["chart_date"]
                saved = await client.post(
                    base + f"/items/{item['id']}/save",
                    headers=OWNER,
                    form={"chart": "Wrong chart", "year": "1999", "week": "1", "chart_date": "1999-01-01"},
                )
                assert saved.status_code == 200
            store = second.extensions["import_jobs"].charts
            assert {row["chart_date"] for row in store.editions()} == set(dates[:2])
            january = next(row for row in store.editions() if row["chart_date"] == dates[0])
            assert (january["year"], january["week"]) == (2020, 53)
            track = store.entries(january["id"], "", 0)["rows"][0]
            assert store.track_stats(track["track_id"])["appearances"][0]["chart_date"] == dates[0]
            assert store.artist_tracks("Guest")[0]["appearances"][0]["chart_date"] == dates[0]
            assert store.summary()["entries"] == 200
            with closing(store.connect()) as db:
                assert (
                    db.execute("SELECT COUNT(*) FROM import_items WHERE content IS NOT NULL").fetchone()[0]
                    == 0
                )

    asyncio.run(check())


def test_uploaded_batch_runs_without_browser_and_recovers_review(monkeypatch, configured):
    done, receipts = finished_after(monkeypatch, 5)

    async def check():
        instance = app.create_app()
        async with instance.test_app():
            client = instance.test_client(use_cookies=False)
            job = (
                await (
                    await client.post("/api/charts/jobs", headers=OWNER, json={"kind": "upload"})
                ).get_json()
            )["id"]
            base = f"/api/charts/jobs/{job}"
            for data in [
                upload(),
                upload(content=csv(title="Must not overwrite")),
                upload(week="2", content=csv(39)),
                upload(week="3", content=b"invalid"),
                upload(week="", chart="", year="", content=csv(1)),
            ]:
                assert (await client.post(base + "/files", headers=OWNER, **data)).status_code == 201
            # Staging is not processing or a promise about files still on the browser.
            await asyncio.sleep(1.1)
            assert instance.extensions["import_jobs"].charts.summary()["entries"] == 0
            assert (await client.post(base + "/start", headers=OWNER)).status_code == 200
            # No polling or browser requests drive this worker.
            assert await asyncio.to_thread(done.wait, 6)
            returning = instance.test_client(use_cookies=False)
            status = (await (await returning.get("/api/charts/jobs", headers=OWNER)).get_json())[0]
            assert status["state"] == "completed"
            assert (
                status["done"],
                status["saved"],
                status["skipped"],
                status["review"],
                status["failed"],
                status["entries"],
            ) == (
                5,
                1,
                1,
                2,
                1,
                40,
            )
            assert receipts == ["saved", "skipped", "review", "failed", "review"]
            review = status["items"][2]
            assert len(review["rows"]) == 20 and review["reason"] == "review_incomplete"
            store = instance.extensions["import_jobs"].charts
            edition = store.editions()[0]["id"]
            assert store.entries(edition, "", 0)["rows"][0]["title"] == "Song 1"
            assert len(await (await returning.get("/api/charts/jobs", headers=OTHER)).get_json()) == 0
            review_path = base + f"/items/{review['id']}/save"
            fields = review["fields"]
            assert (await returning.post(review_path, headers=OTHER, form=fields)).status_code == 404
            assert (await returning.post(review_path, headers=OWNER, form=fields)).status_code == 200
            uncertain = status["items"][4]
            assert uncertain["reason"] == "review_metadata" and uncertain["count"] == 1
            assert (
                await returning.post(
                    base + f"/items/{uncertain['id']}/save",
                    headers=OWNER,
                    form={"chart": "Custom", "year": "2025", "week": ""},
                )
            ).status_code == 200
            # Explicit manual reimport is still allowed.
            assert (
                await returning.post(
                    "/api/charts/import/save", headers=OWNER, **upload(content=csv(title="Changed"))
                )
            ).status_code == 200
            assert store.entries(edition, "", 0)["rows"][0]["title"] == "Changed 1"
            with closing(store.connect()) as db:
                assert (
                    db.execute("SELECT COUNT(*) FROM import_items WHERE content IS NOT NULL").fetchone()[0]
                    == 0
                )

    asyncio.run(check())


@pytest.mark.parametrize("years", [2, 40])
def test_one_start_processes_multiple_complete_years_with_bounded_status(monkeypatch, configured, years):
    total = years * 52
    done, receipts = finished_after(monkeypatch, total)
    entered, release = threading.Event(), threading.Event()
    fetched = []

    def fetch(_, source, year, week):
        fetched.append((year, week))
        if len(fetched) == 61:
            entered.set()
            assert release.wait(20)
        if (year, week) == (1966, 13):
            raise ImportProblem("source_missing")
        data = source_data(year, week)
        if (year, week) == (1966, 14):
            data["content"] = csv(39).decode()
        return data

    monkeypatch.setattr(Sources, "fetch", fetch)

    async def check():
        instance = app.create_app()
        async with instance.test_app():
            store = instance.extensions["import_jobs"].charts
            store.save("Top 40", 1965, 1, [{"position": 1, "artist": "Original", "title": "Keep"}])
            client = instance.test_client(use_cookies=False)
            response = await client.post(
                "/api/charts/jobs",
                headers=OWNER,
                json={**selection(1, 52), "year_from": 1965, "year_to": 1965 + years - 1},
            )
            assert response.status_code == 201
            identifier = (await response.get_json())["id"]
            assert await asyncio.to_thread(entered.wait, 20)
            status_response = await client.get("/api/charts/jobs", headers=OWNER)
            job = (await status_response.get_json())[0]
            assert (job["total"], job["done"], job["saved"], job["skipped"]) == (total, 61, 60, 1)
            assert len(job["items"]) == PAGE_SIZE and job["next"] == PAGE_SIZE
            assert job["current"] == "Top 40-1966-10.csv"
            assert len(await status_response.get_data()) < 16000
            path = f"/api/charts/jobs/{identifier}"
            assert (await client.get(path, headers=OTHER)).status_code == 404
            assert (await client.get(path)).status_code == 401
            assert (
                await client.get(path, headers={**OWNER, "Cookie": "hitradar-local=member"})
            ).status_code == 403
            assert (await client.get(path + "?offset=-1", headers=OWNER)).status_code == 400
            assert (await client.get(path + "?offset=1000000", headers=OWNER)).status_code == 400
            page = await (await client.get(path + "?offset=60", headers=OWNER)).get_json()
            assert page["offset"] == 60 and page["items"][1]["state"] == "running"
            release.set()
            # One request queued every year; no browser polling or per-year starts drive work.
            assert await asyncio.to_thread(done.wait, 180)
            job = await (await client.get(path, headers=OWNER)).get_json()
            assert job["state"] == "completed" and job["done"] == job["total"] == total
            assert (job["saved"], job["skipped"], job["review"], job["failed"]) == (total - 3, 1, 1, 1)
            assert job["entries"] == (total - 3) * 40 and len(job["items"]) == PAGE_SIZE
            assert len(fetched) == total - 1 and len(receipts) == total
            assert fetched == sorted(fetched)
            page = await (await client.get(path + "?offset=60", headers=OWNER)).get_json()
            missing, review = page["items"][4:6]
            assert missing["state"] == "failed" and missing["error"] == "source_missing"
            assert review["state"] == "review" and review["reason"] == "review_incomplete"
            assert len(review["rows"]) == 20
            # Paged-out uncertain content is still confirmable and counts update globally.
            assert (
                await client.post(
                    path + f"/items/{review['id']}/save",
                    headers=OWNER,
                    form=review["fields"],
                )
            ).status_code == 200
            job = await (await client.get(path, headers=OWNER)).get_json()
            assert (job["review"], job["saved"], job["entries"]) == (0, total - 2, (total - 3) * 40 + 39)
            with closing(store.connect()) as db:
                assert db.execute("SELECT COUNT(*) FROM import_jobs").fetchone()[0] == 1
                assert (
                    db.execute("SELECT COUNT(*) FROM import_items WHERE content IS NOT NULL").fetchone()[0]
                    == 0
                )

    try:
        asyncio.run(check())
    finally:
        release.set()


def test_source_archive_bounds_latest_week_and_independent_upload_limit(monkeypatch, configured):
    monkeypatch.setattr(ImportJobs, "next_item", lambda _: None)
    monkeypatch.setattr(
        Sources,
        "catalog",
        lambda _, source: {
            "years": list(range(1965, 2027)),
            "latest_week": 48,
        },
    )

    async def check():
        instance = app.create_app()
        async with instance.test_app():
            client = instance.test_client(use_cookies=False)
            path = "/api/charts/jobs"
            full = {**selection(1, 53), "year_from": 1965, "year_to": 2026}
            for invalid in [
                {"year_from": 1964},
                {"year_to": 2027},
                {"year_to": 9999},
                {"year_from": 2026, "year_to": 1965},
                {"week_from": 0},
                {"week_to": 54},
                {"week_from": 53, "week_to": 1},
                {"preview_only": 1},
                {"year_from": 2026, "week_from": 49},
            ]:
                response = await client.post(path, headers=OWNER, json={**full, **invalid})
                assert response.status_code == 400, invalid
            assert (await client.post(path, headers=OTHER, json=full)).status_code == 201
            job = (await (await client.get(path, headers=OTHER)).get_json())[0]
            expected = 61 * 53 + 48
            assert job["total"] == expected and job["done"] == 0 and len(job["items"]) == PAGE_SIZE
            last = await (
                await client.get(f"{path}/{job['id']}?offset={expected - 1}", headers=OTHER)
            ).get_json()
            assert last["items"][0]["fields"]["week"] == "48" and last["next"] is None
            assert (
                await client.post(f"{path}/{job['id']}/files", headers=OTHER, **upload())
            ).status_code == 409
            identifier = (await (await client.post(path, headers=OWNER, json={"kind": "upload"})).get_json())[
                "id"
            ]
            for _ in range(ITEM_LIMIT):
                assert (
                    await client.post(f"{path}/{identifier}/files", headers=OWNER, **upload())
                ).status_code == 201
            assert (
                await client.post(f"{path}/{identifier}/files", headers=OWNER, **upload())
            ).status_code == 409
            status = await (await client.get(f"{path}/{identifier}", headers=OWNER)).get_json()
            assert status["total"] == ITEM_LIMIT == 60 and len(status["items"]) == PAGE_SIZE

    asyncio.run(check())


def test_source_catalog_failure_does_not_create_partial_job(monkeypatch, configured):
    def unavailable(*_):
        raise ImportProblem("source_unavailable")

    monkeypatch.setattr(Sources, "catalog", unavailable)

    async def check():
        instance = app.create_app()
        async with instance.test_app():
            client = instance.test_client(use_cookies=False)
            response = await client.post("/api/charts/jobs", headers=OWNER, json=selection())
            assert (
                response.status_code == 502 and (await response.get_json())["error"] == "source_unavailable"
            )
            assert await (await client.get("/api/charts/jobs", headers=OWNER)).get_json() == []

    asyncio.run(check())


def test_large_legacy_job_recovers_without_reexpansion_or_losing_reviews(tmp_path):
    charts = Charts(tmp_path / "charts.sqlite3")
    charts.initialize()
    sources = Sources("test")
    sources.fetch = lambda source, year, week: source_data(year, week)
    jobs = ImportJobs(charts, sources, app.app.logger)
    jobs.initialize()
    fields = [
        {"source": "top40", "chart": "Top 40", "year": str(year), "week": str(week)}
        for year in (2024, 2025)
        for week in range(1, 53)
    ]
    job = jobs.create("owner", "source", fields)
    item = jobs.next_item()
    jobs.process(item)  # Atomic saved receipt, before finish.
    with closing(charts.connect()) as db, db:
        # Match the pre-upgrade tables: the new index has not been installed.
        db.execute("DROP INDEX import_item_states")
        review_id = db.execute("SELECT id FROM import_items WHERE ordinal = 70").fetchone()[0]
        db.execute(
            "UPDATE import_items SET state = 'review', content = ?, result = ? WHERE id = ?",
            (
                csv(),
                json.dumps({"state": "review", "count": 40, "rows": [], "reason": "review_requested"}),
                review_id,
            ),
        )
    pending = jobs.next_item()
    assert pending["ordinal"] == 1
    jobs.resources.close()
    recovered = ImportJobs(charts, sources, app.app.logger)
    recovered.initialize()
    try:
        page = recovered.list("owner", job, 60)[0]
        assert page["state"] == "queued" and page["total"] == 104 and page["done"] == 2
        assert page["saved"] == 1 and page["review"] == 1 and page["entries"] == 40
        assert page["items"][10]["id"] == review_id and page["items"][10]["state"] == "review"
        assert recovered.review("owner", job, review_id, "preview", fields[70])["count"] == 40
        item = recovered.next_item()
        assert item["id"] == pending["id"]
        recovered.finish(item, recovered.process(item))
        while (item := recovered.next_item()) is not None:
            recovered.finish(item, recovered.process(item))
        assert recovered.list("owner")[0]["done"] == 104
        assert recovered.list("owner")[0]["review"] == 1
    finally:
        recovered.resources.close()


def test_source_batch_skips_before_fetch_and_runs_without_polling(monkeypatch, configured):
    done, _ = finished_after(monkeypatch, 2)
    fetched = []

    def fetch(_, source, year, week):
        fetched.append((source, year, week))
        return source_data(year, week)

    monkeypatch.setattr(Sources, "fetch", fetch)

    async def check():
        instance = app.create_app()
        async with instance.test_app():
            store = instance.extensions["import_jobs"].charts
            store.save(" TOP   40 ", 2025, 1, [{"position": 1, "artist": "Original", "title": "Preserved"}])
            client = instance.test_client(use_cookies=False)
            assert (await client.post("/api/charts/jobs", headers=OWNER, json=selection())).status_code == 201
            assert await asyncio.to_thread(done.wait, 6)
            status = (await (await client.get("/api/charts/jobs", headers=OWNER)).get_json())[0]
            assert status["state"] == "completed"
            assert (status["saved"], status["skipped"], status["review"], status["entries"]) == (1, 1, 0, 40)
            assert fetched == [("top40", 2025, 2)]
            # The legacy automatic source endpoint also skips without fetching.
            assert (
                await (
                    await client.post(
                        "/api/charts/sources/top40",
                        headers=OWNER,
                        form={"year": "2025", "week": "1", "mode": "auto"},
                    )
                ).get_json()
            ) == {
                "state": "skipped",
                "count": 0,
            }
            assert len(fetched) == 1

    asyncio.run(check())


def test_annual_source_batch_and_legacy_endpoint_use_week_zero(monkeypatch, configured):
    done, _ = finished_after(monkeypatch, 2)
    fetched = []

    def fetch(_, source, year, week):
        assert source == "top2000" and week == 0
        fetched.append(year)
        return {
            "chart": "Top 2000",
            "year": year,
            "week": week,
            "content": csv(2000).decode(),
            "url": "https://www.nporadio2.nl/top2000",
        }

    monkeypatch.setattr(Sources, "fetch", fetch)

    async def check():
        instance = app.create_app()
        async with instance.test_app():
            client = instance.test_client(use_cookies=False)
            response = await client.post(
                "/api/charts/sources/top2000",
                headers=OWNER,
                form={"year": "2024", "week": "0", "mode": "auto"},
            )
            assert response.status_code == 200 and (await response.get_json())["state"] == "saved"
            response = await client.post(
                "/api/charts/jobs",
                headers=OWNER,
                json={
                    "kind": "source",
                    "source": "top2000",
                    "year_from": 2024,
                    "year_to": 2025,
                },
            )
            assert response.status_code == 201
            assert await asyncio.to_thread(done.wait, 6)
            job = (await (await client.get("/api/charts/jobs", headers=OWNER)).get_json())[0]
            assert (job["saved"], job["skipped"], job["failed"], job["entries"]) == (1, 1, 0, 2000)
            assert fetched == [2024, 2025]
            assert instance.extensions["import_jobs"].charts.summary()["entries"] == 4000

    asyncio.run(check())


def test_stop_finishes_current_edition_and_resume_processes_remaining(monkeypatch, configured):
    entered, release = threading.Event(), threading.Event()
    done, _ = finished_after(monkeypatch, 2)
    fetched = []

    def fetch(_, source, year, week):
        fetched.append(week)
        if week == 1:
            entered.set()
            assert release.wait(10)
        return source_data(year, week)

    monkeypatch.setattr(Sources, "fetch", fetch)

    async def check():
        instance = app.create_app()
        async with instance.test_app():
            client = instance.test_client(use_cookies=False)
            job = (await (await client.post("/api/charts/jobs", headers=OWNER, json=selection())).get_json())[
                "id"
            ]
            assert await asyncio.to_thread(entered.wait, 5)
            assert (await client.post(f"/api/charts/jobs/{job}/stop", headers=OWNER)).status_code == 200
            release.set()
            for _ in range(100):
                status = (await (await client.get("/api/charts/jobs", headers=OWNER)).get_json())[0]
                if status["state"] == "paused":
                    break
                await asyncio.sleep(0.02)
            assert status["state"] == "paused"
            assert status["saved"] == 1 and status["done"] == 1 and fetched == [1]
            assert (await client.post(f"/api/charts/jobs/{job}/start", headers=OWNER)).status_code == 200
            assert await asyncio.to_thread(done.wait, 5)
            assert fetched == [1, 2]
        release.set()

    try:
        asyncio.run(check())
    finally:
        release.set()


def test_job_owner_origin_and_input_guards(configured):
    async def check():
        instance = app.create_app()
        async with instance.test_app():
            client = instance.test_client(use_cookies=False)
            path = "/api/charts/jobs"
            assert (await client.get(path)).status_code == 401
            assert (
                await client.get(path, headers={**OWNER, "Cookie": "hitradar-local=member"})
            ).status_code == 403
            assert (
                await client.post(path, json={"kind": "upload"}, headers={"Cookie": OWNER["Cookie"]})
            ).status_code == 403
            assert (await client.post(path, json=selection(1, 61), headers=OWNER)).status_code == 400
            assert (
                await client.post(path, json={**selection(), "year_from": True}, headers=OWNER)
            ).status_code == 400
            job = (await (await client.post(path, headers=OWNER, json={"kind": "upload"})).get_json())["id"]
            assert (await client.post(path, headers=OWNER, json={"kind": "upload"})).status_code == 409
            base = f"{path}/{job}"
            assert (await client.post(base + "/files", headers=OTHER, **upload())).status_code == 404
            assert (await client.post(base + "/stop", headers=OTHER)).status_code == 404
            assert (await client.post(base + "/delete", headers=OTHER)).status_code == 404
            assert (await client.post(base + "/start", headers=OWNER)).status_code == 400
            assert (
                await client.post(base + "/files", headers=OWNER, **upload(filename="../../fake.exe"))
            ).status_code == 400
            assert (
                await client.post(base + "/files", headers=OWNER, **upload(filename="..\\..\\safe.csv"))
            ).status_code == 201
            status = (await (await client.get(path, headers=OWNER)).get_json())[0]
            assert status["state"] == "staging" and status["total"] == 1
            assert status["items"][0]["filename"].endswith("safe.csv")
            assert not any(char in status["items"][0]["filename"] for char in "/\\")
            assert (await client.post(base + "/delete", headers=OWNER)).status_code == 200
            assert (await client.get(path, headers=OWNER)).status_code == 200
            assert (await (await client.get(path, headers=OWNER)).get_json()) == []

    asyncio.run(check())


def test_restart_preserves_atomic_receipts_and_pending_work(tmp_path):
    charts = Charts(tmp_path / "charts.sqlite3")
    charts.initialize()
    sources = Sources("test")
    fetched = []

    def fetch(source, year, week):
        fetched.append(week)
        return source_data(year, week)

    sources.fetch = fetch
    jobs = ImportJobs(charts, sources, app.app.logger)
    jobs.initialize()
    fields = [
        {"source": "top40", "chart": "Top 40", "year": "2025", "week": str(week), "preview_only": False}
        for week in (1, 2)
    ]
    job = jobs.create("owner", "source", fields)
    item = jobs.next_item()
    assert jobs.process(item)["state"] == "saved"
    # Simulate a crash after the edition commit, before worker.finish or any status response.
    jobs.lease.close()
    recovered = ImportJobs(charts, sources, app.app.logger)
    recovered.initialize()
    try:
        status = recovered.list("owner")[0]
        assert status["state"] == "queued" and status["saved"] == 1 and status["entries"] == 40
        item = recovered.next_item()
        assert json.loads(item["fields"])["week"] == "2"
        recovered.finish(item, recovered.process(item))
        assert recovered.list("owner")[0]["state"] == "completed"
        assert fetched == [1, 2] and charts.summary()["entries"] == 80
        # Retained source review survives another lifecycle and uses staged bytes, not the source.
        jobs_id = recovered.create("owner", "source", [{**fields[0], "preview_only": True}])
        item = recovered.next_item()
        recovered.finish(item, recovered.process(item))
        status = recovered.list("owner")[-1]
        assert status["id"] == jobs_id and status["review"] == 1
        assert status["items"][0]["reason"] == "review_requested"
        assert status["items"][0]["url"].startswith("https://www.top40.nl/")
        recovered.lease.close()
        recovered = ImportJobs(charts, sources, app.app.logger)
        recovered.initialize()
        assert recovered.list("owner")[-1]["items"][0]["rows"] == status["items"][0]["rows"]
        assert recovered.review("owner", jobs_id, item["id"], "preview", fields[0])["count"] == 40
        assert fetched == [1, 2, 1]
        assert job != jobs_id
    finally:
        recovered.lease.close()


def test_retention_capacity_and_worker_lock(tmp_path):
    charts = Charts(tmp_path / "charts.sqlite3")
    charts.initialize()
    jobs = ImportJobs(charts, Sources("test"), app.app.logger)
    jobs.initialize()
    try:
        second = ImportJobs(charts, Sources("test"), app.app.logger)
        with pytest.raises(RuntimeError, match="one HitRadar process"):
            second.initialize()
        identifiers = [jobs.create(str(owner), "upload") for owner in range(JOB_LIMIT)]
        with pytest.raises(ImportProblem, match="batch_full"):
            jobs.create("new", "upload")
        with pytest.raises(ImportProblem, match="size"):
            jobs.stage("0", identifiers[0], "file.csv", {}, b"x" * (FILE_LIMIT + 1))
        jobs.stage("0", identifiers[0], "file.csv", {"chart": "", "year": "", "week": ""}, csv())
        with closing(charts.connect()) as db, db:
            db.execute("UPDATE import_jobs SET updated = ?", (time.time() - RETENTION - 1,))
        assert jobs.list("0") == []
        with closing(charts.connect()) as db:
            assert db.execute("SELECT COUNT(*) FROM import_items").fetchone()[0] == 0
        assert jobs.create("new", "upload")
    finally:
        jobs.lease.close()


def test_graceful_shutdown_finishes_current_and_restart_runs_remaining(monkeypatch, configured):
    entered, release = threading.Event(), threading.Event()
    done, _ = finished_after(monkeypatch, 2)
    fetched = []

    def fetch(_, source, year, week):
        fetched.append(week)
        if week == 1:
            entered.set()
            assert release.wait(10)
        return source_data(year, week)

    monkeypatch.setattr(Sources, "fetch", fetch)

    async def check():
        instance = app.create_app()
        await instance.startup()
        jobs = instance.extensions["import_jobs"]
        client = instance.test_client(use_cookies=False)
        assert (await client.post("/api/charts/jobs", headers=OWNER, json=selection())).status_code == 201
        assert await asyncio.to_thread(entered.wait, 5)
        stopping = asyncio.create_task(instance.shutdown())
        await asyncio.sleep(0.1)
        assert not stopping.done()
        release.set()
        await stopping
        assert fetched == [1] and jobs.charts.summary()["entries"] == 40
        replacement = app.create_app()
        async with replacement.test_app():
            assert await asyncio.to_thread(done.wait, 5)
            status = replacement.extensions["import_jobs"].list("owner")[0]
            assert status["state"] == "completed" and status["entries"] == 80
            assert fetched == [1, 2]

    try:
        asyncio.run(check())
    finally:
        release.set()


def test_unclean_stop_recovers_as_paused_with_original_staged_file(tmp_path):
    charts = Charts(tmp_path / "charts.sqlite3")
    charts.initialize()
    jobs = ImportJobs(charts, Sources("test"), app.app.logger)
    jobs.initialize()
    job = jobs.create("owner", "upload")
    item_id = jobs.stage("owner", job, "edition.csv", {"chart": "Top 40", "year": "2025", "week": "1"}, csv())
    jobs.change("owner", job, "start")
    assert jobs.next_item()["id"] == item_id
    jobs.change("owner", job, "stop")
    jobs.resources.close()
    recovered = ImportJobs(charts, Sources("test"), app.app.logger)
    recovered.initialize()
    try:
        status = recovered.list("owner")[0]
        assert status["state"] == "paused" and status["done"] == 0
        assert status["items"][0]["state"] == "pending"
        assert recovered.next_item() is None
        recovered.change("owner", job, "start")
        item = recovered.next_item()
        assert item["id"] == item_id and item["content"] == csv()
        recovered.finish(item, recovered.process(item))
        assert recovered.list("owner")[0]["entries"] == 40
    finally:
        recovered.resources.close()


def test_unexpected_worker_failure_is_visible_and_releases_lock(monkeypatch, configured, caplog):
    def fail(_):
        raise RuntimeError("test worker failure")

    monkeypatch.setattr(ImportJobs, "next_item", fail)

    async def check():
        instance = app.create_app()
        with pytest.raises(LifespanError, match="test worker failure"):
            async with instance.test_app():
                with pytest.raises(RuntimeError, match="test worker failure"):
                    await instance.extensions["import_jobs"].worker
                response = await instance.test_client(use_cookies=False).get(
                    "/api/charts/jobs", headers=OWNER
                )
                assert response.status_code == 503 and (await response.get_json())["error"] == "failure"
        assert instance.extensions["import_jobs"].lease is None

    asyncio.run(check())
    assert "Import worker stopped; restart HitRadar" in caplog.text
