import asyncio
import re
import shutil
import sqlite3
import subprocess
from contextlib import closing
from html import unescape
from pathlib import Path

import pytest

import app
from analyses import Analyses, AnalysisProblem, validate
from auth import Auth
from charts import Charts


def rows(*items):
    return [{"position": position, "artist": artist, "title": title} for position, artist, title in items]


@pytest.fixture
def engine(tmp_path):
    charts = Charts(tmp_path / "charts.sqlite3")
    charts.initialize()
    auth = Auth(tmp_path / "auth.sqlite3", "http://localhost:7272", "localhost", "")
    auth.initialize()
    with closing(auth.connect()) as db, db:
        db.executemany(
            "INSERT INTO accounts VALUES (?, ?, ?, NULL)",
            [("a", b"a", "Synthetic A"), ("b", b"b", "Synthetic B")],
        )
    analyses = Analyses(charts, auth)
    analyses.initialize()
    return analyses


def sample(engine):
    engine.charts.save(
        "Synthetic Chart",
        2022,
        0,
        rows(
            (1, "A", "One"),
            (2, "B", "Two"),
            (3, "C", "Three"),
            (4, "D", "Four"),
            (5, "E", "Five"),
            (6, "F", "Six"),
        ),
    )
    engine.charts.save(
        "Synthetic Chart",
        2023,
        0,
        rows(
            (1, "A", "One"),
            (3, "B", "Two"),
            (6, "C", "Three"),
            (8, "D", "Four"),
            (2, "F", "Six"),
            (4, "G", "Seven"),
        ),
    )
    source = engine.sources()[0]
    return {
        "version": 1,
        "chart_id": source["id"],
        "cadence": "annual",
        "start": {"year": 2022, "week": 0},
        "end": {"year": 2023, "week": 0},
        "calculation": "stability",
        "top_n": 5,
        "threshold": 2,
        "limit": 10,
        "track_ids": [],
        "presentation": "both",
    }


def test_stability_denominator_exclusive_threshold_and_distinct_exits(engine):
    definition = sample(engine)
    row = engine.run(definition)["rows"][0]
    assert row == {
        "from": "2022",
        "to": "2023",
        "missing": 0,
        "baseline": 5,
        "retained": 2,
        "unchanged": 1,
        "near_same": 1,
        "moved": 0,
        "stability_pct": 40.0,
        "entered_top": 2,
        "left_top": 3,
        "left_top_still_chart": 2,
        "left_chart": 1,
    }
    definition["threshold"] = 0
    row = engine.run(definition)["rows"][0]
    assert row["near_same"] == 0 and row["moved"] == 1 and row["stability_pct"] == 20
    definition["top_n"] = 25
    assert engine.run(definition)["rows"][0]["baseline"] == 6  # Observed cohort, not fabricated 25.


def test_movement_signed_sorted_bounded_and_excludes_absences(engine):
    definition = sample(engine)
    definition.update(calculation="movement", limit=2)
    result = engine.run(definition)
    assert [row["change"] for row in result["rows"]] == [-4, 4]
    assert [row["title"] for row in result["rows"]] == ["Four", "Six"]
    assert all(row["before"] and row["after"] for row in result["rows"])


def test_weekly_chronology_iso_year_boundary_gaps_and_inclusive_range(engine):
    for year, week in ((2021, 2), (2020, 53), (2021, 1)):
        engine.charts.save("Weekly", year, week, rows((1, "A", "One")))
    engine.charts.save("Weekly", 2020, 0, rows((1, "Other", "Annual excluded")))
    definition = sample(engine)
    definition.update(
        chart_id=next(s["id"] for s in engine.sources() if s["name"] == "Weekly"),
        cadence="weekly",
        start={"year": 2020, "week": 53},
        end={"year": 2021, "week": 2},
    )
    result = engine.run(definition)
    assert [e["label"] for e in result["editions"]] == ["2020-W53", "2021-W01", "2021-W02"]
    assert not result["gaps"]
    engine.charts.save("Weekly", 2021, 4, rows((2, "A", "One")))
    definition["end"] = {"year": 2021, "week": 5}
    result = engine.run(definition)
    assert result["gaps"] == [{"from": "2021-W02", "to": "2021-W04", "missing": 1}]
    assert result["boundary_gaps"] == [{"side": "end", "missing": 1}]
    assert result["rows"][-1]["missing"] == 1


def test_top40_publisher_week53_keeps_chronology_after_display_rename(engine):
    definition = sample(engine)
    for year, week in ((2021, 52), (2021, 53), (2022, 1)):
        engine.charts.save("Top 40", year, week, rows((1, "Publisher example", "One")))
    source = next(s for s in engine.sources() if s["name"] == "Top 40")
    assert source["calendar"] == "publisher"
    engine.charts.update_chart(source["id"], "Renamed Dutch chart", "", "NL")
    definition.update(
        chart_id=source["id"],
        cadence="weekly",
        start={"year": 2021, "week": 52},
        end={"year": 2022, "week": 1},
    )
    result = engine.run(definition)
    assert result["chart"] == "Renamed Dutch chart" and result["calendar"] == "publisher"
    assert [e["label"] for e in result["editions"]] == ["2021-W52", "2021-W53", "2022-W01"]
    assert result["gaps"] == result["boundary_gaps"] == []
    definition["start"] = {"year": 2021, "week": 53}
    saved_id = engine.save("a", {"name": "Publisher week 53", "definition": definition})
    assert engine.saved("a")[0]["id"] == saved_id
    assert engine.run(definition)["rows"][0]["missing"] == 0
    # Normal 52-week publisher years do not acquire a fake missing 53rd slot.
    for year, week in ((2022, 52), (2023, 1)):
        engine.charts.save("Top 40", year, week, rows((1, "Publisher example", "One")))
    definition.update(start={"year": 2022, "week": 52}, end={"year": 2023, "week": 1})
    assert engine.run(definition)["gaps"] == []
    definition["end"] = {"year": 2022, "week": 53}
    assert engine.run(definition)["boundary_gaps"] == [{"side": "end", "missing": 1}]


def test_other_chart_keeps_strict_iso_validation_on_run_and_save(engine):
    definition = sample(engine)
    definition.update(cadence="weekly", start={"year": 2021, "week": 53}, end={"year": 2022, "week": 1})
    for operation in (
        lambda: engine.run(definition),
        lambda: engine.save("a", {"name": "Invalid ISO week", "definition": definition}),
    ):
        with pytest.raises(AnalysisProblem, match="definition"):
            operation()


def test_evolution_nulls_annual_gaps_and_repeated_track_best_rank(engine):
    definition = sample(engine)
    engine.charts.save("Synthetic Chart", 2025, 0, rows((9, "A", "One"), (2, "A", "One")))
    track = engine.search_tracks(definition["chart_id"], "Five")[0]
    other = engine.search_tracks(definition["chart_id"], "One")[0]
    definition.update(
        calculation="evolution",
        track_ids=[track["id"], other["id"]],
        start={"year": 2021, "week": 0},
        end={"year": 2026, "week": 0},
    )
    result = engine.run(definition)
    assert [r["position"] for r in result["rows"] if r["track_id"] == track["id"]] == [5, None, None]
    assert [r["position"] for r in result["rows"] if r["track_id"] == other["id"]] == [1, 1, 2]
    assert result["gaps"] == [{"from": "2023", "to": "2025", "missing": 1}]
    assert result["boundary_gaps"] == [{"side": "start", "missing": 1}, {"side": "end", "missing": 1}]


def test_artists_uses_full_observed_cohort_and_normalized_credits(engine):
    definition = sample(engine)
    engine.charts.save(
        "Synthetic Chart",
        2024,
        0,
        rows(
            (1, "A & B", "One"),
            (2, "a & b", "Two"),
            (3, "C", "Three"),
            (9, "C", "Outside"),
        ),
    )
    definition.update(
        calculation="artists",
        top_n=5,
        limit=1,
        start={"year": 2024, "week": 0},
        end={"year": 2024, "week": 0},
    )
    result = engine.run(definition)
    assert len(result["rows"]) == 1
    assert result["rows"][0]["count"] == 2
    assert result["rows"][0]["total"] == 3
    assert result["rows"][0]["share_pct"] == 66.67


@pytest.mark.parametrize(
    "field,value",
    [
        ("top_n", True),
        ("top_n", 101),
        ("threshold", -1),
        ("limit", 51),
        ("version", True),
        ("calculation", "release_year"),
        ("calculation", {}),
        ("cadence", ["weekly"]),
        ("presentation", "sql"),
        ("track_ids", [{}]),
        ("chart_id", "x' OR 1=1"),
        ("start", {"year": 2022, "week": 1}),
        ("end", {"year": 2020, "week": 0}),
    ],
)
def test_validation_rejects_unknown_metadata_and_unbounded_settings(engine, field, value):
    definition = sample(engine)
    definition[field] = value
    with pytest.raises(AnalysisProblem):
        validate(definition)


def test_validation_strict_schema_iso_weeks_and_track_limits(engine):
    definition = sample(engine)
    with pytest.raises(AnalysisProblem):
        validate({**definition, "sql": "SELECT * FROM entries"})
    definition.update(cadence="weekly", start={"year": 2021, "week": 53}, end={"year": 2022, "week": 1})
    with pytest.raises(AnalysisProblem):
        validate(definition)
    definition = sample(engine)
    definition["calculation"] = "evolution"
    with pytest.raises(AnalysisProblem, match="tracks"):
        validate(definition)
    definition["track_ids"] = ["a" * 32] * 2
    with pytest.raises(AnalysisProblem, match="tracks"):
        validate(definition)


def test_empty_source_and_resource_bounds(engine, monkeypatch):
    definition = sample(engine)
    definition.update(start={"year": 1990, "week": 0}, end={"year": 1991, "week": 0})
    assert engine.run(definition)["empty"]
    definition = sample(engine)
    monkeypatch.setattr("analyses.MAX_EDITIONS", 1)
    with pytest.raises(AnalysisProblem, match="too_large"):
        engine.run(definition)
    monkeypatch.setattr("analyses.MAX_EDITIONS", 60)
    monkeypatch.setattr("analyses.MAX_ENTRIES", 1)
    with pytest.raises(AnalysisProblem, match="too_large"):
        engine.run(definition)
    definition["chart_id"] = "0" * 32
    with pytest.raises(AnalysisProblem, match="source"):
        engine.run(definition)


def test_saved_personal_crud_cap_and_account_delete_cascade(engine, monkeypatch):
    definition = sample(engine)
    track = engine.search_tracks(definition["chart_id"], "One")[0]
    definition.update(calculation="evolution", track_ids=[track["id"]])
    value = {"name": " Example ", "definition": definition}
    analysis_id = engine.save("a", value)
    assert engine.saved("b") == []
    assert engine.saved("a")[0]["tracks"] == [track]
    assert engine.saved("a")[0]["name"] == "Example"
    for operation in (lambda: engine.save("b", value, analysis_id), lambda: engine.delete("b", analysis_id)):
        with pytest.raises(AnalysisProblem, match="not_found"):
            operation()
    value["name"] = "Updated"
    engine.save("a", value, analysis_id)
    assert engine.saved("a")[0]["name"] == "Updated"
    monkeypatch.setattr("analyses.MAX_SAVED", 1)
    with pytest.raises(AnalysisProblem, match="saved_limit"):
        engine.save("a", value)
    engine.delete("a", analysis_id)
    engine.save("a", value)
    with closing(engine.auth.connect()) as db, db:
        db.execute("DELETE FROM accounts WHERE id = 'a'")
    assert engine.saved("a") == []


def test_nonexistent_and_other_chart_track_references_rejected_even_for_empty_range(engine):
    definition = sample(engine)
    definition.update(
        calculation="evolution",
        track_ids=["0" * 32],
        start={"year": 1990, "week": 0},
        end={"year": 1991, "week": 0},
    )
    with pytest.raises(AnalysisProblem, match="tracks"):
        engine.run(definition)
    with pytest.raises(AnalysisProblem, match="tracks"):
        engine.save("a", {"name": "Invalid reference", "definition": definition})
    engine.charts.save("Other chart", 2020, 0, rows((1, "Outside", "Other")))
    other = next(s["id"] for s in engine.sources() if s["name"] == "Other chart")
    definition["track_ids"] = [engine.search_tracks(other, "Other")[0]["id"]]
    with pytest.raises(AnalysisProblem, match="tracks"):
        engine.run(definition)


def test_upgrade_is_idempotent_preserves_accounts_charts_and_definitions(engine):
    definition = sample(engine)
    analysis_id = engine.save("a", {"name": "Upgrade", "definition": definition})
    engine.auth.initialize()
    engine.charts.initialize()
    engine.initialize()
    assert engine.saved("a")[0]["id"] == analysis_id
    assert len(engine.charts.editions()) == 2
    assert engine.run(definition)["rows"][0]["baseline"] == 5
    with closing(engine.auth.connect()) as db:
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
        schema = db.execute("SELECT sql FROM sqlite_master WHERE name = 'saved_analyses'").fetchone()[0]
    assert "ON DELETE CASCADE" in schema and "length(definition) <= 4096" in schema


def test_existing_database_upgrade_matches_committed_new_schema(tmp_path):
    charts = Charts(tmp_path / "charts.sqlite3")
    charts.initialize()
    charts.save("Legacy synthetic chart", 2020, 0, rows((1, "Legacy example", "One")))
    auth = Auth(tmp_path / "auth.sqlite3", "http://localhost:7272", "localhost", "")
    auth.initialize()
    with closing(auth.connect()) as db, db:
        db.execute("INSERT INTO accounts VALUES ('legacy', ?, 'Synthetic legacy', NULL)", (b"legacy",))
        assert not db.execute("SELECT 1 FROM sqlite_master WHERE name = 'saved_analyses'").fetchone()
    analyses = Analyses(charts, auth)
    analyses.initialize()
    normalize = lambda sql: " ".join(sql.split()).strip(";")
    snapshot = (app.ROOT / "docs/schema/v0.1.45-saved-analyses.sql").read_text()
    expected = [normalize(sql) for sql in snapshot.split(";") if sql.strip()]
    with closing(auth.connect()) as db:
        actual = [
            normalize(db.execute("SELECT sql FROM sqlite_master WHERE name = ?", (name,)).fetchone()[0])
            for name in ("saved_analyses", "analyses_account")
        ]
        assert db.execute("SELECT name FROM accounts WHERE id = 'legacy'").fetchone()[0] == "Synthetic legacy"
    assert actual == expected
    assert charts.editions()[0]["year"] == 2020


def test_ui_literal_elements_and_script_syntax():
    template = (app.ROOT / "templates/analyze.html").read_text()
    script = (app.ROOT / "static/analyze.js").read_text()
    stylesheet = (app.ROOT / "static/style.css").read_text()
    identifiers = set(re.findall(r'id="analysis-([^"]+)"', template))
    assert set(re.findall(r'el\("([^"]+)"\)', script)) <= identifiers
    # DOM text construction, no interpolated user data through HTML/SVG markup.
    assert "innerHTML" not in script and "outerHTML" not in script
    assert 'aria-describedby="metadata-help"' in template
    assert 'id="analysis-form" novalidate' in template
    # The implicit page grid must not inherit the SVG/table's intrinsic minimum width.
    card_rule = re.search(r"\.page > \.analysis\s*\{([^}]+)\}", stylesheet)[1]
    assert "min-width: 0;" in card_rule and "width: 100%;" in card_rule
    region_rule = re.search(r"#analysis-graph, #analysis-table\s*\{([^}]+)\}", stylesheet)[1]
    assert all(
        rule in region_rule
        for rule in (
            "min-width: 0;",
            "width: 100%;",
            "max-width: 100%;",
            "overflow-x: auto;",
        )
    )
    report_script = (app.ROOT / "static/analyze_report.js").read_text()
    assert "innerHTML" not in report_script and "outerHTML" not in report_script
    assert "style:" not in report_script  # inline styles are blocked by the Content Security Policy
    for identifier in ("report", "export-png", "export-csv", "export-link", "last-apply", "last-count"):
        assert f'id="analysis-{identifier}"' in template
    node = shutil.which("node")
    if node:
        for name in ("analyze.js", "analyze_report.js", "analyze_pdf.js"):
            subprocess.run([node, "--check", str(Path(app.__file__).parent / "static" / name)], check=True)


def test_routes_auth_origin_crud_payload_cache_and_locales(monkeypatch, tmp_path):
    monkeypatch.setenv("HITRADAR_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("HITRADAR_UPDATE_CHECK", "false")

    async def check():
        instance = app.create_app()
        await instance.startup()
        client = instance.test_client()
        for url in ("/api/analyze/sources", "/api/analyze/saved", "/api/analyze/tracks"):
            response = await client.get(url)
            assert response.status_code == 401
            assert response.headers["Cache-Control"] == "no-store"
        origin = {"Origin": "http://localhost:7272"}
        assert (await client.post("/api/analyze/run", headers=origin, json={})).status_code == 401
        auth = Auth(tmp_path / "auth.sqlite3", origin["Origin"], "localhost", "")
        with closing(auth.connect()) as db, db:
            db.executemany(
                "INSERT INTO accounts VALUES (?, ?, ?, NULL)",
                [("a", b"a", "Synthetic A"), ("b", b"b", "Synthetic B")],
            )
        current = {"id": "a", "name": "Synthetic A", "avatar": False, "owner": False}
        monkeypatch.setattr(Auth, "account_for_token", lambda *_: current)
        engine = Analyses(Charts(tmp_path / "charts.sqlite3"), auth)
        definition = sample(engine)
        for locale in ("nl", "en", "it", "fr", "de", "es"):
            assert app.ANALYSIS_MESSAGES[locale].keys() == app.ANALYSIS_MESSAGES["en"].keys()
            page = await client.get(f"/analyze?lang={locale}")
            html = await page.get_data(as_text=True)
            assert page.headers["Cache-Control"] == "no-store"
            assert 'id="analysis-form"' in html and 'draggable="true"' in html
            assert 'aria-current="page"' in html and app.ANALYSIS_MESSAGES[locale]["metadata"] in html
            update_label = re.search(r'<button[^>]+id="analysis-update"[^>]*>(.*?)</button>', html)
            assert update_label is not None
            assert unescape(update_label[1]) == app.ANALYSIS_MESSAGES[locale]["update"]
            assert "built-in method" not in html
            assert 'href="/import' not in html
        assert (await client.post("/api/analyze/run", json=definition)).status_code == 403
        assert (
            await client.post("/api/analyze/run", headers={"Origin": "https://wrong"}, json=definition)
        ).status_code == 403
        for value in ({}, None, {"calculation": "release_year"}):
            response = await client.post("/api/analyze/run", headers=origin, json=value)
            assert response.status_code == 400
        oversized = await client.post(
            "/api/analyze/run", headers={**origin, "Content-Type": "application/json"}, data=b"x" * 8193
        )
        assert oversized.status_code == 413
        result = await client.post("/api/analyze/run", headers=origin, json=definition)
        assert result.status_code == 200 and result.headers["Cache-Control"] == "no-store"
        assert (await result.get_json())["rows"][0]["stability_pct"] == 40
        sources = await (await client.get("/api/analyze/sources")).get_json()
        assert sources[0]["editions"] == 2
        found = await client.get(f"/api/analyze/tracks?chart_id={definition['chart_id']}&q=One")
        assert len(await found.get_json()) == 1
        value = {"name": "Personal", "definition": definition}
        created = await client.post("/api/analyze/saved", headers=origin, json=value)
        analysis_id = await created.get_json()
        assert created.status_code == 200
        current["id"] = "b"
        assert await (await client.get("/api/analyze/saved")).get_json() == []
        assert (
            await client.put(f"/api/analyze/saved/{analysis_id}", headers=origin, json=value)
        ).status_code == 404
        assert (await client.delete(f"/api/analyze/saved/{analysis_id}", headers=origin)).status_code == 404
        current["id"] = "a"
        assert (
            await client.put(f"/api/analyze/saved/{analysis_id}", headers=origin, json=value)
        ).status_code == 200
        assert (await client.delete(f"/api/analyze/saved/{analysis_id}", headers=origin)).status_code == 200
        assert await (await client.get("/api/analyze/saved")).get_json() == []
        monkeypatch.setattr(Analyses, "run", lambda *_: (_ for _ in ()).throw(sqlite3.OperationalError()))
        error = await client.post("/api/analyze/run", headers=origin, json=definition)
        assert error.status_code == 503 and (await error.get_json())["error"] == "storage"
        await instance.shutdown()

    asyncio.run(check())


def test_import_only_in_charts_header_and_owner_enforced(monkeypatch, tmp_path):
    monkeypatch.setenv("HITRADAR_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("HITRADAR_UPDATE_CHECK", "false")

    async def check():
        instance = app.create_app()
        await instance.startup()
        client = instance.test_client()
        account = {"id": "owner", "name": "Synthetic", "avatar": False, "owner": True}
        monkeypatch.setattr(Auth, "account_for_token", lambda *_: account)
        library = await (await client.get("/")).get_data(as_text=True)
        assert 'href="/import' not in library
        html = await (await client.get("/charts")).get_data(as_text=True)
        assert 'href="/import' in html.split('id="chart-catalog-title"')[1]
        assert 'href="/import' not in html.split('<nav class="sidenav"')[1].split("</nav>")[0]
        assert (await client.get("/import")).status_code == 200
        account["owner"] = False
        assert (await client.get("/import")).status_code == 403
        await instance.shutdown()

    asyncio.run(check())


def report_chart(engine):
    editions = [
        rows((1, "A", "One"), (2, "B", "Two"), (3, "C", "Three"), (4, "D", "Four")),
        rows((1, "A", "One"), (3, "B", "Two"), (14, "C", "Three"), (2, "E", "Five")),
        rows((2, "A", "One"), (1, "E", "Five"), (4, "B", "Two"), (30, "C", "Three")),
    ]
    for year, entries in zip((2020, 2021, 2022), editions, strict=True):
        engine.charts.save("Report Chart", year, 0, entries)
    definition = sample(engine)
    definition.update(
        chart_id=next(s["id"] for s in engine.sources() if s["name"] == "Report Chart"),
        start={"year": 2020, "week": 0},
        end={"year": 2022, "week": 0},
        calculation="report",
        top_n=100,
        threshold=2,
        limit=5,
    )
    return definition


def test_report_movements_steadiness_artists_and_churn(engine):
    result = engine.run(report_chart(engine))
    report = result["report"]
    assert result["rows"] == [] and result["empty"] is False
    assert report["labels"] == ["2020", "2021", "2022"]
    assert report["overview"] == {
        "editions": 3,
        "tracks": 5,
        "artists": 5,
        "average_size": 4.0,
        "comparisons": 7,
        "ever_present": 3,
        "top_n": 100,
    }
    # C falls 3→14 (-11) and 14→30 (-16); the other moves stay within the two-position threshold.
    assert report["distribution"] == {
        "big_rise": 0,
        "small_rise": 0,
        "steady": 5,
        "small_fall": 0,
        "big_fall": 2,
        "unchanged": 1,
        "total": 7,
        "big": 10,
    }
    assert [row["title"] for row in report["fallers"]][:1] == ["Three"]
    assert report["fallers"][0]["change"] == -16 and report["fallers"][0]["after"] == 30
    assert report["net_fallers"][0]["change"] == -27
    assert [row["steady_pct"] for row in report["steadiness"]] == [66.67, 75.0]
    assert report["churn"][0] == {"edition": "2021", "size": 4, "new": 1, "left": 1, "retained": 3}
    assert report["debuts"][0]["title"] == "Five" and report["debuts"][0]["position"] == 2
    assert report["artists"][0]["editions"] == 3 and len(report["artists"][0]["presence"]) == 3
    assert report["artists_always"]["total"] == 3
    assert report["longevity"] == [
        {"editions": 1, "tracks": 1},
        {"editions": 2, "tracks": 1},
        {"editions": 3, "tracks": 3},
    ]
    assert {row["title"] for row in report["number_ones"]} == {"One", "Five"}
    assert report["steady_tracks"]["total"] == 2  # One and Two never move more than the threshold.


def test_report_respects_top_n_and_single_edition_and_empty_range(engine):
    definition = report_chart(engine)
    definition["top_n"] = 3
    report = engine.run(definition)["report"]
    # Only ranks 1–3 are observed, so Four (rank 4) and the lower ranks never appear.
    assert report["overview"]["tracks"] == 4 and "Four" not in str(report["longest_runs"])
    definition["end"] = definition["start"]
    single = engine.run(definition)["report"]
    assert single["distribution"]["total"] == 0 and single["churn"] == [] and single["risers"] == []
    assert single["artists_always"]["total"] == 0
    definition.update(start={"year": 1950, "week": 0}, end={"year": 1951, "week": 0})
    assert engine.run(definition)["empty"] is True


def test_report_definition_validation_and_latest_editions(engine):
    definition = report_chart(engine)
    assert validate({**definition, "track_ids": []}, calendar="publisher")["calculation"] == "report"
    with pytest.raises(AnalysisProblem):
        validate({**definition, "track_ids": ["a" * 32]}, calendar="publisher")
    bounds = engine.latest(definition["chart_id"], "annual", 2)
    assert bounds == {"start": {"year": 2021, "week": 0}, "end": {"year": 2022, "week": 0}, "editions": 2}
    assert engine.latest(definition["chart_id"], "annual", 60)["editions"] == 3
    for bad in (0, 61, True, "2"):
        with pytest.raises(AnalysisProblem):
            engine.latest(definition["chart_id"], "annual", bad)
    with pytest.raises(AnalysisProblem):
        engine.latest(definition["chart_id"], "weekly", 3)
