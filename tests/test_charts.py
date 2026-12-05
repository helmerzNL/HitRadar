import asyncio
import io
import struct

import pytest
from openpyxl import Workbook
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject
from werkzeug.datastructures import FileStorage

import app
from auth import Auth
from charts import Charts, ImportProblem, parse_file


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
