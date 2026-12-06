"""Reproducible large-library benchmark; never opens the application's live database."""

import argparse
import asyncio
import json
import math
import os
import platform
import sqlite3
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from charts import Charts

RECORDS = 2_000_000
TRACKS = 100_000
CHARTS = 23


def identifier(number):
    return f"{number:032x}"


def prepare(store, records):
    if store.path.exists():
        raise SystemExit("Benchmark database already exists; use a new path or omit --prepare.")
    store.path.parent.mkdir(parents=True, exist_ok=True)
    store.initialize()
    started = time.perf_counter()
    with closing(store.connect()) as db, db:
        db.executemany(
            "INSERT INTO charts VALUES (?, ?, ?)",
            [(identifier(n), f"Chart {n:02}", f"chart {n:02}") for n in range(CHARTS)],
        )
        db.executemany(
            "INSERT INTO tracks VALUES (?, ?, ?, ?, ?)",
            (
                (
                    identifier(n),
                    f"Artist {n // 20:05}",
                    f"Song {n:06}",
                    f"artist {n // 20:05}",
                    f"song {n:06}",
                )
                for n in range(TRACKS)
            ),
        )
        editions = math.ceil(records / 1000)
        db.executemany(
            "INSERT INTO editions(id, chart_id, year, week) VALUES (?, ?, ?, ?)",
            (
                (
                    identifier(n),
                    identifier(n % CHARTS),
                    1920 + n // CHARTS if n % CHARTS < 3 else 2000 + n // (CHARTS * 53),
                    0 if n % CHARTS < 3 else n // CHARTS % 53 + 1,
                )
                for n in range(editions)
            ),
        )
        # Annual charts need distinct years; weekly charts use publisher-like week numbers.
        # Avoid a different synthetic shape for each implementation.
        db.executemany(
            "INSERT INTO entries VALUES (?, ?, ?, ?)",
            (
                (
                    identifier(n),
                    identifier(n // 1000),
                    n % 1000 + 1,
                    identifier((n * 7919 + (n // 1000) * 17) % TRACKS),
                )
                for n in range(records)
            ),
        )
    return time.perf_counter() - started


def measure(function, repeats):
    samples = []
    result = None
    for _ in range(repeats):
        start = time.perf_counter()
        result = function()
        samples.append(round((time.perf_counter() - start) * 1000, 3))
    ordered = sorted(samples)
    return {
        "first_ms": samples[0],
        "p95_ms": ordered[math.ceil(len(ordered) * 0.95) - 1],
        "samples_ms": samples,
    }, result


def concurrent_import(store):
    rows = []
    for n in range(1000):
        track = n * 7919 % TRACKS
        rows.append({"position": n + 1, "artist": f"Artist {track // 20:05}", "title": f"Song {track:06}"})
    samples = []
    start = time.perf_counter()
    name = "Benchmark concurrent append"
    with ThreadPoolExecutor(max_workers=1) as executor:
        importing = executor.submit(store.save, name, 2030, 0, rows, only_new=True)
        while not importing.done():
            elapsed, result = measure(lambda: store.library({}, "year", True, 0), 2)
            samples.extend(elapsed["samples_ms"])
            assert len(result["rows"]) == 50
        importing.result()
    import_seconds = time.perf_counter() - start
    chart = next(row for row in store.catalog() if row["name"] == name)
    store.delete_chart(chart["id"], {"confirmed": True, "name": name, "editions": 1})
    ordered = sorted(samples)
    return import_seconds, {
        "first_ms": samples[0],
        "p95_ms": ordered[math.ceil(len(ordered) * 0.95) - 1],
        "samples_ms": samples,
    }


async def pages(store, repeats):
    import app
    from auth import Auth

    account = {"id": "benchmark", "name": "Benchmark", "owner": True, "avatar": False}
    with (
        patch.dict(
            os.environ, {"HITRADAR_DATA_DIR": str(store.path.parent), "HITRADAR_ARTIST_LOOKUP": "false"}
        ),
        patch.object(Auth, "account_for_token", return_value=account),
    ):
        instance = app.create_app()
        test_app = instance.test_app()
        test_app.startup_timeout = 120
        async with test_app:
            client = instance.test_client(use_cookies=False)
            headers = {"Cookie": "hitradar-local=benchmark"}
            results = {}
            for name, paths in {
                "artist_content": ["/artist?name=Artist%2000000", "/api/artists/tracks?name=Artist%2000000"],
                "track_content": [f"/track?id={identifier(0)}", f"/api/tracks/{identifier(0)}/stats"],
            }.items():
                samples = []
                for _ in range(repeats):
                    start = time.perf_counter()
                    responses = await asyncio.gather(*(client.get(path, headers=headers) for path in paths))
                    for response in responses:
                        assert response.status_code == 200, (name, response.status_code)
                        await response.get_data()
                    samples.append(round((time.perf_counter() - start) * 1000, 3))
                results[name] = {"first_ms": samples[0], "p95_ms": max(samples), "samples_ms": samples}
            return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--prepare", action="store_true")
    parser.add_argument("--records", type=int, default=RECORDS)
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--enforce", action="store_true")
    args = parser.parse_args()
    if args.database.name != "charts.sqlite3":
        parser.error("Use an isolated benchmark folder with a file named charts.sqlite3.")
    if args.records < 1 or args.repeats < 2:
        parser.error("Use a positive record count and at least two repeats.")
    store = Charts(args.database)
    seed_seconds = prepare(store, args.records) if args.prepare else None
    start = time.perf_counter()
    store.initialize()
    initialize_seconds = time.perf_counter() - start
    with closing(store.connect()) as db:
        counts = {
            table: db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            for table in ("entries", "tracks", "charts", "editions")
        }
        assert counts["entries"] == args.records
        db.execute("ANALYZE")
        db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    scenarios = {
        "library_default": ({}, "year", True, 0),
        "library_title": ({}, "title", False, 0),
        "library_editions": ({}, "editions", True, 0),
        "library_position": ({}, "position", False, 0),
        "library_chart": ({"chart": identifier(5)}, "year", True, 0),
        "library_year": ({"year_from": 2001, "year_to": 2001}, "year", True, 0),
        "library_week": ({"week_from": 10, "week_to": 20}, "year", True, 0),
        "library_week_count": ({"week_from": 10, "week_to": 20}, "editions", True, 0),
        "library_week_year_ascending": ({"week_from": 10, "week_to": 20}, "year", False, 0),
        "library_week_position_descending": ({"week_from": 10, "week_to": 20}, "position", True, 0),
        "library_year_count": ({"year_from": 2001}, "editions", True, 0),
        "library_combined": (
            {"chart": identifier(5), "year_from": 2000, "year_to": 2001, "week_from": 10, "week_to": 20},
            "editions",
            True,
            0,
        ),
        "library_search": ({"q": "Artist 00000 Song"}, "year", True, 0),
        "library_substring": ({"q": "ong 00001"}, "title", False, 0),
        "library_short_search": ({"q": "so"}, "year", True, 0),
        "library_deep_page": ({}, "year", True, 50_000),
    }
    timings = {}
    for name, arguments in scenarios.items():
        print(f"Measuring {name}...", file=sys.stderr, flush=True)
        timings[name], result = measure(lambda arguments=arguments: store.library(*arguments), args.repeats)

        def without_page_cache(arguments=arguments):
            store._library_index.cache.clear()
            return store.library(*arguments)

        uncached, _ = measure(without_page_cache, args.repeats)
        timings[name]["uncached_p95_ms"] = uncached["p95_ms"]
        timings[name]["uncached_samples_ms"] = uncached["samples_ms"]
        assert len(result["rows"]) <= 50
        assert len({row["track_id"] for row in result["rows"]}) == len(result["rows"])
    timings["artist"], artist = measure(lambda: store.artist_tracks("Artist 00000"), args.repeats)
    timings["track"], track = measure(lambda: store.track_stats(identifier(0)), args.repeats)
    timings["catalog"], _ = measure(store.catalog, args.repeats)
    assert len(artist) == 20 and track["editions"] > 0
    timings.update(asyncio.run(pages(store, args.repeats)))
    import_seconds, timings["library_during_import"] = concurrent_import(store)
    output = {
        "date": time.strftime("%Y-%m-%d"),
        "platform": platform.platform(),
        "python": platform.python_version(),
        "sqlite": sqlite3.sqlite_version,
        "counts": counts,
        "seed_seconds": seed_seconds,
        "initialize_seconds": round(initialize_seconds, 3),
        "database_bytes": store.path.stat().st_size,
        "vector_bytes": store._library_index.vectors.data.nbytes,
        "concurrent_import_seconds": round(import_seconds, 3),
        "method": "New SQLite connection per call; first application request and repeated warm reads, not OS-cold I/O.",
        "budgets_ms": {"library_p95": 200, "page_content_p95": 2000},
        "timings": timings,
    }
    text = json.dumps(output, indent=2)
    if args.output:
        args.output.write_text(text + "\n", encoding="utf-8")
    print(text)
    if args.enforce:
        failures = [
            name
            for name, result in timings.items()
            if max(result["p95_ms"], result.get("uncached_p95_ms", 0))
            > (200 if name.startswith("library_") else 2000)
        ]
        if failures:
            raise SystemExit("Latency budget exceeded: " + ", ".join(failures))


if __name__ == "__main__":
    main()
