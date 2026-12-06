import asyncio
import json
import os
import time
from contextlib import ExitStack, closing, nullcontext
from pathlib import Path
from uuid import uuid4

from charts import FILE_LIMIT, ImportProblem, edition_date, edition_fields, import_review_reason, parse_file
from sources import BILLBOARD_ARCHIVE

RETENTION = 7 * 24 * 3600
JOB_LIMIT = 4
ITEM_LIMIT = 60
PAGE_SIZE = 20


class ImportJobs:
    """One server worker; jobs, staged bytes and receipts live in the chart database."""

    def __init__(self, charts, sources, logger, maintenance=None, lookup=None):
        self.charts = charts
        self.sources = sources
        self.logger = logger
        self.stopping = asyncio.Event()
        self.worker = None
        self.lease = None
        self.resources = ExitStack()
        self.maintenance = maintenance
        self.lookup = lookup

    def acquire(self):
        # The serving lifespan owns this lock, not the initialization call.
        self.lease = self.resources.enter_context(
            open(str(self.charts.path) + ".import-lock", "a+b")  # noqa: SIM115
        )
        try:
            if os.name == "nt":
                import msvcrt

                if os.fstat(self.lease.fileno()).st_size == 0:
                    self.lease.write(b"\0")
                    self.lease.flush()
                self.lease.seek(0)
                msvcrt.locking(self.lease.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(self.lease.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            self.resources.close()
            self.lease = None
            raise RuntimeError(
                "Run only one HitRadar process per data directory (import worker lock)."
            ) from error

    def initialize(self):
        if self.lease is None:
            self.acquire()
        with closing(self.charts.connect()) as db, db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS import_jobs (
                    id TEXT PRIMARY KEY, owner TEXT NOT NULL, kind TEXT NOT NULL,
                    state TEXT NOT NULL, created REAL NOT NULL, updated REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS import_items (
                    id TEXT PRIMARY KEY, job TEXT NOT NULL REFERENCES import_jobs(id) ON DELETE CASCADE,
                    ordinal INTEGER NOT NULL, filename TEXT NOT NULL, fields TEXT NOT NULL,
                    source TEXT, content BLOB, state TEXT NOT NULL, result TEXT NOT NULL DEFAULT '{}',
                    UNIQUE(job, ordinal)
                );
                CREATE INDEX IF NOT EXISTS import_item_states ON import_items(job, state, ordinal);
            """)
            db.execute("UPDATE import_items SET state = 'pending' WHERE state = 'running'")
            db.execute("UPDATE import_jobs SET state = 'paused' WHERE state = 'stopping'")
            db.execute("UPDATE import_jobs SET state = 'queued' WHERE state = 'running'")
        self.cleanup()

    def cleanup(self):
        with closing(self.charts.connect()) as db, db:
            db.execute(
                "DELETE FROM import_jobs WHERE state IN ('staging', 'paused', 'completed') AND updated < ?",
                (time.time() - RETENTION,),
            )

    def create(self, owner, kind, items=()):
        self.cleanup()
        identifier = uuid4().hex
        with closing(self.charts.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if (
                db.execute("SELECT COUNT(*) FROM import_jobs").fetchone()[0] >= JOB_LIMIT
                or db.execute(
                    "SELECT 1 FROM import_jobs WHERE owner = ? AND state != 'completed'", (owner,)
                ).fetchone()
            ):
                raise ImportProblem("batch_full")
            now = time.time()
            db.execute(
                "INSERT INTO import_jobs VALUES (?, ?, ?, ?, ?, ?)",
                (identifier, owner, kind, "queued" if kind == "source" else "staging", now, now),
            )
            for ordinal, fields in enumerate(items):
                db.execute(
                    """INSERT INTO import_items(id, job, ordinal, filename, fields, source, content, state)
                    VALUES (?, ?, ?, ?, ?, ?, ?, 'pending')""",
                    (
                        uuid4().hex,
                        identifier,
                        ordinal,
                        (
                            f"{fields['chart']}-{fields['chart_date']}.csv"
                            if fields.get("chart_date")
                            else f"{fields['chart']}-{fields['year']}-{fields['week']}.csv"
                        ),
                        json.dumps({name: value for name, value in fields.items() if name != "content"}),
                        fields["source"],
                        fields.get("content"),
                    ),
                )
        return identifier

    def owned(self, db, owner, identifier):
        row = db.execute(
            "SELECT * FROM import_jobs WHERE id = ? AND owner = ?", (identifier, owner)
        ).fetchone()
        if row is None:
            raise ImportProblem("batch_missing")
        return row

    def stage(self, owner, identifier, filename, fields, content):
        if not content or len(content) > FILE_LIMIT:
            raise ImportProblem("size" if content else "empty")
        filename = filename.replace("\\", "/").split("/")[-1]
        if not 1 <= len(filename) <= 200 or Path(filename).suffix.lower() not in {
            ".csv",
            ".xls",
            ".xlsx",
            ".pdf",
        }:
            raise ImportProblem("format")
        if any(not isinstance(value, str) or len(value) > 100 for value in fields.values()):
            raise ImportProblem("edition")
        with closing(self.charts.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            job = self.owned(db, owner, identifier)
            if job["state"] != "staging" or job["kind"] != "upload":
                raise ImportProblem("batch_state")
            ordinal = db.execute("SELECT COUNT(*) FROM import_items WHERE job = ?", (identifier,)).fetchone()[
                0
            ]
            if ordinal >= ITEM_LIMIT:
                raise ImportProblem("batch_full")
            item = uuid4().hex
            db.execute(
                """INSERT INTO import_items(id, job, ordinal, filename, fields, content, state)
                VALUES (?, ?, ?, ?, ?, ?, 'pending')""",
                (item, identifier, ordinal, filename, json.dumps(fields), content),
            )
            db.execute("UPDATE import_jobs SET updated = ? WHERE id = ?", (time.time(), identifier))
        return item

    def change(self, owner, identifier, action):
        with closing(self.charts.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            job = self.owned(db, owner, identifier)
            state = job["state"]
            if action == "delete":
                if state not in {"staging", "paused", "completed"}:
                    raise ImportProblem("batch_state")
                db.execute("DELETE FROM import_jobs WHERE id = ?", (identifier,))
                return
            if action == "start" and state in {"staging", "paused"}:
                if not db.execute("SELECT 1 FROM import_items WHERE job = ?", (identifier,)).fetchone():
                    raise ImportProblem("empty")
                state = "queued"
            elif action == "stop" and state in {"queued", "running", "stopping"}:
                state = "stopping" if state != "queued" else "paused"
            else:
                raise ImportProblem("batch_state")
            db.execute(
                "UPDATE import_jobs SET state = ?, updated = ? WHERE id = ?", (state, time.time(), identifier)
            )

    def list(self, owner, identifier=None, offset=0):
        self.cleanup()
        with closing(self.charts.connect()) as db:
            db.execute("BEGIN")
            if identifier is not None:
                self.owned(db, owner, identifier)
            jobs = []
            for job in db.execute(
                "SELECT * FROM import_jobs WHERE owner = ? AND (? IS NULL OR id = ?) ORDER BY created",
                (owner, identifier, identifier),
            ):
                items = []
                counts = dict.fromkeys(("saved", "skipped", "review", "failed", "entries"), 0)
                total = 0
                for count in db.execute(
                    """SELECT state, COUNT(*) AS n,
                    SUM(CASE WHEN state = 'saved' THEN json_extract(result, '$.count') ELSE 0 END) AS entries
                    FROM import_items WHERE job = ? GROUP BY state""",
                    (job["id"],),
                ):
                    total += count["n"]
                    if count["state"] in counts:
                        counts[count["state"]] = count["n"]
                    counts["entries"] += count["entries"] or 0
                # Never load staged BLOBs into status responses, including legacy jobs.
                for item in db.execute(
                    """SELECT id, filename, fields, state, result FROM import_items
                    WHERE job = ? ORDER BY ordinal LIMIT ? OFFSET ?""",
                    (job["id"], PAGE_SIZE, offset),
                ):
                    result = json.loads(item["result"])
                    state = item["state"]
                    items.append(
                        {
                            "id": item["id"],
                            "filename": item["filename"],
                            "fields": json.loads(item["fields"]),
                            **result,
                            "state": state,
                        }
                    )
                current = db.execute(
                    "SELECT filename FROM import_items WHERE job = ? AND state = 'running' LIMIT 1",
                    (job["id"],),
                ).fetchone()
                jobs.append(
                    {
                        "id": job["id"],
                        "kind": job["kind"],
                        "state": job["state"],
                        "items": items,
                        "total": total,
                        "offset": offset,
                        "next": offset + PAGE_SIZE if offset + PAGE_SIZE < total else None,
                        "current": current["filename"] if current else None,
                        "done": sum(counts[name] for name in ("saved", "skipped", "review", "failed")),
                        **counts,
                    }
                )
            return jobs

    def review(self, owner, identifier, item_id, action, fields):
        with closing(self.charts.connect()) as db:
            self.owned(db, owner, identifier)
            item = db.execute(
                "SELECT * FROM import_items WHERE job = ? AND id = ? AND state = 'review'",
                (identifier, item_id),
            ).fetchone()
            if item is None:
                raise ImportProblem("batch_missing")
        if item["source"] == "billboard":
            # Source identity and the exact staged snapshot cannot be changed by a review form.
            fields = json.loads(item["fields"])
        chart, year, week = edition_fields(fields)
        chart_date = edition_date(fields, year, week)
        rows = parse_file(item["filename"], item["content"])
        if item["source"] == "billboard" and import_review_reason(chart, week, item["filename"], rows):
            raise ImportProblem("source_layout")
        if action == "save":
            edition = self.charts.save(chart, year, week, rows, import_item=item_id, chart_date=chart_date)
            return {"state": "saved", "edition": edition, "count": len(rows)}
        return {
            "state": "review",
            "count": len(rows),
            "rows": [
                {
                    **row,
                    "chart": chart,
                    "year": year,
                    "week": week,
                    **({"chart_date": chart_date} if chart_date else {}),
                }
                for row in rows[:20]
            ],
        }

    def next_item(self):
        with closing(self.charts.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            job = db.execute(
                "SELECT * FROM import_jobs WHERE state IN ('queued', 'running', 'stopping') ORDER BY created LIMIT 1"
            ).fetchone()
            if job is None:
                return None
            item = db.execute(
                "SELECT * FROM import_items WHERE job = ? AND state = 'pending' ORDER BY ordinal LIMIT 1",
                (job["id"],),
            ).fetchone()
            if item is None or job["state"] == "stopping":
                db.execute(
                    "UPDATE import_jobs SET state = ?, updated = ? WHERE id = ?",
                    ("paused" if item else "completed", time.time(), job["id"]),
                )
                return None
            db.execute(
                "UPDATE import_jobs SET state = 'running', updated = ? WHERE id = ?", (time.time(), job["id"])
            )
            db.execute("UPDATE import_items SET state = 'running' WHERE id = ?", (item["id"],))
            return dict(item)

    def process(self, item):
        fields = json.loads(item["fields"])
        if fields.get("source_error"):
            raise ImportProblem(fields["source_error"])
        try:
            chart, year, week = edition_fields(fields)
        except ImportProblem:
            chart = year = week = None
        if chart is not None and not fields.get("preview_only") and self.charts.exists(chart, year, week):
            return {"state": "skipped", "count": 0}
        content = item["content"]
        chart_date = edition_date(fields, year, week)
        if item["source"] == "billboard":
            if content is None or chart_date is None:
                raise ImportProblem("source_layout")
            data = {"url": BILLBOARD_ARCHIVE}
        elif item["source"]:
            data = self.sources.fetch(item["source"], year, week)
            content = data["content"].encode("utf-8")
            # Keep source previews independently of any browser File objects.
            with closing(self.charts.connect()) as db, db:
                db.execute("UPDATE import_items SET content = ? WHERE id = ?", (content, item["id"]))
        rows = parse_file(item["filename"], content)
        reason = (
            "review_metadata" if chart is None else import_review_reason(chart, week, item["filename"], rows)
        )
        if item["source"] == "billboard" and reason:
            raise ImportProblem("source_layout")
        if fields.get("preview_only"):
            reason = reason or "review_requested"
        if reason:
            return {
                "state": "review",
                "reason": reason,
                "count": len(rows),
                **({"url": data["url"]} if item["source"] else {}),
                "rows": [
                    {
                        **row,
                        **{name: fields[name] for name in ("chart", "year", "week")},
                        **({"chart_date": chart_date} if chart_date else {}),
                    }
                    for row in rows[:20]
                ],
            }
        try:
            edition = self.charts.save(
                chart, year, week, rows, only_new=True, import_item=item["id"], chart_date=chart_date
            )
        except ImportProblem as error:
            if str(error) != "review_existing":
                raise
            return {"state": "skipped", "count": 0}
        return {"state": "saved", "edition": edition, "count": len(rows)}

    def finish(self, item, result):
        with closing(self.charts.connect()) as db, db:
            db.execute(
                """UPDATE import_items SET state = ?, result = ?,
                content = CASE WHEN ? = 'review' THEN content ELSE NULL END WHERE id = ?""",
                (result["state"], json.dumps(result), result["state"], item["id"]),
            )
            pending = db.execute(
                "SELECT 1 FROM import_items WHERE job = ? AND state = 'pending'", (item["job"],)
            ).fetchone()
            db.execute(
                """UPDATE import_jobs SET updated = ?, state = CASE
                WHEN ? = 0 THEN 'completed' WHEN state = 'stopping' THEN 'paused' ELSE state END WHERE id = ?""",
                (time.time(), int(pending is not None), item["job"]),
            )

    async def run(self):
        while not self.stopping.is_set():
            async with self.maintenance.shared() if self.maintenance else nullcontext():
                item = await asyncio.to_thread(self.next_item)
                if item is not None:
                    try:
                        result = await asyncio.to_thread(self.process, item)
                    except ImportProblem as error:
                        self.logger.warning("Background chart import failed: %s", error)
                        result = {"state": "failed", "error": str(error), "row": error.row}
                    except Exception:
                        self.logger.exception("Background chart import failed unexpectedly")
                        result = {"state": "failed", "error": "failure"}
                    await asyncio.to_thread(self.finish, item, result)
                elif self.lookup is not None:
                    await asyncio.to_thread(self.lookup.backfill_one)
            if item is None:
                try:
                    await asyncio.wait_for(self.stopping.wait(), timeout=1)
                except TimeoutError:
                    pass

    def worker_finished(self, task):
        if not task.cancelled() and (error := task.exception()) is not None:
            self.logger.error("Import worker stopped; restart HitRadar", exc_info=error)

    async def shutdown(self):
        self.stopping.set()
        try:
            if self.worker is not None:
                await self.worker
        finally:
            if self.lease is not None:
                self.resources.close()
                self.lease = None
