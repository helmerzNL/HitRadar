import asyncio
import json
import shutil
import sqlite3
import subprocess
from contextlib import closing
from copy import deepcopy

import pytest

import app
import chart_statistics
from analyses import Analyses, AnalysisProblem
from artists import Lookup
from auth import Auth
from chart_statistics import Statistics, validate
from charts import Charts, key


def definition(metric="artists", filters=None, limit=50):
    return {"version": 1, "metric": metric, "filters": filters or [], "limit": limit, "presentation": "both"}


@pytest.fixture
def engine(tmp_path):
    charts = Charts(tmp_path / "charts.sqlite3")
    charts.initialize()
    Lookup(charts, "test", enabled=False).initialize()
    auth = Auth(tmp_path / "auth.sqlite3", "http://localhost:7272", "localhost", "")
    auth.initialize()
    with closing(auth.connect()) as db, db:
        db.executemany("INSERT INTO accounts VALUES (?, ?, ?, NULL)", [("a", b"a", "A"), ("b", b"b", "B")])
    stats = Statistics(charts, auth)
    stats.initialize()
    for name, year, week, rows in [
        ("Annual", 2024, 0, [(1, "A", "One"), (2, "A", "Two"), (3, "B", "Three"), (4, "A & B", "Duet")]),
        ("Annual", 2025, 0, [(2, "A", "One"), (1, "B", "Three")]),
        ("Weekly", 2025, 1, [(1, "A", "One"), (2, "C", "Four")]),
        ("Weekly", 2025, 3, [(1, "A", "One")]),
        ("Other", 2025, 0, [(1, "C", "Four")]),
    ]:
        charts.save(
            name,
            year,
            week,
            [{"position": position, "artist": artist, "title": title} for position, artist, title in rows],
        )
    with closing(charts.connect()) as db, db:
        for artist, genres in [("A", ["Rock", "rock", "Pop"]), ("B", ["Pop"])]:
            db.execute(
                "INSERT INTO artist_info VALUES (?, 0, ?)",
                (
                    key(artist),
                    json.dumps({"status": "ok", "genres": genres}),
                ),
            )
    return stats


def test_appearances_distinct_counts_collaborations_and_cross_chart_order(engine):
    result = engine.run(definition())
    assert (result["total"], result["tracks"], result["editions"], result["charts"]) == (10, 5, 5, 3)
    assert (result["annual_editions"], result["weekly_editions"]) == (3, 2)
    assert result["rows"][0] == {
        "artist": "A",
        "count": 5,
        "best": 1,
        "tracks": 2,
        "editions": 4,
        "charts": 2,
        "chart_names": ["Annual", "Weekly"],
        "share_pct": 50.0,
    }
    assert next(row for row in result["rows"] if row["artist"] == "A & B")["count"] == 1
    cross = engine.run(definition("cross_charts"))
    assert [row["artist"] for row in cross["rows"]] == ["A", "C"]
    assert cross["rows"][1]["chart_names"] == ["Other", "Weekly"]
    limited = engine.run(definition(limit=1))
    assert limited["rows"][0]["share_pct"] == 50 and limited["groups"] == 4


def test_and_filters_chart_or_year_rank_artist_and_genre(engine):
    sources = {item["name"]: item["id"] for item in engine.sources()}
    blocks = [
        {"type": "charts", "ids": [sources["Annual"], sources["Weekly"]]},
        {"type": "years", "min": 2025, "max": 2025},
        {"type": "positions", "min": 1, "max": 2},
        {"type": "artist", "value": " a "},
        {"type": "genre", "value": " ROCK "},
    ]
    result = engine.run(definition(filters=blocks))
    assert result["total"] == 3 and result["rows"][0]["artist"] == "A"
    assert result["definition"]["filters"] == blocks
    assert engine.run(definition(filters=list(reversed(blocks))))["rows"] == result["rows"]
    single_chart = engine.run(definition("cross_charts", [{"type": "charts", "ids": [sources["Annual"]]}]))
    assert single_chart["empty"] and single_chart["groups"] == 0 and single_chart["total"] == 6
    assert engine.run(definition(filters=[{"type": "artist", "value": "%"}]))["empty"]
    assert engine.run(definition(filters=[{"type": "years", "min": 1900, "max": 1901}]))["empty"]


def test_genre_weights_deduplicated_labels_unknown_and_full_denominator(engine):
    result = engine.run(definition("genres"))
    rows = {row["genre"]: row for row in result["rows"]}
    assert result["known_genres"] == 7 and result["total"] == 10
    assert rows["Rock"]["count"] == 2.5 and rows["Rock"]["share_pct"] == 25
    assert rows["Pop"]["count"] == 4.5 and rows["Pop"]["share_pct"] == 45
    assert rows[None]["count"] == 3 and rows[None]["share_pct"] == 30
    assert sum(row["share_pct"] for row in result["rows"]) == 100
    assert engine.run(definition("genres", limit=1))["rows"][0]["share_pct"] == 45
    filtered = engine.run(definition("genres", [{"type": "genre", "value": "rock"}]))
    assert filtered["total"] == 5 and all(row["share_pct"] == 50 for row in filtered["rows"])
    with closing(engine.charts.connect()) as db, db:
        db.execute("UPDATE artist_info SET payload = 'broken' WHERE artist_key = 'a'")
    with pytest.raises(AnalysisProblem, match="metadata_error"):
        engine.run(definition("genres"))


def test_observation_cap_is_exact_and_rejected_before_genre_filter(engine, monkeypatch):
    monkeypatch.setattr(chart_statistics, "MAX_ENTRIES", 10)
    assert engine.run(definition())["total"] == 10
    monkeypatch.setattr(chart_statistics, "MAX_ENTRIES", 9)
    with pytest.raises(AnalysisProblem, match="too_large"):
        engine.run(definition(filters=[{"type": "genre", "value": "not-present"}]))
    assert engine.run(definition(filters=[{"type": "artist", "value": "A"}]))["total"] == 6


def test_duplicate_track_rows_use_best_rank_before_filtering(engine):
    with closing(engine.charts.connect()) as db, db:
        edition_id, track_id = db.execute(
            "SELECT edition_id, track_id FROM entries WHERE position = 1 LIMIT 1"
        ).fetchone()
        db.execute(
            "INSERT INTO entries (edition_id, track_id, position) VALUES (?, ?, 99)",
            (edition_id, track_id),
        )
    assert engine.run(definition())["total"] == 10
    assert engine.run(definition(filters=[{"type": "positions", "min": 99, "max": 99}]))["empty"]


@pytest.mark.parametrize(
    "change",
    [
        lambda d: d.update(metric=[]),
        lambda d: d.update(metric="sql"),
        lambda d: d.update(version=True),
        lambda d: d.update(limit=0),
        lambda d: d.update(presentation={}),
        lambda d: d.update(filters={}),
        lambda d: d.update(filters=[{"type": []}]),
        lambda d: d.update(filters=[{"type": "artist", "value": " "}]),
        lambda d: d.update(filters=[{"type": "genre", "value": ["rock"]}]),
        lambda d: d.update(filters=[{"type": "charts", "ids": []}]),
        lambda d: d.update(filters=[{"type": "charts", "ids": ["a" * 32, "a" * 32]}]),
        lambda d: d.update(filters=[{"type": "years", "min": True, "max": 2025}]),
        lambda d: d.update(filters=[{"type": "positions", "min": 1, "max": 10001}]),
        lambda d: d.update(filters=[{"type": "years", "min": 2025, "max": 2024}]),
        lambda d: d.update(filters=[{"type": "artist", "value": "A", "sql": "SELECT *"}]),
        lambda d: d.update(filters=[{"type": "artist", "value": "A"}] * 2),
    ],
)
def test_strict_definition_validation(change):
    value = definition()
    change(value)
    with pytest.raises(AnalysisProblem):
        validate(value)


def test_saved_filters_private_ordered_update_delete_cascade_and_limits(engine, monkeypatch):
    blocks = [{"type": "artist", "value": "A"}, {"type": "positions", "min": 1, "max": 3}]
    value = {"name": "My filters", "definition": definition(filters=blocks)}
    saved_id = engine.save("a", value)
    assert engine.saved("b") == []
    assert engine.saved("a")[0]["definition"]["filters"] == blocks
    for function, args in [(engine.save, ("b", value, saved_id)), (engine.delete, ("b", saved_id))]:
        with pytest.raises(AnalysisProblem, match="not_found"):
            function(*args)
    updated = deepcopy(value)
    updated["definition"]["filters"].reverse()
    engine.save("a", updated, saved_id)
    assert engine.saved("a")[0]["definition"] == updated["definition"]
    monkeypatch.setattr("analyses.MAX_SAVED", 1)
    with pytest.raises(AnalysisProblem, match="saved_limit"):
        engine.save("a", value)
    engine.save("a", value, saved_id)
    with pytest.raises(AnalysisProblem, match="source"):
        engine.save(
            "a",
            {
                "name": "Missing",
                "definition": definition(
                    filters=[
                        {"type": "charts", "ids": ["f" * 32]},
                    ]
                ),
            },
        )
    engine.delete("a", saved_id)
    assert engine.saved("a") == []
    engine.save("a", value)
    with closing(engine.auth.connect()) as db, db:
        db.execute("DELETE FROM accounts WHERE id = 'a'")
    assert engine.saved("a") == []


def test_upgrade_preserves_pre_statistics_database_and_matches_committed_schema(engine):
    old = Analyses(engine.charts, engine.auth)
    old.initialize()
    source = next(item for item in engine.sources() if item["name"] == "Annual")
    analysis = {
        "version": 1,
        "chart_id": source["id"],
        "cadence": "annual",
        "start": {"year": 2024, "week": 0},
        "end": {"year": 2025, "week": 0},
        "calculation": "artists",
        "top_n": 25,
        "threshold": 2,
        "limit": 10,
        "track_ids": [],
        "presentation": "both",
    }
    old.save("a", {"name": "Preserved", "definition": analysis})
    with closing(engine.auth.connect()) as db, db:
        db.execute("DROP TABLE saved_statistics")
    engine.initialize()
    engine.initialize()
    assert old.saved("a")[0]["definition"] == analysis
    assert engine.run(definition())["total"] == 10
    expected = sqlite3.connect(":memory:")
    expected.executescript((app.ROOT / "docs/schema/v0.1.49-saved-statistics.sql").read_text())
    with closing(engine.auth.connect()) as actual:
        for name in ("saved_statistics", "statistics_account"):
            assert " ".join(
                actual.execute(
                    "SELECT sql FROM sqlite_master WHERE name = ?",
                    (name,),
                )
                .fetchone()[0]
                .split()
            ) == " ".join(
                expected.execute(
                    "SELECT sql FROM sqlite_master WHERE name = ?",
                    (name,),
                )
                .fetchone()[0]
                .split()
            )
    expected.close()


def test_routes_localization_auth_origin_and_owned_crud(monkeypatch, tmp_path):
    monkeypatch.setenv("HITRADAR_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("HITRADAR_UPDATE_CHECK", "false")

    async def check():
        async with app.create_app().test_app() as instance:
            client = instance.test_client()
            origin = {"Origin": "http://localhost:7272"}
            for path in ("sources", "saved"):
                response = await client.get(f"/api/statistics/{path}")
                assert response.status_code == 401 and response.headers["Cache-Control"] == "no-store"
            assert (
                await client.post("/api/statistics/run", headers=origin, json=definition())
            ).status_code == 401
            auth = Auth(tmp_path / "auth.sqlite3", origin["Origin"], "localhost", "")
            with closing(auth.connect()) as db, db:
                db.executemany(
                    "INSERT INTO accounts VALUES (?, ?, ?, NULL)", [("a", b"a", "A"), ("b", b"b", "B")]
                )
            current = {"id": "a", "name": "A", "owner": False}
            monkeypatch.setattr(Auth, "account_for_token", lambda *_: current)
            charts = Charts(tmp_path / "charts.sqlite3")
            charts.save("Chart", 2025, 0, [{"position": 1, "artist": "A", "title": "One"}])
            for locale in ("nl", "en", "de", "fr", "it", "es"):
                assert app.STATISTICS_MESSAGES[locale].keys() == app.STATISTICS_MESSAGES["en"].keys()
                page = await client.get(f"/statistics?lang={locale}")
                html = await page.get_data(as_text=True)
                assert page.status_code == 200 and page.headers["Cache-Control"] == "no-store"
                assert 'id="statistics-blocks"' in html and 'draggable="true"' in html
                assert app.STATISTICS_MESSAGES[locale]["statistics"] in html and "built-in method" not in html
                assert f'href="/statistics?lang={locale}" aria-current="page"' in html
                assert 'href="/analyze?' in html
            assert (await client.post("/api/statistics/run", json=definition())).status_code == 403
            assert (
                await client.post(
                    "/api/statistics/run", headers={"Origin": "https://wrong"}, json=definition()
                )
            ).status_code == 403
            assert (await client.post("/api/statistics/run", headers=origin, json={})).status_code == 400
            assert (
                await client.post("/api/statistics/run", headers=origin, data=b"x" * 8193)
            ).status_code == 413
            response = await client.post("/api/statistics/run", headers=origin, json=definition())
            assert response.status_code == 200 and (await response.get_json())["total"] == 1
            value = {"name": "Personal", "definition": definition()}
            response = await client.post("/api/statistics/saved", headers=origin, json=value)
            saved_id = await response.get_json()
            assert response.status_code == 200
            current["id"] = "b"
            assert await (await client.get("/api/statistics/saved")).get_json() == []
            assert (
                await client.put(f"/api/statistics/saved/{saved_id}", headers=origin, json=value)
            ).status_code == 404
            assert (
                await client.delete(f"/api/statistics/saved/{saved_id}", headers=origin)
            ).status_code == 404
            current["id"] = "a"
            assert (
                await client.put(f"/api/statistics/saved/{saved_id}", headers=origin, json=value)
            ).status_code == 200
            assert (
                await client.delete(f"/api/statistics/saved/{saved_id}", headers=origin)
            ).status_code == 200
            assert await (await client.get("/api/statistics/saved")).get_json() == []
            monkeypatch.setattr(
                Statistics, "run", lambda *_: (_ for _ in ()).throw(sqlite3.OperationalError())
            )
            response = await client.post("/api/statistics/run", headers=origin, json=definition())
            assert response.status_code == 503 and (await response.get_json())["error"] == "storage"

    asyncio.run(check())


def test_javascript_syntax():
    node = shutil.which("node")
    if node:
        subprocess.run([node, "--check", str(app.ROOT / "static/statistics.js")], check=True)


def test_artist_and_group_metrics_cover_one_or_more_charts(engine):
    by_tracks = engine.run(definition("artist_tracks"))
    assert by_tracks["rows"][0]["artist"] == "A" and by_tracks["rows"][0]["tracks"] == 2

    peak = engine.run(definition("artist_peak"))
    assert [row["best"] for row in peak["rows"]] == sorted(row["best"] for row in peak["rows"])
    assert peak["rows"][-1]["artist"] == "A & B" and peak["rows"][-1]["best"] == 4

    tracks = engine.run(definition("top_tracks", [{"type": "artist", "value": "A"}]))
    assert tracks["rows"][0]["label"] == "A – One"
    assert (tracks["rows"][0]["count"], tracks["rows"][0]["best"], tracks["rows"][0]["charts"]) == (4, 1, 2)
    assert tracks["groups"] == len(tracks["rows"]) == 3

    years = engine.run(definition("by_year"))
    assert [(row["label"], row["count"], row["best"]) for row in years["rows"]] == [
        ("2024", 4, 1),
        ("2025", 6, 1),
    ]
    assert sum(row["share_pct"] for row in years["rows"]) == 100.0

    per_chart = engine.run(definition("by_chart"))
    assert [(row["label"], row["count"], row["editions"]) for row in per_chart["rows"]] == [
        ("Annual", 6, 2),
        ("Weekly", 3, 2),
        ("Other", 1, 1),
    ]
    assert per_chart["rows"][0]["artists"] == 3

    limited = engine.run(definition("by_year", limit=1))
    assert (len(limited["rows"]), limited["groups"]) == (1, 2)
    chart_id = next(iter(engine.sources()))["id"] if hasattr(engine, "sources") else None
    assert chart_id is not None
    one = engine.run(definition("by_chart", [{"type": "charts", "ids": [chart_id]}]))
    assert len(one["rows"]) == 1
