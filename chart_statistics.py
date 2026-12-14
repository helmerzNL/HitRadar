"""Bounded chart statistics with ordered, account-owned AND filter blocks."""

import json
from collections import defaultdict
from contextlib import closing

from analyses import MAX_ENTRIES, Analyses, AnalysisProblem, identifier, integer
from charts import key

ARTIST_METRICS = {"artists", "cross_charts", "artist_tracks", "artist_peak"}
GROUP_METRICS = {"top_tracks", "by_year", "by_chart"}
METRICS = ARTIST_METRICS | GROUP_METRICS | {"genres"}
FILTERS = {"charts", "years", "positions", "artist", "genre"}


def validate(value):
    if not isinstance(value, dict) or set(value) != {"version", "metric", "filters", "limit", "presentation"}:
        raise AnalysisProblem("definition")
    if (
        type(value["version"]) is not int
        or value["version"] != 1
        or not isinstance(value["metric"], str)
        or value["metric"] not in METRICS
        or not integer(value["limit"], 1, 50)
        or not isinstance(value["presentation"], str)
        or value["presentation"] not in {"both", "table"}
        or not isinstance(value["filters"], list)
        or len(value["filters"]) > len(FILTERS)
    ):
        raise AnalysisProblem("definition")
    seen = set()
    for block in value["filters"]:
        if not isinstance(block, dict) or not isinstance(block.get("type"), str):
            raise AnalysisProblem("definition")
        kind = block["type"]
        if kind not in FILTERS or kind in seen:
            raise AnalysisProblem("definition")
        seen.add(kind)
        fields = (
            {"type", "ids"}
            if kind == "charts"
            else ({"type", "min", "max"} if kind in {"years", "positions"} else {"type", "value"})
        )
        if set(block) != fields:
            raise AnalysisProblem("definition")
        if kind == "charts":
            ids = block["ids"]
            if (
                not isinstance(ids, list)
                or not 1 <= len(ids) <= 100
                or any(not identifier(item) for item in ids)
                or len(set(ids)) != len(ids)
            ):
                raise AnalysisProblem("definition")
        elif kind in {"years", "positions"}:
            minimum, maximum = (1900, 9999) if kind == "years" else (1, 10000)
            if not all(integer(block[side], minimum, maximum) for side in ("min", "max")):
                raise AnalysisProblem("definition")
            if block["min"] > block["max"]:
                raise AnalysisProblem("range")
        elif (
            not isinstance(block["value"], str)
            or not 1 <= len(block["value"].strip()) <= 100
            or not block["value"].strip().isprintable()
            or not key(block["value"])
        ):
            raise AnalysisProblem("definition")
    return value


class Statistics(Analyses):
    table = "saved_statistics"
    index = "statistics_account"

    def validate_definition(self, value):
        return validate(value)

    def check_references(self, db, definition):
        for block in definition["filters"]:
            if block["type"] == "charts":
                marks = ",".join("?" for _ in block["ids"])
                count = db.execute(
                    f"SELECT COUNT(*) FROM charts WHERE id IN ({marks})", block["ids"]
                ).fetchone()[0]
                if count != len(block["ids"]):
                    raise AnalysisProblem("source")

    def run(self, definition):
        d = validate(definition)
        filters = {block["type"]: block for block in d["filters"]}
        conditions, parameters = [], []
        if "charts" in filters:
            ids = filters["charts"]["ids"]
            conditions.append(f"editions.chart_id IN ({','.join('?' for _ in ids)})")
            parameters.extend(ids)
        if "years" in filters:
            conditions.append("editions.year BETWEEN ? AND ?")
            parameters.extend(filters["years"][side] for side in ("min", "max"))
        if "artist" in filters:
            conditions.append("instr(tracks.artist_key, ?) > 0")
            parameters.append(key(filters["artist"]["value"]))
        having, rank_parameters = "", []
        if "positions" in filters:
            having = "HAVING MIN(position) BETWEEN ? AND ?"
            rank_parameters = [filters["positions"][side] for side in ("min", "max")]
        with closing(self.charts.connect()) as db:
            db.execute("BEGIN")
            self.check_references(db, d)
            records = db.execute(
                f"""SELECT edition_id, track_id, MIN(position) AS position, artist, tracks.title, tracks.artist_key,
                           editions.chart_id, year, week, artist_info.payload
                    FROM entries JOIN tracks ON tracks.id = track_id
                    JOIN editions ON editions.id = edition_id
                    LEFT JOIN artist_info ON artist_info.artist_key = tracks.artist_key
                    {"WHERE " + " AND ".join(conditions) if conditions else ""}
                    GROUP BY edition_id, track_id {having}
                    ORDER BY year, week, edition_id, tracks.artist_key, track_id LIMIT ?""",
                (*parameters, *rank_parameters, MAX_ENTRIES + 1),
            ).fetchall()
            if len(records) > MAX_ENTRIES:
                raise AnalysisProblem("too_large")
            selected_charts = {record["chart_id"] for record in records}
            chart_names = {
                row["id"]: row["name"]
                for row in db.execute(
                    """SELECT charts.id, COALESCE(display_name, name) AS name FROM charts
                       LEFT JOIN chart_details ON chart_details.chart_id = charts.id"""
                )
                if row["id"] in selected_charts
            }
        metadata = {}
        cohort = []
        for record in records:
            artist_key = record["artist_key"]
            if artist_key not in metadata:
                genres = {}
                if record["payload"]:
                    try:
                        payload = json.loads(record["payload"])
                    except (ValueError, TypeError) as error:
                        raise AnalysisProblem("metadata_error") from error
                    if not isinstance(payload, dict):
                        raise AnalysisProblem("metadata_error")
                    if payload.get("status") == "ok":
                        labels = payload.get("genres", [])
                        if not isinstance(labels, list) or any(
                            not isinstance(label, str) for label in labels
                        ):
                            raise AnalysisProblem("metadata_error")
                        for label in labels:
                            if key(label):
                                genres.setdefault(key(label), label.strip())
                metadata[artist_key] = genres
            genres = metadata[artist_key]
            if "genre" not in filters or key(filters["genre"]["value"]) in genres:
                cohort.append((record, genres))
        result = {
            "definition": d,
            "rows": [],
            "total": len(cohort),
            "artists": len({row["artist_key"] for row, _ in cohort}),
            "tracks": len({row["track_id"] for row, _ in cohort}),
            "editions": len({row["edition_id"] for row, _ in cohort}),
            "charts": len({row["chart_id"] for row, _ in cohort}),
            "annual_editions": len({row["edition_id"] for row, _ in cohort if row["week"] == 0}),
            "weekly_editions": len({row["edition_id"] for row, _ in cohort if row["week"] > 0}),
            "known_genres": sum(bool(genres) for _, genres in cohort),
            "empty": not cohort,
        }
        if d["metric"] == "genres":
            groups = defaultdict(lambda: {"genre": None, "count": 0.0})
            for _, genres in cohort:
                for genre_key, label in (genres or {"": None}).items():
                    group = groups[genre_key]
                    group["genre"] = label
                    group["count"] += 1 / (len(genres) or 1)
            ordered = sorted(groups.items(), key=lambda item: (-item[1]["count"], item[0]))
            result["rows"] = [
                {
                    "genre": group["genre"],
                    "count": round(group["count"], 4),
                    "share_pct": round(100 * group["count"] / len(cohort), 2),
                }
                for _, group in ordered[: d["limit"]]
            ]
            result["groups"] = len(groups)
        elif d["metric"] in GROUP_METRICS:
            groups = {}
            for row, _ in cohort:
                if d["metric"] == "top_tracks":
                    ident = row["track_id"]
                elif d["metric"] == "by_year":
                    ident = row["year"]
                else:
                    ident = row["chart_id"]
                group = groups.setdefault(
                    ident,
                    {
                        "row": row,
                        "count": 0,
                        "best": row["position"],
                        "artists": set(),
                        "tracks": set(),
                        "editions": set(),
                        "charts": set(),
                    },
                )
                group["count"] += 1
                group["best"] = min(group["best"], row["position"])
                group["artists"].add(row["artist_key"])
                group["tracks"].add(row["track_id"])
                group["editions"].add(row["edition_id"])
                group["charts"].add(row["chart_id"])
            if d["metric"] == "by_year":
                ordered = sorted(groups.items(), key=lambda item: item[0])
            elif d["metric"] == "by_chart":
                ordered = sorted(
                    groups.items(), key=lambda item: (-item[1]["count"], chart_names[item[0]], item[0])
                )
            else:
                ordered = sorted(
                    groups.items(),
                    key=lambda item: (
                        -item[1]["count"],
                        item[1]["best"],
                        item[1]["row"]["artist_key"],
                        item[1]["row"]["title"],
                        item[0],
                    ),
                )
            rows = []
            for ident, group in ordered[: d["limit"]]:
                row = group["row"]
                if d["metric"] == "top_tracks":
                    label = f"{row['artist']} – {row['title']}"
                elif d["metric"] == "by_year":
                    label = str(ident)
                else:
                    label = chart_names[ident]
                rows.append(
                    {
                        "label": label,
                        "count": group["count"],
                        "best": group["best"],
                        "artists": len(group["artists"]),
                        "tracks": len(group["tracks"]),
                        "editions": len(group["editions"]),
                        "charts": len(group["charts"]),
                        "chart_names": sorted(chart_names[chart_id] for chart_id in group["charts"]),
                        "share_pct": round(100 * group["count"] / len(cohort), 2),
                    }
                )
            result["rows"] = rows
            result["groups"] = len(groups)
        else:
            groups = {}
            for row, _ in cohort:
                group = groups.setdefault(
                    row["artist_key"],
                    {
                        "artist": row["artist"],
                        "count": 0,
                        "best": row["position"],
                        "tracks": set(),
                        "editions": set(),
                        "charts": set(),
                    },
                )
                group["count"] += 1
                group["best"] = min(group["best"], row["position"])
                group["tracks"].add(row["track_id"])
                group["editions"].add(row["edition_id"])
                group["charts"].add(row["chart_id"])
            candidates = [
                (artist_key, group)
                for artist_key, group in groups.items()
                if d["metric"] != "cross_charts" or len(group["charts"]) >= 2
            ]
            lead = {
                "cross_charts": lambda group: -len(group["charts"]),
                "artist_tracks": lambda group: -len(group["tracks"]),
                "artist_peak": lambda group: group["best"],
            }.get(d["metric"], lambda group: -group["count"])
            candidates.sort(key=lambda item: (lead(item[1]), -item[1]["count"], item[0]))
            result["rows"] = [
                {
                    "artist": group["artist"],
                    "count": group["count"],
                    "best": group["best"],
                    "tracks": len(group["tracks"]),
                    "editions": len(group["editions"]),
                    "charts": len(group["charts"]),
                    "chart_names": sorted(chart_names[chart_id] for chart_id in group["charts"]),
                    "share_pct": round(100 * group["count"] / len(cohort), 2),
                }
                for _, group in candidates[: d["limit"]]
            ]
            result["groups"] = len(candidates)
        result["empty"] = not result["rows"]
        return result
