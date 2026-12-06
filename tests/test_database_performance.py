import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing

import pytest

from charts import Charts, key
from library_index import MIGRATION, LibraryIndex


@pytest.fixture
def library(tmp_path):
    store = Charts(tmp_path / "charts.sqlite3")
    store.initialize()
    for chart, year, week in (("Annual", 2020, 0), ("Weekly", 2021, 1), ("Weekly", 2022, 20)):
        store.save(
            chart,
            year,
            week,
            [
                {
                    "position": n + 1,
                    "artist": "Artist A & Guest" if n % 3 else "Björk",
                    "title": f'Title {n:03} 100%_ "quote"',
                }
                for n in range(75)
                if n % 4 != year % 4
            ],
        )
    with closing(store.connect()) as db, db:
        db.execute(
            """INSERT INTO entries
            SELECT 'duplicate', edition_id, 999, track_id FROM entries ORDER BY id LIMIT 1"""
        )
    return store


def reference(store, filters, sort, descending, offset):
    clauses, params = LibraryIndex.conditions(filters, "e")
    for word in key(filters.get("q", "")).split():
        clauses.append("(instr(t.artist_key, ?) > 0 OR instr(t.title_key, ?) > 0)")
        params.extend((word, word))
    order = {
        "title": "t.title_key",
        "artist": "t.artist_key",
        "editions": "COUNT(DISTINCT e.id)",
        "position": "MIN(n.position)",
        "year": "MAX(e.year)",
    }[sort]
    with closing(store.connect()) as db:
        rows = db.execute(
            f"""SELECT t.id AS track_id, COUNT(DISTINCT e.id) AS editions,
                MIN(n.position) AS best, MIN(e.year) AS first_year, MAX(e.year) AS last_year
            FROM entries n JOIN editions e ON e.id = n.edition_id JOIN tracks t ON t.id = n.track_id
            WHERE {" AND ".join(clauses) or "1"} GROUP BY t.id
            ORDER BY {order} {"DESC" if descending else "ASC"}, t.artist_key, t.title_key, t.id
            LIMIT 51 OFFSET ?""",
            (*params, offset),
        ).fetchall()
        return [dict(row) for row in rows]


@pytest.mark.parametrize("sort", ["year", "position", "editions", "title", "artist"])
@pytest.mark.parametrize("descending", [False, True])
def test_library_matches_original_aggregation_for_ranges_search_and_pages(library, sort, descending):
    chart = next(row["id"] for row in library.catalog() if row["name"] == "Weekly")
    filters = [
        {},
        {"chart": chart},
        {"year_from": 2021},
        {"year_to": 2021},
        {"week_from": 1, "week_to": 20},
        {"chart": chart, "year_from": 2021, "week_to": 1},
        {"q": "title 00"},
        {"q": "rtist tle"},
        {"q": "björ"},
        {"q": "100%_"},
        {"q": '"quote"'},
        {"q": "a"},
        {"q": "no match"},
        {"year_from": 2050},
        {"q": "guest", "chart": chart, "year_to": 2021},
    ]
    for selected in filters:
        for offset in (0, 50):
            expected = reference(library, selected, sort, descending, offset)
            result = library.library(selected, sort, descending, offset)
            assert [
                {field: row[field] for field in ("track_id", "editions", "best", "first_year", "last_year")}
                for row in result["rows"]
            ] == expected[:50], (selected, sort, descending, offset)
            assert result["next"] == (offset + 50 if len(expected) > 50 else None)


def test_cached_pages_follow_reimport_rename_metadata_and_chart_deletion(library):
    original = library.library({}, "year", True, 0)
    library.save("Weekly", 2022, 20, [{"position": 1, "artist": "New", "title": "New song"}])
    assert library.library({}, "year", True, 0) != original
    chart = next(row for row in library.catalog() if row["name"] == "Weekly")
    library.update_chart(chart["id"], "Renamed", "", "")
    renamed = library.library({"chart": chart["id"]}, "title", False, 0)
    assert all(row["charts"] == ["Renamed"] for row in renamed["rows"])
    track = renamed["rows"][0]["track_id"]
    with closing(library.connect()) as db, db:
        db.execute("UPDATE track_metadata SET genres = '[\"rock\"]' WHERE track_id = ?", (track,))
    assert library.library({"chart": chart["id"]}, "title", False, 0)["rows"][0]["genres"] == ["rock"]
    library.delete_chart(chart["id"], {"confirmed": True, "name": "Renamed", "editions": 2})
    assert library.library({"chart": chart["id"]}, "title", False, 0) == {"rows": [], "next": None}
    assert all("Renamed" not in row["charts"] for row in library.library({}, "title", False, 0)["rows"])


def test_dirty_refresh_and_search_changes_are_atomic_and_rebuildable(library):
    with closing(library.connect()) as db, db:
        row = db.execute("SELECT * FROM tracks LIMIT 1").fetchone()
        db.execute(
            "UPDATE tracks SET artist_key = 'changed artist', title_key = 'changed title', title = 'Changed title' WHERE id = ?",
            (row["id"],),
        )
    assert library.library({"q": "changed title"}, "title", False, 0)["rows"][0]["track_id"] == row["id"]
    before = library.library({}, "position", False, 0)
    with closing(library.connect()) as db, pytest.raises(sqlite3.IntegrityError), db:
        db.execute("DELETE FROM entries")
        LibraryIndex.refresh(db)
        db.execute("INSERT INTO charts VALUES ('duplicate', 'Duplicate', 'annual')")
    assert library.library({}, "position", False, 0) == before
    with closing(library.connect()) as db, db:
        db.execute("DELETE FROM chart_migrations WHERE name = ?", (MIGRATION,))
        db.execute("DELETE FROM track_editions")
        db.execute("DELETE FROM track_summaries")
    library.initialize()
    assert library.library({}, "position", False, 0) == before


def test_hot_query_plans_use_covering_indexes_and_bound_artist_history(library):
    with closing(library.connect()) as db:
        plans = [
            (
                "SELECT edition_id, position FROM entries WHERE track_id = ?",
                ("track",),
                "entries_track_edition",
            ),
            (
                "SELECT track_id FROM track_summaries WHERE scope = '' ORDER BY last_year DESC, artist_key, title_key, track_id LIMIT 51",
                (),
                "summary_last_year_desc",
            ),
            (
                "SELECT track_number, year, week, best FROM track_editions WHERE edition_id = ?",
                ("edition",),
                "track_editions_edition",
            ),
        ]
        for query, params, index in plans:
            plan = " ".join(row["detail"] for row in db.execute("EXPLAIN QUERY PLAN " + query, params))
            assert index in plan and "USE TEMP B-TREE" not in plan
        plan = " ".join(
            row["detail"]
            for row in db.execute(
                "EXPLAIN QUERY PLAN SELECT rowid FROM track_search WHERE track_search MATCH ?", ('"title"',)
            )
        )
        assert "VIRTUAL TABLE INDEX" in plan
    statements = []
    connect = library.connect

    def traced():
        db = connect()
        db.set_trace_callback(statements.append)
        return db

    library.connect = traced
    tracks = library.artist_tracks("Guest")
    history = next(sql for sql in statements if "entries.track_id IN" in sql)
    assert "json_each" in history
    assert all(track["track_id"] in history for track in tracks)
    for track in tracks:
        assert len(track["appearances"]) == library.track_stats(track["track_id"])["editions"]


def test_cache_is_bounded_and_does_not_reuse_restored_revision(library):
    with closing(library.connect()) as db:
        LibraryIndex.ready(db)
        for n in range(25):
            library._library_index.rows(db, {"q": f"title {n:03}"}, "title", False, 0)
    assert len(library._library_index.cache) == 16
    old = library.library({}, "title", False, 0)
    with closing(library.connect()) as db, db:
        db.execute("UPDATE library_state SET token = 'restored-database'")
        db.execute("DELETE FROM entries")
    assert old["rows"] and not library.library({}, "title", False, 0)["rows"]


def test_existing_read_snapshot_keeps_its_filtered_order_during_import(library):
    vectors = library._library_index.vectors
    with closing(library.connect()) as reader:
        LibraryIndex.ready(reader)
        filters = {"year_from": 2020}
        before = vectors.candidates(reader, filters, "year", True, 0, 51)
        library.save("New chart", 2024, 0, [{"position": 1, "artist": "First", "title": "New"}])
        published = vectors.state
        assert vectors.candidates(reader, filters, "year", True, 0, 51) == before
        assert vectors.state == published
    assert library.library(filters, "year", True, 0)["rows"][0]["title"] == "New"


def test_column_warming_does_not_block_cached_sql_pages(library, monkeypatch):
    expected = library.library({}, "title", False, 0)
    entered, release = threading.Event(), threading.Event()
    warm = library._library_index.vectors._warm

    def blocked(db):
        entered.set()
        assert release.wait(5)
        warm(db)

    def update():
        with closing(library.connect()) as db:
            db.execute("BEGIN")
            library._library_index.warm(db)

    monkeypatch.setattr(library._library_index.vectors, "_warm", blocked)
    with ThreadPoolExecutor(max_workers=2) as executor:
        writing = executor.submit(update)
        try:
            assert entered.wait(5)
            assert executor.submit(library.library, {}, "title", False, 0).result(timeout=1) == expected
        finally:
            release.set()
        writing.result()
