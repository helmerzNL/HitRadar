"""Bounded, read-only chart calculations and account-owned definitions."""

import json
import re
from contextlib import closing
from datetime import date
from itertools import pairwise
from uuid import uuid4

from charts import key

MAX_EDITIONS = 60
MAX_ENTRIES = 100_000
MAX_SAVED = 50
CALCULATIONS = {"stability", "evolution", "movement", "artists", "report"}
BIG_MOVE = 10  # Rank change from which a move counts as "large" in the automatic report.


class AnalysisProblem(ValueError):
    pass


def identifier(value):
    return isinstance(value, str) and re.fullmatch(r"[a-f0-9]{32}", value) is not None


def integer(value, minimum, maximum):
    return type(value) is int and minimum <= value <= maximum


def validate(value, *, calendar="iso"):
    fields = {
        "version",
        "chart_id",
        "cadence",
        "start",
        "end",
        "calculation",
        "top_n",
        "threshold",
        "limit",
        "track_ids",
        "presentation",
    }
    if not isinstance(value, dict) or set(value) != fields:
        raise AnalysisProblem("definition")
    if (
        type(value["version"]) is not int
        or value["version"] != 1
        or not identifier(value["chart_id"])
        or value["cadence"] not in ("annual", "weekly")
        or not isinstance(value["calculation"], str)
        or value["calculation"] not in CALCULATIONS
        or value["presentation"] not in ("both", "table")
        or not integer(value["top_n"], 1, 100)
        or not integer(value["threshold"], 0, 100)
        or not integer(value["limit"], 1, 50)
    ):
        raise AnalysisProblem("definition")
    for bound in ("start", "end"):
        part = value[bound]
        if not isinstance(part, dict) or set(part) != {"year", "week"}:
            raise AnalysisProblem("definition")
        if not integer(part["year"], 1900, 9999) or not integer(part["week"], 0, 53):
            raise AnalysisProblem("definition")
        if value["cadence"] == "annual":
            if part["week"] != 0:
                raise AnalysisProblem("definition")
        elif calendar == "publisher":
            if part["week"] == 0:
                raise AnalysisProblem("definition")
        else:
            try:
                date.fromisocalendar(part["year"], part["week"], 1)
            except ValueError as error:
                raise AnalysisProblem("definition") from error
    if (value["start"]["year"], value["start"]["week"]) > (value["end"]["year"], value["end"]["week"]):
        raise AnalysisProblem("range")
    tracks = value["track_ids"]
    if (
        not isinstance(tracks, list)
        or len(tracks) > 10
        or any(not identifier(track) for track in tracks)
        or len(set(tracks)) != len(tracks)
        or (value["calculation"] == "evolution" and not tracks)
        or (value["calculation"] != "evolution" and tracks)
    ):
        raise AnalysisProblem("tracks")
    return value


def gap(previous, current, cadence, publisher_years=None):
    if cadence == "annual":
        return current["year"] - previous["year"] - 1
    if publisher_years is not None:
        # Publisher week 53 is a distinct slot, not an alias of next year's ISO week 1.
        weeks = sum(
            53 if year in publisher_years else 52 for year in range(previous["year"], current["year"])
        )
        return weeks + current["week"] - previous["week"] - 1
    first = date.fromisocalendar(previous["year"], previous["week"], 1)
    last = date.fromisocalendar(current["year"], current["week"], 1)
    return (last - first).days // 7 - 1


def report_summary(editions, positions, metadata, d):
    """Automatic overview of one range: movements, steadiness, artists, longevity and churn.

    Only observed ranks inside the top N are used. Adjacent means successive available editions,
    exactly as for the other calculations, so a reported gap still counts as one comparison.
    """
    top, threshold, limit = d["top_n"], d["threshold"], d["limit"]
    labels = [edition["label"] for edition in editions]
    count = len(editions)
    seen = [
        {track: rank for track, rank in positions[edition["id"]].items() if rank <= top}
        for edition in editions
    ]

    def order(track):
        info = metadata[track]
        return (info["artist_key"], info["title"], track)

    def named(track, **values):
        return {
            "track_id": track,
            "artist": metadata[track]["artist"],
            "title": metadata[track]["title"],
            **values,
        }

    appearances = {}
    for index, ranks in enumerate(seen):
        for track, rank in ranks.items():
            appearances.setdefault(track, []).append((index, rank))
    artist_keys = {metadata[track]["artist_key"] for track in appearances}
    sizes = [len(ranks) for ranks in seen]

    moves, steadiness, churn = [], [], []
    for index in range(1, count):
        before, after = seen[index - 1], seen[index]
        common = before.keys() & after.keys()
        deltas = {track: before[track] - after[track] for track in common}
        same = sum(delta == 0 for delta in deltas.values())
        near = sum(0 < abs(delta) <= threshold for delta in deltas.values())
        steadiness.append(
            {
                "from": labels[index - 1],
                "to": labels[index],
                "retained": len(common),
                "same": same,
                "near_same": near,
                "steady_pct": round(100 * (same + near) / len(common), 2) if common else None,
            }
        )
        churn.append(
            {
                "edition": labels[index],
                "size": len(after),
                "new": len(after.keys() - before.keys()),
                "left": len(before.keys() - after.keys()),
                "retained": len(common),
            }
        )
        moves.extend((delta, track, index) for track, delta in deltas.items())

    buckets = {"big_rise": 0, "small_rise": 0, "steady": 0, "small_fall": 0, "big_fall": 0}
    for delta, _, _ in moves:
        if abs(delta) <= threshold:
            buckets["steady"] += 1
        elif abs(delta) >= max(BIG_MOVE, threshold + 1):
            buckets["big_rise" if delta > 0 else "big_fall"] += 1
        else:
            buckets["small_rise" if delta > 0 else "small_fall"] += 1
    unchanged = sum(delta == 0 for delta, _, _ in moves)

    def jumps(rising):
        best = {}
        for delta, track, index in moves:
            if delta and (delta > 0) == rising and abs(delta) > abs(best.get(track, (0,))[0]):
                best[track] = (delta, index)
        ranked = sorted(best.items(), key=lambda item: (-abs(item[1][0]), *order(item[0])))
        return [
            named(
                track,
                change=delta,
                before=seen[index - 1][track],
                after=seen[index][track],
                **{"from": labels[index - 1], "to": labels[index]},
            )
            for track, (delta, index) in ranked[:limit]
        ]

    def net(rising):
        if count < 2:
            return []
        both = [t for t in seen[0] if t in seen[-1] and (seen[0][t] - seen[-1][t] > 0) == rising]
        both = [t for t in both if seen[0][t] != seen[-1][t]]
        both.sort(key=lambda t: (-abs(seen[0][t] - seen[-1][t]), *order(t)))
        return [
            named(t, change=seen[0][t] - seen[-1][t], before=seen[0][t], after=seen[-1][t])
            for t in both[:limit]
        ]

    artists = {}
    for index, ranks in enumerate(seen):
        for track in ranks:
            info = metadata[track]
            group = artists.setdefault(
                info["artist_key"], {"artist": info["artist"], "presence": [0] * count, "tracks": set()}
            )
            group["presence"][index] += 1
            group["tracks"].add(track)
    persistent = sorted(
        artists.items(),
        key=lambda item: (-sum(map(bool, item[1]["presence"])), -len(item[1]["tracks"]), item[0]),
    )
    always = [item for item in persistent if all(item[1]["presence"])] if count > 1 else []
    peak = max(
        (
            (group["presence"][index], key_, index)
            for key_, group in artists.items()
            for index in range(count)
        ),
        key=lambda item: (item[0], -item[2], item[1]),
        default=None,
    )
    pair_moves = {}
    for delta, track, _ in moves:
        pair_moves.setdefault(track, []).append(delta)
    steady_tracks = sorted(
        (
            t
            for t, deltas in pair_moves.items()
            if len(deltas) >= 2 and all(abs(x) <= threshold for x in deltas)
        ),
        key=lambda t: (
            -len(pair_moves[t]),
            sum(rank for _, rank in appearances[t]) / len(appearances[t]),
            *order(t),
        ),
    )

    def run_length(track):
        longest = current = 0
        previous = -2
        for index, _ in appearances[track]:
            current = current + 1 if index == previous + 1 else 1
            longest, previous = max(longest, current), index
        return longest

    def average(track):
        return sum(rank for _, rank in appearances[track]) / len(appearances[track])

    runs = {track: run_length(track) for track in appearances}
    longest = sorted(appearances, key=lambda t: (-runs[t], average(t), *order(t)))[:limit]
    debuts = {}
    for index in range(1, count):
        for track, rank in seen[index].items():
            if track not in seen[index - 1] and rank < debuts.get(track, (top + 1,))[0]:
                debuts[track] = (rank, index)
    number_ones = {}
    for ranks in seen:
        for track, rank in ranks.items():
            if rank == 1:
                number_ones[track] = number_ones.get(track, 0) + 1
    roller = [
        t for t, deltas in pair_moves.items() if len(deltas) >= 2 and any(abs(x) > threshold for x in deltas)
    ]
    roller.sort(key=lambda t: (-sum(map(abs, pair_moves[t])) / len(pair_moves[t]), *order(t)))
    longevity = {}
    for seen_in in appearances.values():
        longevity[len(seen_in)] = longevity.get(len(seen_in), 0) + 1

    def artist_row(item):
        _, group = item
        present = sum(map(bool, group["presence"]))
        return {
            "artist": group["artist"],
            "editions": present,
            "share_pct": round(100 * present / count, 2),
            "tracks": len(group["tracks"]),
            "presence": group["presence"],
        }

    return {
        "labels": labels,
        "overview": {
            "editions": count,
            "tracks": len(appearances),
            "artists": len(artist_keys),
            "average_size": round(sum(sizes) / count, 1),
            "comparisons": len(moves),
            "ever_present": sum(len(ranks) == count for ranks in appearances.values()) if count > 1 else 0,
            "top_n": top,
        },
        "distribution": {
            **buckets,
            "unchanged": unchanged,
            "total": len(moves),
            "big": max(BIG_MOVE, threshold + 1),
        },
        "risers": jumps(True),
        "fallers": jumps(False),
        "net_risers": net(True),
        "net_fallers": net(False),
        "steadiness": steadiness,
        "steady_tracks": {
            "total": len(steady_tracks),
            "rows": [
                named(t, pairs=len(pair_moves[t]), average_rank=round(average(t), 1))
                for t in steady_tracks[:limit]
            ],
        },
        "artists": [artist_row(item) for item in persistent[:limit]],
        "artists_always": {"total": len(always), "names": [item[1]["artist"] for item in always[:limit]]},
        "artist_peak": {
            "artist": artists[peak[1]]["artist"],
            "count": peak[0],
            "edition": labels[peak[2]],
        }
        if peak
        else None,
        "longevity": [{"editions": k, "tracks": longevity.get(k, 0)} for k in range(1, count + 1)],
        "longest_runs": [
            named(t, run=runs[t], editions=len(appearances[t]), average_rank=round(average(t), 1))
            for t in longest
        ],
        "churn": churn,
        "debuts": [
            named(t, position=rank, edition=labels[index])
            for t, (rank, index) in sorted(
                debuts.items(), key=lambda item: (item[1][0], item[1][1], *order(item[0]))
            )[:limit]
        ],
        "number_ones": [
            named(t, editions=n)
            for t, n in sorted(number_ones.items(), key=lambda item: (-item[1], *order(item[0])))[:limit]
        ],
        "volatile": [
            named(
                t,
                pairs=len(pair_moves[t]),
                average_change=round(sum(map(abs, pair_moves[t])) / len(pair_moves[t]), 1),
                best=min(rank for _, rank in appearances[t]),
                worst=max(rank for _, rank in appearances[t]),
            )
            for t in roller[:limit]
        ],
    }


def references(db, definition):
    chart = db.execute(
        """SELECT COALESCE(display_name, name) AS name, name_key FROM charts
           LEFT JOIN chart_details ON charts.id = chart_id WHERE charts.id = ?""",
        (definition["chart_id"],),
    ).fetchone()
    if not chart:
        raise AnalysisProblem("source")
    calendar = "publisher" if chart["name_key"] == "top 40" else "iso"
    validate(definition, calendar=calendar)
    selected = []
    if definition["calculation"] == "evolution":
        ids = definition["track_ids"]
        selected = db.execute(
            f"""SELECT id, artist, title FROM tracks WHERE id IN ({",".join("?" for _ in ids)})
                AND EXISTS (SELECT 1 FROM entries JOIN editions ON editions.id = edition_id
                            WHERE track_id = tracks.id AND chart_id = ?)
                ORDER BY artist_key, title_key, id""",
            (*ids, definition["chart_id"]),
        ).fetchall()
        if len(selected) != len(ids):
            raise AnalysisProblem("tracks")
    return chart["name"], [dict(row) for row in selected], calendar


class Analyses:
    table = "saved_analyses"
    index = "analyses_account"

    def __init__(self, charts, auth):
        self.charts, self.auth = charts, auth

    def validate_definition(self, value):
        return validate(value, calendar="publisher")

    def check_references(self, db, definition):
        return references(db, definition)

    def initialize(self):
        # Stored with accounts, so deleting an account cascades to its definitions.
        with closing(self.auth.connect()) as db, db:
            db.execute(f"""
                CREATE TABLE IF NOT EXISTS {self.table} (
                    id TEXT PRIMARY KEY,
                    account_id TEXT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
                    name TEXT NOT NULL CHECK(length(name) BETWEEN 1 AND 80),
                    definition TEXT NOT NULL CHECK(length(definition) <= 4096)
                )
            """)
            db.execute(f"CREATE INDEX IF NOT EXISTS {self.index} ON {self.table}(account_id)")

    def sources(self):
        with closing(self.charts.connect()) as db:
            rows = db.execute("""
                SELECT charts.id, COALESCE(display_name, name) AS name,
                    CASE WHEN week = 0 THEN 'annual' ELSE 'weekly' END AS cadence,
                    CASE WHEN week = 0 THEN 'annual' WHEN name_key = 'top 40'
                         THEN 'publisher' ELSE 'iso' END AS calendar,
                    COUNT(*) AS editions, MIN(year * 100 + week) AS first,
                    MAX(year * 100 + week) AS last
                FROM charts JOIN editions ON editions.chart_id = charts.id
                LEFT JOIN chart_details ON chart_details.chart_id = charts.id
                GROUP BY charts.id, cadence ORDER BY lower(COALESCE(display_name, name)), cadence LIMIT 401
            """).fetchall()
        if len(rows) > 400:
            raise AnalysisProblem("too_large")
        return [dict(row) for row in rows]

    def latest(self, chart_id, cadence, count):
        """Bounds of the most recent `count` imported editions of one source (annual or weekly)."""
        if (
            not identifier(chart_id)
            or cadence not in ("annual", "weekly")
            or not integer(count, 1, MAX_EDITIONS)
        ):
            raise AnalysisProblem("definition")
        with closing(self.charts.connect()) as db:
            rows = db.execute(
                """SELECT year, week FROM editions WHERE chart_id = ?
                   AND ((? = 'annual' AND week = 0) OR (? = 'weekly' AND week > 0))
                   ORDER BY year DESC, week DESC LIMIT ?""",
                (chart_id, cadence, cadence, count),
            ).fetchall()
        if not rows:
            raise AnalysisProblem("source")
        return {
            "start": {"year": rows[-1]["year"], "week": rows[-1]["week"]},
            "end": {"year": rows[0]["year"], "week": rows[0]["week"]},
            "editions": len(rows),
        }

    def search_tracks(self, chart_id, query):
        with closing(self.charts.connect()) as db:
            return [
                dict(row)
                for row in db.execute(
                    """
                SELECT DISTINCT tracks.id, artist, title FROM tracks
                JOIN entries ON track_id = tracks.id JOIN editions ON editions.id = edition_id
                WHERE chart_id = ? AND (instr(artist_key, ?) > 0 OR instr(title_key, ?) > 0)
                ORDER BY artist_key, title_key LIMIT 20
            """,
                    (chart_id, key(query), key(query)),
                )
            ]

    def run(self, definition):
        # Calendar-specific ISO validation follows the immutable chart import identity.
        d = validate(definition, calendar="publisher")
        with closing(self.charts.connect()) as db:
            db.execute("BEGIN")  # One consistent snapshot, including concurrent imports.
            chart, selected, calendar = references(db, d)
            publisher_years = None
            if calendar == "publisher" and d["cadence"] == "weekly":
                publisher_years = {
                    row["year"]
                    for row in db.execute(
                        "SELECT DISTINCT year FROM editions WHERE chart_id = ? AND week = 53",
                        (d["chart_id"],),
                    )
                }
                publisher_years.update(d[side]["year"] for side in ("start", "end") if d[side]["week"] == 53)
            editions = [
                dict(row)
                for row in db.execute(
                    """
                SELECT id, year, week FROM editions WHERE chart_id = ?
                AND ((? = 'annual' AND week = 0) OR (? = 'weekly' AND week > 0))
                AND (year, week) >= (?, ?) AND (year, week) <= (?, ?)
                ORDER BY year, week LIMIT ?
            """,
                    (
                        d["chart_id"],
                        d["cadence"],
                        d["cadence"],
                        d["start"]["year"],
                        d["start"]["week"],
                        d["end"]["year"],
                        d["end"]["week"],
                        MAX_EDITIONS + 1,
                    ),
                )
            ]
            if len(editions) > MAX_EDITIONS:
                raise AnalysisProblem("too_large")
            result = {
                "definition": d,
                "chart": chart,
                "calendar": "annual" if d["cadence"] == "annual" else calendar,
                "editions": editions,
                "rows": [],
                "gaps": [],
                "boundary_gaps": [],
                "series": selected,
                "empty": not editions,
            }
            if not editions:
                return result
            marks = ",".join("?" for _ in editions)
            records = db.execute(
                f"""
                SELECT edition_id, track_id, MIN(position) AS position, artist, title, artist_key
                FROM entries JOIN tracks ON tracks.id = track_id
                WHERE edition_id IN ({marks})
                GROUP BY edition_id, track_id LIMIT ?
            """,
                (*[edition["id"] for edition in editions], MAX_ENTRIES + 1),
            ).fetchall()
            if len(records) > MAX_ENTRIES:
                raise AnalysisProblem("too_large")
        positions = {edition["id"]: {} for edition in editions}
        metadata = {}
        for row in records:
            positions[row["edition_id"]][row["track_id"]] = row["position"]
            metadata[row["track_id"]] = dict(row)
        for index, edition in enumerate(editions):
            edition["label"] = str(edition["year"]) + (f"-W{edition['week']:02}" if edition["week"] else "")
            edition["missing_before"] = (
                gap(editions[index - 1], edition, d["cadence"], publisher_years) if index else 0
            )
            if edition["missing_before"]:
                result["gaps"].append(
                    {
                        "from": editions[index - 1]["label"],
                        "to": edition["label"],
                        "missing": edition["missing_before"],
                    }
                )
        for side, bound, edition in (("start", d["start"], editions[0]), ("end", d["end"], editions[-1])):
            missing = (
                gap(bound, edition, d["cadence"], publisher_years) + 1
                if side == "start"
                else gap(edition, bound, d["cadence"], publisher_years) + 1
            )
            if missing:
                result["boundary_gaps"].append({"side": side, "missing": missing})
        if d["calculation"] in {"stability", "movement"}:
            for previous, current in pairwise(editions):
                before, after = positions[previous["id"]], positions[current["id"]]
                common = before.keys() & after.keys()
                base = {
                    "from": previous["label"],
                    "to": current["label"],
                    "missing": current["missing_before"],
                }
                if d["calculation"] == "stability":
                    first = {track for track in before if before[track] <= d["top_n"]}
                    last = {track for track in after if after[track] <= d["top_n"]}
                    retained = first & last
                    unchanged = sum(before[t] == after[t] for t in retained)
                    near = sum(0 < abs(before[t] - after[t]) <= d["threshold"] for t in retained)
                    result["rows"].append(
                        {
                            **base,
                            "baseline": len(first),
                            "retained": len(retained),
                            "unchanged": unchanged,
                            "near_same": near,
                            "moved": len(retained) - unchanged - near,
                            "stability_pct": round(100 * (unchanged + near) / len(first), 2)
                            if first
                            else None,
                            "entered_top": len(last - first),
                            "left_top": len(first - last),
                            "left_top_still_chart": len((first - last) & after.keys()),
                            "left_chart": len(first - after.keys()),
                        }
                    )
                else:
                    candidates = [t for t in common if before[t] <= d["top_n"] or after[t] <= d["top_n"]]
                    candidates.sort(
                        key=lambda t: (
                            -abs(before[t] - after[t]),
                            metadata[t]["artist_key"],
                            metadata[t]["title"],
                            t,
                        )
                    )
                    for t in [t for t in candidates if before[t] != after[t]][: d["limit"]]:
                        result["rows"].append(
                            {
                                **base,
                                "track_id": t,
                                "artist": metadata[t]["artist"],
                                "title": metadata[t]["title"],
                                "before": before[t],
                                "after": after[t],
                                "change": before[t] - after[t],
                            }
                        )
        elif d["calculation"] == "report":
            result["report"] = report_summary(editions, positions, metadata, d)
        elif d["calculation"] == "evolution":
            for track in result["series"]:
                for edition in editions:
                    result["rows"].append(
                        {
                            "edition": edition["label"],
                            "track_id": track["id"],
                            "artist": track["artist"],
                            "title": track["title"],
                            "position": positions[edition["id"]].get(track["id"]),
                            "missing": edition["missing_before"],
                        }
                    )
        else:
            for edition in editions:
                artists = {}
                cohort = [t for t, rank in positions[edition["id"]].items() if rank <= d["top_n"]]
                for t in cohort:
                    info = metadata[t]
                    group = artists.setdefault(info["artist_key"], {"artist": info["artist"], "count": 0})
                    group["count"] += 1
                groups = sorted(artists.values(), key=lambda group: (-group["count"], key(group["artist"])))
                for group in groups[: d["limit"]]:
                    result["rows"].append(
                        {
                            "edition": edition["label"],
                            **group,
                            "share_pct": round(100 * group["count"] / len(cohort), 2),
                            "total": len(cohort),
                            "missing": edition["missing_before"],
                        }
                    )
        result["empty"] = not result["rows"] and "report" not in result
        return result

    def saved(self, account_id):
        with closing(self.auth.connect()) as db:
            saved = [
                {"id": row[0], "name": row[1], "definition": json.loads(row[2])}
                for row in db.execute(
                    f"SELECT id, name, definition FROM {self.table} WHERE account_id = ? ORDER BY name, id",
                    (account_id,),
                )
            ]
        ids = {track for item in saved for track in item["definition"].get("track_ids", [])}
        metadata = {}
        if ids:
            with closing(self.charts.connect()) as db:
                metadata = {
                    row["id"]: dict(row)
                    for row in db.execute(
                        f"SELECT id, artist, title FROM tracks WHERE id IN ({','.join('?' for _ in ids)})",
                        list(ids),
                    )
                }
        for item in saved:
            item["tracks"] = [
                metadata[track] for track in item["definition"].get("track_ids", []) if track in metadata
            ]
        return saved

    def save(self, account_id, value, analysis_id=None):
        if not isinstance(value, dict) or set(value) != {"name", "definition"}:
            raise AnalysisProblem("definition")
        name = value["name"]
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 80 or not name.strip().isprintable():
            raise AnalysisProblem("name")
        validated = self.validate_definition(value["definition"])
        with closing(self.charts.connect()) as db:
            self.check_references(db, validated)
        definition = json.dumps(validated, ensure_ascii=False, separators=(",", ":"))
        if len(definition.encode("utf-8")) > 4096:
            raise AnalysisProblem("definition")
        with closing(self.auth.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if analysis_id:
                changed = db.execute(
                    f"UPDATE {self.table} SET name = ?, definition = ? WHERE id = ? AND account_id = ?",
                    (name.strip(), definition, analysis_id, account_id),
                ).rowcount
                if not changed:
                    raise AnalysisProblem("not_found")
            else:
                if (
                    db.execute(
                        f"SELECT COUNT(*) FROM {self.table} WHERE account_id = ?", (account_id,)
                    ).fetchone()[0]
                    >= MAX_SAVED
                ):
                    raise AnalysisProblem("saved_limit")
                analysis_id = uuid4().hex
                db.execute(
                    f"INSERT INTO {self.table} VALUES (?, ?, ?, ?)",
                    (analysis_id, account_id, name.strip(), definition),
                )
        return analysis_id

    def delete(self, account_id, analysis_id):
        with closing(self.auth.connect()) as db, db:
            if not db.execute(
                f"DELETE FROM {self.table} WHERE id = ? AND account_id = ?", (analysis_id, account_id)
            ).rowcount:
                raise AnalysisProblem("not_found")
