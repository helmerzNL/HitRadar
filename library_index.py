"""Transactional, rebuildable read models for the track library."""

import json
from collections import OrderedDict
from threading import RLock
from uuid import uuid4

from charts import PAGE_SIZE, key
from library_vectors import LibraryVectors

MIGRATION = "library-index-v1"


class LibraryIndex:
    def __init__(self):
        self.cache = OrderedDict()
        self.lock = RLock()
        self.flights = [RLock() for _ in range(16)]
        self.vectors = LibraryVectors()

    @staticmethod
    def initialize(db):
        db.executescript("""
            CREATE INDEX IF NOT EXISTS entries_track_edition
                ON entries(track_id, edition_id, position);
            CREATE INDEX IF NOT EXISTS tracks_title_artist ON tracks(title_key, artist_key);
            CREATE TABLE IF NOT EXISTS library_state (
                id INTEGER PRIMARY KEY CHECK(id = 1), token TEXT NOT NULL, revision INTEGER NOT NULL,
                facts_revision INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS library_dirty (track_id TEXT PRIMARY KEY);
            CREATE TABLE IF NOT EXISTS library_dirty_editions (edition_id TEXT PRIMARY KEY);
            CREATE TABLE IF NOT EXISTS library_changes (
                revision INTEGER PRIMARY KEY, tracks TEXT NOT NULL, editions TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS track_editions (
                track_id TEXT NOT NULL, edition_id TEXT NOT NULL, chart_id TEXT NOT NULL,
                year INTEGER NOT NULL, week INTEGER NOT NULL, best INTEGER NOT NULL, entries INTEGER NOT NULL,
                track_number INTEGER NOT NULL, chart_number INTEGER NOT NULL, edition_number INTEGER NOT NULL,
                PRIMARY KEY(track_id, edition_id)
            ) WITHOUT ROWID;
            CREATE INDEX IF NOT EXISTS track_editions_edition ON track_editions(edition_id);
            CREATE TABLE IF NOT EXISTS track_summaries (
                scope TEXT NOT NULL, track_id TEXT NOT NULL,
                artist_key TEXT NOT NULL, title_key TEXT NOT NULL,
                editions INTEGER NOT NULL, entries INTEGER NOT NULL, best INTEGER NOT NULL,
                first_year INTEGER NOT NULL, last_year INTEGER NOT NULL,
                PRIMARY KEY(scope, track_id)
            ) WITHOUT ROWID;
            CREATE INDEX IF NOT EXISTS track_summaries_track ON track_summaries(track_id);
            CREATE INDEX IF NOT EXISTS summary_scope_year
                ON track_summaries(scope, last_year DESC, artist_key, title_key, track_id);
            CREATE VIRTUAL TABLE IF NOT EXISTS track_search USING fts5(
                artist_key, title_key, content='tracks', content_rowid='rowid', tokenize='trigram'
            );
            CREATE TRIGGER IF NOT EXISTS library_entry_insert AFTER INSERT ON entries BEGIN
                INSERT INTO library_dirty VALUES (new.track_id) ON CONFLICT DO NOTHING;
                INSERT INTO library_dirty_editions VALUES (new.edition_id) ON CONFLICT DO NOTHING;
            END;
            CREATE TRIGGER IF NOT EXISTS library_entry_delete AFTER DELETE ON entries BEGIN
                INSERT INTO library_dirty VALUES (old.track_id) ON CONFLICT DO NOTHING;
                INSERT INTO library_dirty_editions VALUES (old.edition_id) ON CONFLICT DO NOTHING;
            END;
            CREATE TRIGGER IF NOT EXISTS library_entry_update AFTER UPDATE ON entries BEGIN
                INSERT INTO library_dirty VALUES (old.track_id) ON CONFLICT DO NOTHING;
                INSERT INTO library_dirty VALUES (new.track_id) ON CONFLICT DO NOTHING;
                INSERT INTO library_dirty_editions VALUES (old.edition_id) ON CONFLICT DO NOTHING;
                INSERT INTO library_dirty_editions VALUES (new.edition_id) ON CONFLICT DO NOTHING;
            END;
            CREATE TRIGGER IF NOT EXISTS library_edition_update
            AFTER UPDATE OF chart_id, year, week ON editions BEGIN
                INSERT INTO library_dirty SELECT track_id FROM entries WHERE edition_id = new.id
                    ON CONFLICT DO NOTHING;
                INSERT INTO library_dirty_editions VALUES (new.id) ON CONFLICT DO NOTHING;
            END;
            CREATE TRIGGER IF NOT EXISTS library_track_insert AFTER INSERT ON tracks BEGIN
                INSERT INTO track_search(rowid, artist_key, title_key)
                    VALUES(new.rowid, new.artist_key, new.title_key);
            END;
            CREATE TRIGGER IF NOT EXISTS library_track_delete AFTER DELETE ON tracks BEGIN
                INSERT INTO track_search(track_search, rowid, artist_key, title_key)
                    VALUES('delete', old.rowid, old.artist_key, old.title_key);
                INSERT INTO library_dirty VALUES(old.id) ON CONFLICT DO NOTHING;
            END;
            CREATE TRIGGER IF NOT EXISTS library_track_update AFTER UPDATE ON tracks BEGIN
                INSERT INTO track_search(track_search, rowid, artist_key, title_key)
                    VALUES('delete', old.rowid, old.artist_key, old.title_key);
                INSERT INTO track_search(rowid, artist_key, title_key)
                    VALUES(new.rowid, new.artist_key, new.title_key);
                INSERT INTO library_dirty VALUES(old.id) ON CONFLICT DO NOTHING;
                INSERT INTO library_dirty VALUES(new.id) ON CONFLICT DO NOTHING;
                INSERT INTO library_dirty_editions SELECT edition_id FROM entries WHERE track_id = new.id
                    ON CONFLICT DO NOTHING;
            END;
            CREATE TRIGGER IF NOT EXISTS library_chart_name AFTER UPDATE ON charts BEGIN
                UPDATE library_state SET revision = revision + 1;
            END;
            CREATE TRIGGER IF NOT EXISTS library_chart_details_insert AFTER INSERT ON chart_details BEGIN
                UPDATE library_state SET revision = revision + 1;
            END;
            CREATE TRIGGER IF NOT EXISTS library_chart_details_update AFTER UPDATE ON chart_details BEGIN
                UPDATE library_state SET revision = revision + 1;
            END;
            CREATE TRIGGER IF NOT EXISTS library_chart_details_delete AFTER DELETE ON chart_details BEGIN
                UPDATE library_state SET revision = revision + 1;
            END;
        """)
        for column in ("title_key", "artist_key", "editions", "last_year", "best"):
            for direction in ("ASC", "DESC"):
                db.execute(
                    f"""CREATE INDEX IF NOT EXISTS summary_{column}_{direction.lower()}
                    ON track_summaries(scope, {column} {direction}, artist_key, title_key, track_id)
                    WHERE scope = ''"""
                )
        db.commit()
        with db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("INSERT OR IGNORE INTO library_state VALUES (1, ?, 0, 0)", (uuid4().hex,))
            if not db.execute("SELECT 1 FROM chart_migrations WHERE name = ?", (MIGRATION,)).fetchone():
                db.execute("INSERT OR IGNORE INTO library_dirty SELECT id FROM tracks")
                db.execute("INSERT OR IGNORE INTO library_dirty_editions SELECT id FROM editions")
                db.execute("INSERT INTO track_search(track_search) VALUES('rebuild')")
                db.execute("INSERT INTO chart_migrations VALUES (?)", (MIGRATION,))
            LibraryIndex.refresh(db)
        db.execute("PRAGMA optimize=0x10002")

    @staticmethod
    def refresh(db):
        """Called inside the import/delete transaction, once per batch, not once per entry."""
        if not db.execute("SELECT 1 FROM library_dirty LIMIT 1").fetchone():
            return
        replacing = (
            db.execute(
                """SELECT 1 FROM track_editions
            WHERE edition_id IN (SELECT edition_id FROM library_dirty_editions) LIMIT 1"""
            ).fetchone()
            is not None
        )
        db.execute(
            "DELETE FROM track_editions WHERE edition_id IN (SELECT edition_id FROM library_dirty_editions)"
        )
        db.execute("""
            INSERT INTO track_editions
            SELECT entries.track_id, entries.edition_id, editions.chart_id, editions.year, editions.week,
                MIN(entries.position), COUNT(*), tracks.rowid, charts.rowid, editions.rowid
            FROM library_dirty_editions
            CROSS JOIN entries ON entries.edition_id = library_dirty_editions.edition_id
            JOIN tracks ON tracks.id = entries.track_id
            JOIN editions ON editions.id = entries.edition_id
            JOIN charts ON charts.id = editions.chart_id
            GROUP BY entries.track_id, entries.edition_id
        """)
        if replacing:
            db.execute("DELETE FROM track_summaries WHERE track_id IN (SELECT track_id FROM library_dirty)")
        relation = (
            "library_dirty CROSS JOIN track_editions AS facts USING(track_id)"
            if replacing
            else "library_dirty_editions CROSS JOIN track_editions AS facts USING(edition_id)"
        )
        update = (
            ""
            if replacing
            else """
            ON CONFLICT(scope, track_id) DO UPDATE SET
                editions = track_summaries.editions + excluded.editions,
                entries = track_summaries.entries + excluded.entries,
                best = MIN(track_summaries.best, excluded.best),
                first_year = MIN(track_summaries.first_year, excluded.first_year),
                last_year = MAX(track_summaries.last_year, excluded.last_year)
        """
        )
        db.execute(f"""
            INSERT INTO track_summaries
            SELECT totals.scope, totals.track_id, tracks.artist_key, tracks.title_key,
                totals.editions, totals.entries, totals.best, totals.first_year, totals.last_year
            FROM (
                SELECT '' AS scope, facts.track_id, COUNT(*) AS editions, SUM(entries) AS entries,
                    MIN(best) AS best, MIN(year) AS first_year, MAX(year) AS last_year
                FROM {relation} GROUP BY facts.track_id
                UNION ALL
                SELECT chart_id, facts.track_id, COUNT(*), SUM(entries), MIN(best), MIN(year), MAX(year)
                FROM {relation}
                GROUP BY chart_id, facts.track_id
            ) AS totals JOIN tracks ON tracks.id = totals.track_id WHERE 1
            {update}
        """)
        db.execute("UPDATE library_state SET revision = revision + 1, facts_revision = facts_revision + 1")
        db.execute("""
            INSERT INTO library_changes
            SELECT facts_revision, (SELECT json_group_array(track_id) FROM library_dirty),
                (SELECT json_group_array(edition_id) FROM library_dirty_editions) FROM library_state
        """)
        db.execute("DELETE FROM library_dirty")
        db.execute("DELETE FROM library_dirty_editions")
        db.execute(
            "DELETE FROM library_changes WHERE revision <= (SELECT facts_revision - 16 FROM library_state)"
        )

    def warm(self, db):
        self.vectors.warm(db)

    @staticmethod
    def ready(db):
        if db.execute("SELECT 1 FROM library_dirty LIMIT 1").fetchone():
            with db:
                db.execute("BEGIN IMMEDIATE")
                LibraryIndex.refresh(db)
        # A single read snapshot covers revision, candidates and their summaries.
        db.execute("BEGIN")

    @staticmethod
    def conditions(filters, alias):
        clauses, params = [], []
        for field, column, comparator in (
            ("chart", "chart_id", "="),
            ("year_from", "year", ">="),
            ("year_to", "year", "<="),
            ("week_from", "week", ">="),
            ("week_to", "week", "<="),
        ):
            if field in filters:
                clauses.append(f"{alias}.{column} {comparator} ?")
                params.append(filters[field])
        if "week_from" in filters or "week_to" in filters:
            clauses.append(f"{alias}.week > 0")
        return clauses, params

    @staticmethod
    def search(filters, alias):
        clauses, params = [], []
        words = key(filters.get("q", "")).split()
        indexed = [word for word in words if len(word) >= 3]
        if indexed:
            expression = " AND ".join('"' + word.replace('"', '""') + '"' for word in indexed)
            clauses.append(
                f"""{alias}.track_id IN (
                    SELECT tracks.id FROM track_search JOIN tracks ON tracks.rowid = track_search.rowid
                    WHERE track_search MATCH ?
                )"""
            )
            params.append(expression)
        for word in words:
            clauses.append(f"(instr({alias}.artist_key, ?) > 0 OR instr({alias}.title_key, ?) > 0)")
            params.extend((word, word))
        return clauses, params

    def rows(self, db, filters, sort, descending, offset):
        token, revision = db.execute("SELECT token, revision FROM library_state").fetchone()
        cache_key = (token, revision, tuple(sorted(filters.items())), sort, descending, offset)
        # Single-flight, bounded and instance-local; never cache a failed computation.
        with self.flights[hash(cache_key) % len(self.flights)]:
            with self.lock:
                if cache_key in self.cache:
                    self.cache.move_to_end(cache_key)
                    return self.cache[cache_key]
            rows = self.query(db, filters, sort, descending, offset)
            with self.lock:
                self.cache[cache_key] = rows
                while len(self.cache) > 16:
                    self.cache.popitem(last=False)
            return rows

    def query(self, db, filters, sort, descending, offset):
        ranges, range_params = self.conditions(filters, "f")
        searches, search_params = self.search(filters, "s")
        direction = "DESC" if descending else "ASC"
        scope = filters.get("chart", "")
        ranged = any(field in filters for field in ("year_from", "year_to", "week_from", "week_to"))
        column = {
            "title": "title_key",
            "artist": "artist_key",
            "editions": "editions",
            "year": "last_year",
            "position": "best",
        }[sort]
        candidates = None
        if ranged and sort in {"year", "position", "editions"}:
            candidates = self.vectors.candidates(db, filters, sort, descending, offset, PAGE_SIZE + 1)
        else:
            clauses = ["s.scope = ?", *searches]
            params = [scope, *search_params]
            if ranged:
                clauses.append(
                    "EXISTS (SELECT 1 FROM track_editions f WHERE f.track_id = s.track_id AND "
                    + " AND ".join(ranges)
                    + ")"
                )
                params.extend(range_params)
            candidates = [
                row[0]
                for row in db.execute(
                    f"""SELECT s.track_id FROM track_summaries s WHERE {" AND ".join(clauses)}
                    ORDER BY s.{column} {direction}, s.artist_key, s.title_key, s.track_id LIMIT ? OFFSET ?""",
                    (*params, PAGE_SIZE + 1, offset),
                )
            ]
        if not candidates:
            return []
        rows = db.execute(
            f"""SELECT tracks.id AS track_id, tracks.artist, tracks.title,
                COUNT(*) AS editions, MIN(f.best) AS best, MIN(f.year) AS first_year, MAX(f.year) AS last_year,
                json_group_array(DISTINCT COALESCE(chart_details.display_name, charts.name)) AS charts
            FROM track_editions f JOIN tracks ON tracks.id = f.track_id
            JOIN charts ON charts.id = f.chart_id
            LEFT JOIN chart_details ON chart_details.chart_id = charts.id
            WHERE f.track_id IN (SELECT value FROM json_each(?))
                {"AND " + " AND ".join(ranges) if ranges else ""}
            GROUP BY f.track_id""",
            (json.dumps(candidates), *range_params),
        ).fetchall()
        by_id = {row["track_id"]: dict(row) for row in rows}
        return [by_id[track_id] for track_id in candidates]
