"""Compact, revisioned columns for broad filtered aggregate sorts."""

import json
from threading import RLock

import numpy as np

DTYPE = np.dtype(
    [
        ("track", "<i8"),
        ("chart", "<i8"),
        ("edition", "<i8"),
        ("year", "<i2"),
        ("week", "u1"),
        ("best", "<u2"),
    ]
)


class LibraryVectors:
    def __init__(self):
        self.state = None
        self.data = np.empty(0, dtype=DTYPE)
        self.labels = {}
        self.numbers = {}
        self.order = np.empty(0, dtype=np.int64)
        self.charts = {}
        self.editions = {}
        self.keys = {}
        self.lock = RLock()
        self.previous = None

    @staticmethod
    def columns(db, changed=None):
        rows = db.execute(
            """SELECT track_number, chart_number, edition_number, year, week, best FROM track_editions"""
            + (" WHERE edition_id IN (SELECT value FROM json_each(?))" if changed is not None else ""),
            (json.dumps(changed),) if changed is not None else (),
        )
        return np.fromiter((tuple(row) for row in rows), dtype=DTYPE)

    def warm(self, db):
        with self.lock:
            self._warm(db)

    def _warm(self, db):
        token, revision = db.execute("SELECT token, facts_revision FROM library_state").fetchone()
        if self.state == (token, revision):
            return
        changes = []
        if self.state is not None and self.state[0] == token:
            changes = db.execute(
                "SELECT revision, tracks, editions FROM library_changes WHERE revision > ? ORDER BY revision",
                (self.state[1],),
            ).fetchall()
        if changes and changes[0]["revision"] == self.state[1] + 1 and changes[-1]["revision"] == revision:
            changed = sorted({edition for row in changes for edition in json.loads(row["editions"])})
            numbers = [self.editions[edition] for edition in changed if edition in self.editions]
            data = np.concatenate(
                (self.data[~np.isin(self.data["edition"], numbers)], self.columns(db, changed))
            )
            track_ids = sorted({track for row in changes for track in json.loads(row["tracks"])})
            updated = db.execute(
                """SELECT rowid, id, artist_key, title_key FROM tracks
                WHERE id IN (SELECT value FROM json_each(?))""",
                (json.dumps(track_ids),),
            ).fetchall()
            reordered = any(self.keys.get(row[0]) != (row[2], row[3], row[1]) for row in updated)
            existing = {row[1] for row in updated}
            reordered |= any(track not in existing for track in track_ids)
        else:
            data = self.columns(db)
            reordered = True
        labels, numbers, order, keys = self.labels, self.numbers, self.order, self.keys
        if reordered:
            tracks = db.execute(
                "SELECT rowid, id, artist_key, title_key FROM tracks ORDER BY artist_key, title_key, id"
            ).fetchall()
            labels = {row[0]: row[1] for row in tracks}
            numbers = {row[1]: row[0] for row in tracks}
            keys = {row[0]: (row[2], row[3], row[1]) for row in tracks}
            order = np.fromiter(labels, dtype=np.int64)
        charts = dict(db.execute("SELECT id, rowid FROM charts"))
        editions = dict(db.execute("SELECT id, rowid FROM editions"))
        # Publish only after a complete snapshot succeeds. Existing readers never see
        # partially updated columns, and a restored token forces a complete reload.
        self.previous = (self.state, self.data, self.labels, self.numbers, self.order, self.charts)
        self.data, self.labels, self.numbers, self.order, self.charts = data, labels, numbers, order, charts
        self.editions, self.keys = editions, keys
        self.state = (token, revision)

    def candidates(self, db, filters, sort, descending, offset, limit):
        state = tuple(db.execute("SELECT token, facts_revision FROM library_state").fetchone())
        with self.lock:
            if self.previous is not None and self.previous[0] == state:
                _, data, labels, numbers, order, charts = self.previous
            else:
                self._warm(db)
                data, labels, numbers, order, charts = (
                    self.data,
                    self.labels,
                    self.numbers,
                    self.order,
                    self.charts,
                )
        mask = np.ones(len(data), dtype=bool)
        if "chart" in filters:
            mask &= data["chart"] == charts.get(filters["chart"], -1)
        for name, column, comparator in (
            ("year_from", "year", np.greater_equal),
            ("year_to", "year", np.less_equal),
            ("week_from", "week", np.greater_equal),
            ("week_to", "week", np.less_equal),
        ):
            if name in filters:
                mask &= comparator(data[column], filters[name])
        if "week_from" in filters or "week_to" in filters:
            mask &= data["week"] > 0
        if filters.get("q"):
            # Search remains SQLite's exact normalized substring contract.
            from library_index import LibraryIndex

            clauses, params = LibraryIndex.search(filters, "s")
            matched = [
                numbers[row[0]]
                for row in db.execute(
                    f"SELECT track_id FROM track_summaries s WHERE s.scope = '' AND {' AND '.join(clauses)}",
                    params,
                )
            ]
            mask &= np.isin(data["track"], matched)
        selected = data[mask]
        if not len(selected):
            return []
        track_numbers = selected["track"]
        size = max(labels, default=0) + 1
        counts = np.bincount(track_numbers, minlength=size)
        if sort == "editions":
            metric = counts
        elif sort == "year":
            metric = np.zeros(size, dtype=np.int64)
            np.maximum.at(metric, track_numbers, selected["year"])
        else:
            metric = np.full(size, 65535, dtype=np.int64)
            np.minimum.at(metric, track_numbers, selected["best"])
        visible = order[counts[order] > 0]
        values = -metric[visible] if descending else metric[visible]
        ranked = visible[np.argsort(values, kind="stable")][offset : offset + limit]
        return [labels[int(number)] for number in ranked]
