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
CALCULATIONS = {"stability", "evolution", "movement", "artists"}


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
        result["empty"] = not result["rows"]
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
