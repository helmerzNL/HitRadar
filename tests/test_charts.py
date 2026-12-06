import asyncio
import io
import json
import struct
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing

import pytest
from openpyxl import Workbook
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject
from werkzeug.datastructures import FileStorage

import app
from artists import Lookup
from auth import Auth
from charts import Charts, ImportProblem, import_review_reason, parse_file


def test_about_statistics_count_unique_library_items_and_actual_image_links(tmp_path):
    store = Charts(tmp_path / "charts.sqlite3")
    store.initialize()
    lookup = Lookup(store, "test", enabled=False)
    lookup.initialize()
    empty = store.statistics()
    assert all(
        empty[name] == 0
        for name in (
            "artists",
            "tracks",
            "genres",
            "images",
            "charts",
            "editions",
            "entries",
        )
    )
    tracks = [
        {"position": 1, "artist": "Artist A", "title": "Song A"},
        {"position": 2, "artist": "Artist B", "title": "Song B"},
    ]
    store.save("First", 2024, 0, tracks)
    store.save("First", 2025, 0, tracks[:1])
    store.save("Second", 2025, 0, tracks[:1])
    lookup.store("artist_info", "artist_key", "artist a", {"genres": ["POP", "rock", " "]})
    lookup.store("artist_info", "artist_key", "unused artist", {"genres": ["not in library"]})
    lookup.store("artist_image", "artist_key", "artist a", {"image": "https://example.org/a.jpg"})
    lookup.store("artist_image", "artist_key", "artist b", {"image": None})
    lookup.store("artist_image", "artist_key", "unused artist", {"image": "https://example.org/b.jpg"})
    track_ids = [row["track_id"] for row in store.artist_tracks("Artist A")]
    lookup.store("track_preview", "track_id", track_ids[0], {"cover": "https://example.org/cover.jpg"})
    lookup.store("track_preview", "track_id", "unused track", {"cover": "https://example.org/unused.jpg"})
    with closing(store.connect()) as db, db:
        db.execute(
            "UPDATE track_metadata SET genres = ? WHERE track_id = (SELECT id FROM tracks WHERE title = 'Song A')",
            (json.dumps([" Rock ", "rock", "Dance", ""]),),
        )
        db.execute(
            """INSERT INTO chart_details(chart_id, display_name, logo)
               SELECT id, name, ? FROM charts WHERE name = 'First'
               ON CONFLICT(chart_id) DO UPDATE SET logo = excluded.logo""",
            (b"stored image",),
        )
    stats = store.statistics()
    assert {
        name: stats[name]
        for name in (
            "artists",
            "tracks",
            "genres",
            "images",
            "charts",
            "editions",
            "entries",
        )
    } == {
        "artists": 2,
        "tracks": 2,
        "genres": 3,
        "images": 3,
        "charts": 2,
        "editions": 3,
        "entries": 4,
    }
    assert stats["artist_images"] == stats["chart_logos"] == 1
    assert stats["track_covers"] == 1
    assert stats["database_bytes"] >= empty["database_bytes"] > 0
    # A live WAL must not make the reported logical size lag behind new data.
    with closing(store.connect()) as db, db:
        db.execute(
            "INSERT INTO artist_info VALUES (?, 0, ?)", ("large cache", json.dumps({"text": "x" * 100000}))
        )
        db.commit()
        grown = store.statistics()
        assert grown["database_bytes"] > stats["database_bytes"]
        assert grown["images"] == stats["images"] and grown["genres"] == stats["genres"]


def synthetic_pdf():
    writer = PdfWriter()
    page = writer.add_blank_page(600, 800)
    font = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Courier"),
        }
    )
    page[NameObject("/Resources")] = DictionaryObject(
        {NameObject("/Font"): DictionaryObject({NameObject("/F"): font})}
    )
    stream = DecodedStreamObject()
    stream.set_data(
        b"BT /F 10 Tf 20 750 Td (Position       Artist        Title) Tj "
        b"0 -15 Td (1              Test Artist   Test Song) Tj ET"
    )
    page.replace_contents(stream)
    buffer = io.BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


def synthetic_xls():
    def record(op, value):
        return struct.pack("<HH", op, len(value)) + value

    labels = b""
    for row, values in enumerate(((b"Position", b"Artist", b"Title"), (b"1", b"Test Artist", b"Test Song"))):
        for column, value in enumerate(values):
            labels += record(4, struct.pack("<HH", row, column) + b"\0\0\0" + bytes([len(value)]) + value)
    return record(9, struct.pack("<HH", 2, 0x10)) + labels + record(10, b"")


@pytest.mark.parametrize("filename,factory", [("chart.pdf", synthetic_pdf), ("chart.xls", synthetic_xls)])
def test_document_import(filename, factory):
    assert parse_file(filename, factory()) == [{"position": 1, "artist": "Test Artist", "title": "Test Song"}]


def test_duplicate_csv_positions_refuse_entire_file():
    with pytest.raises(ImportProblem, match="duplicate") as error:
        parse_file("test.csv", b"Positie;Artiest;Titel\n1;Example;Song\n1;Other;Track\n")
    assert error.value.row == 3


def test_xlsx_reads_first_sheet_and_handles_empty_cells():
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["index", "Notering", "Titel", "Artiest", "Jaartal", None, "Memo"])
    sheet.append([0, 1, "Test Song", "Test Artist", 2005, None, "Ignored"])
    workbook.create_sheet().append(["Not a hit list"])
    buffer = io.BytesIO()
    workbook.save(buffer)
    workbook.close()
    assert parse_file("Toplijst.XLSX", buffer.getvalue()) == [
        {"position": 1, "artist": "Test Artist", "title": "Test Song"}
    ]


def test_invalid_xlsx_is_reported_as_unreadable():
    with pytest.raises(ImportProblem, match="unreadable"):
        parse_file("invalid.xlsx", b"Position,Artist,Title")


def test_pagination_and_indexed_edition_scope(tmp_path):
    store = Charts(tmp_path / "charts.sqlite3")
    store.initialize()
    rows = [{"position": i, "artist": "Artiest", "title": f"Track {i}"} for i in range(1, 2001)]
    edition = store.save("Example 2000", 2026, 0, rows)
    first = store.entries(edition, "", 0)
    assert len(first["rows"]) == first["next"] == 50
    assert store.entries(edition, "TRACK 2000", first["next"])["rows"][0]["position"] == 2000
    assert len(store.entries(edition, "ARTIEST", 1950)["rows"]) == 50


def test_preview_is_read_only_and_reimport_preserves_entry_id(monkeypatch, tmp_path):
    monkeypatch.setenv("HITRADAR_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(
        Auth,
        "account_for_token",
        lambda _, token: {"id": "owner", "owner": True} if token == "signed-in" else None,
    )

    def upload(title):
        return {
            "form": {"chart": "Example weekly", "year": "2026", "week": "10"},
            "files": {
                "file": FileStorage(
                    stream=io.BytesIO(f"Position,Artist,Title\n1,Test,{title}\n".encode()),
                    filename="edition.csv",
                    content_type="text/csv",
                ),
            },
        }

    async def check():
        instance = app.create_app()
        await instance.startup()
        guest = instance.test_client()
        user = instance.test_client(use_cookies=False)
        base = "/api/charts/import/"
        headers = {"Origin": "http://localhost:7272"}
        assert (await guest.post(base + "save", headers=headers, **upload("Song"))).status_code == 401
        assert (await user.post(base + "save", **upload("Song"))).status_code == 403
        headers["Cookie"] = "hitradar-local=signed-in"
        preview = await user.post(base + "preview", headers=headers, **upload("Song"))
        assert preview.status_code == 200, await preview.get_data(as_text=True)
        assert (await preview.get_json())["rows"] == [
            {
                "position": 1,
                "artist": "Test",
                "title": "Song",
                "chart": "Example weekly",
                "year": 2026,
                "week": 10,
            }
        ]
        assert await (await user.get("/api/charts", headers=headers)).get_json() == []
        saved = await user.post(base + "save", headers=headers, **upload("Song"))
        edition = (await saved.get_json())["edition"]
        path = f"/api/charts/{edition}/entries"
        original = (await (await user.get(path, headers=headers)).get_json())["rows"][0]
        changed = await user.post(base + "save", headers=headers, **upload("Corrected song"))
        assert (await changed.get_json())["edition"] == edition
        entries = (await (await user.get(path + "?q=CORRECTED", headers=headers)).get_json())["rows"]
        assert len(entries) == 1
        assert entries[0]["id"] == original["id"]
        assert entries[0]["track_id"] != original["track_id"]

    asyncio.run(check())


def test_import_locale_keys_match():
    assert app.CHART_MESSAGES.keys() == app.MESSAGES.keys()
    for catalog in app.CHART_MESSAGES.values():
        assert catalog.keys() == app.CHART_MESSAGES["en"].keys()
    assert app.ACCOUNT_MESSAGES.keys() == app.MESSAGES.keys()
    for catalog in app.ACCOUNT_MESSAGES.values():
        assert catalog.keys() == app.ACCOUNT_MESSAGES["en"].keys()


@pytest.mark.parametrize(
    "credit,names",
    [
        ("Queen & David Bowie", ["Queen", "David Bowie"]),
        ("Afrojack, Aloe Blacc", ["Afrojack", "Aloe Blacc"]),
        ("Afrojack, Sia & David Guetta", ["Afrojack", "Sia", "David Guetta"]),
    ],
)
def test_import_exposes_individual_artist_links_and_tracks(monkeypatch, tmp_path, credit, names):
    monkeypatch.setenv("HITRADAR_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(
        Auth,
        "account_for_token",
        lambda _, token: {"id": "owner", "name": "Owner", "avatar": False, "owner": True},
    )

    async def check():
        instance = app.create_app()
        async with instance.test_app():
            client = instance.test_client(use_cookies=False)
            headers = {"Origin": "http://localhost:7272", "Cookie": "hitradar-local=owner"}
            response = await client.post(
                "/api/charts/import/save",
                headers=headers,
                form={"chart": "Collaboration chart", "year": "2025", "week": ""},
                files={
                    "file": FileStorage(
                        stream=io.BytesIO(f"Position;Artist;Title\n1;{credit};Under Pressure\n".encode()),
                        filename="chart.csv",
                    )
                },
            )
            assert response.status_code == 200
            edition = (await response.get_json())["edition"]
            row = (await (await client.get(f"/api/charts/{edition}/entries", headers=headers)).get_json())[
                "rows"
            ][0]
            assert row["artists"] == names
            for name in names:
                tracks = await (
                    await client.get("/api/artists/tracks", query_string={"name": name}, headers=headers)
                ).get_json()
                assert [track["track_id"] for track in tracks] == [row["track_id"]]
            page = await client.get("/track", query_string={"id": row["track_id"]}, headers=headers)
            assert page.status_code == 200
            html = await page.get_data(as_text=True)
            from urllib.parse import quote

            for name in names:
                assert f'href="/artist?name={quote(name)}&amp;lang=en"' in html
            assert f'href="/artist?name={quote(credit)}&amp;lang=en"' not in html

    asyncio.run(check())


@pytest.mark.parametrize(
    "chart,week,filename,count,reason",
    [
        ("Top 40", 1, "chart.csv", 40, None),
        ("Top 2000", 0, "chart.xlsx", 2000, None),
        ("Top 4000", 0, "chart.xls", 4000, None),
        ("Unknown", 0, "chart.csv", 40, "review_unknown"),
        ("Top 40", 0, "chart.csv", 40, "review_metadata"),
        ("Top 2000", 1, "chart.csv", 2000, "review_metadata"),
        ("Top 40", 1, "chart.csv", 39, "review_incomplete"),
        ("Top 40", 1, "chart.pdf", 40, "review_pdf"),
    ],
)
def test_auto_import_routes_uncertain_documents_to_review(chart, week, filename, count, reason):
    rows = [{"position": n, "artist": "Artist", "title": f"Song {n}"} for n in range(1, count + 1)]
    assert import_review_reason(chart, week, filename, rows) == reason
    if reason is None:
        rows[-1]["position"] += 1
        assert import_review_reason(chart, week, filename, rows) == "review_incomplete"


def test_auto_upload_saves_complete_new_editions_but_never_overwrites(monkeypatch, tmp_path):
    monkeypatch.setenv("HITRADAR_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(
        Auth,
        "account_for_token",
        lambda _, token: {"id": token, "owner": token == "owner"} if token in {"owner", "member"} else None,
    )

    def upload(count=40, title="Song"):
        content = "Position,Artist,Title\n" + "".join(
            f"{n},Artist,{title} {n}\n" for n in range(1, count + 1)
        )
        return {
            "form": {"chart": "Top 40", "year": "2025", "week": "1"},
            "files": {"file": FileStorage(stream=io.BytesIO(content.encode()), filename="chart.csv")},
        }

    async def check():
        instance = app.create_app()
        async with instance.test_app():
            client = instance.test_client(use_cookies=False)
            path = "/api/charts/import/auto"
            owner = {"Origin": "http://localhost:7272", "Cookie": "hitradar-local=owner"}
            assert (
                await client.post(path, headers={"Origin": owner["Origin"]}, **upload())
            ).status_code == 401
            assert (
                await client.post(path, headers={"Cookie": owner["Cookie"]}, **upload())
            ).status_code == 403
            member = {**owner, "Cookie": "hitradar-local=member"}
            assert (await client.post(path, headers=member, **upload())).status_code == 403
            partial = await (await client.post(path, headers=owner, **upload(39))).get_json()
            assert partial["state"] == "review" and partial["reason"] == "review_incomplete"
            assert len(partial["rows"]) == 20
            assert await (await client.get("/api/charts", headers=owner)).get_json() == []
            saved = await (await client.post(path, headers=owner, **upload())).get_json()
            assert saved["state"] == "saved" and saved["count"] == 40
            again = await (await client.post(path, headers=owner, **upload(title="Changed"))).get_json()
            assert again == {"state": "skipped", "count": 0}
            rows = await (
                await client.get(f"/api/charts/{saved['edition']}/entries", headers=owner)
            ).get_json()
            assert rows["rows"][0]["title"] == "Song 1"
            store = Charts(tmp_path / "charts.sqlite3")
            assert store.summary()["entries"] == 40
            confirmed = await client.post("/api/charts/import/save", headers=owner, **upload(title="Changed"))
            assert (await confirmed.get_json())["edition"] == saved["edition"]

    asyncio.run(check())


def test_concurrent_auto_imports_cannot_overwrite_the_same_edition(tmp_path):
    store = Charts(tmp_path / "charts.sqlite3")
    store.initialize()

    def save(title):
        try:
            return store.save(
                "Top 40", 2025, 1, [{"position": 1, "artist": "Artist", "title": title}], only_new=True
            )
        except ImportProblem as error:
            return str(error)

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(save, ["First", "Second"]))
    assert results.count("review_existing") == 1
    assert store.summary()["editions"] == store.summary()["entries"] == 1


def test_chart_date_migration_and_reimport_preserve_original_identity(tmp_path):
    store = Charts(tmp_path / "charts.sqlite3")
    store.initialize()
    rows = [{"position": 1, "artist": "Artist", "title": "Song"}]
    old = store.save("Other chart", 2020, 1, rows)
    with closing(store.connect()) as db, db:
        db.execute("ALTER TABLE editions DROP COLUMN chart_date")
    store.initialize()
    store.initialize()
    assert store.editions()[0]["id"] == old
    assert store.editions()[0]["chart_date"] is None
    edition = store.save("Billboard Hot 100", 2020, 53, rows, chart_date="2021-01-02")
    assert store.save("Billboard Hot 100", 2020, 53, rows) == edition
    with pytest.raises(ImportProblem, match="edition"):
        store.save("Billboard Hot 100", 2020, 53, rows, chart_date="2021-01-03")
    with pytest.raises(ImportProblem, match="edition"):
        store.save("Billboard Hot 100", 2021, 1, rows, chart_date="2021-01-02")
    assert next(row for row in store.editions() if row["id"] == edition)["chart_date"] == "2021-01-02"
    assert store.summary()["editions"] == 2


def test_library_groups_editions_per_track_and_track_stats(tmp_path):
    store = Charts(tmp_path / "charts.sqlite3")
    store.initialize()
    rows = [{"position": 1, "artist": "Example Band", "title": "Evening Song"}]
    annual = store.save("Annual", 2024, 0, rows)
    store.save("Annual", 2023, 0, [{"position": 5, "artist": "Example Band", "title": "Evening Song"}])
    store.save("Weekly", 2025, 9, rows)
    library = store.library({"q": "BAND evening"}, "year", True, 0)["rows"]
    assert len(library) == 1
    track = library[0]
    assert (track["editions"], track["best"], track["first_year"], track["last_year"]) == (3, 1, 2023, 2025)
    assert track["charts"] == ["Annual", "Weekly"]
    chart_id = next(row["chart_id"] for row in store.editions() if row["id"] == annual)
    assert store.library({"chart": chart_id}, "title", False, 0)["rows"][0]["editions"] == 2
    assert store.library({"week_to": 9}, "position", False, 0)["rows"][0]["editions"] == 1
    stats = store.track_stats(track["track_id"])
    assert stats["editions"] == 3 and len(stats["appearances"]) == 3
    assert [(c["chart"], c["editions"], c["best"], c["average"]) for c in stats["charts"]] == [
        ("Annual", 2, 1, 3.0),
        ("Weekly", 1, 1, 1.0),
    ]
    assert store.track_stats("0" * 32) is None
    summary = store.summary()
    assert (summary["tracks"], summary["editions"], summary["entries"]) == (1, 3, 3)
    assert [(row["name"], row["entries"]) for row in summary["charts"]] == [("Annual", 2), ("Weekly", 1)]


def test_top40_pdf_import():
    from pathlib import Path

    rows = parse_file("top40.pdf", Path("tests/fixtures/top40-20261205.pdf").read_bytes())
    assert [row["position"] for row in rows] == list(range(1, 41))
    assert rows[0] == {"position": 1, "artist": "jamie miller ft. antonio cipriano", "title": "BABY DOLL"}
    assert rows[1]["title"] == "CHOOSIN\u2019 TEXAS"
    assert rows[4]["artist"] == "justice feat. tame impala, sza, king"
    assert rows[33]["artist"] == "hugel, imael angel & ultra nat\u00e9"
    assert rows[39] == {"position": 40, "artist": "kensington", "title": "CARRY ON"}
