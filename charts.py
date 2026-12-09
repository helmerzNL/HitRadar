import csv
import io
import json
import re
import sqlite3
import unicodedata
from contextlib import closing
from datetime import date
from pathlib import Path
from uuid import uuid4
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile, ZipFile

import xlrd
from defusedxml.common import DefusedXmlException
from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException
from pypdf import PdfReader
from pypdf.errors import PyPdfError

FILE_LIMIT = 4 * 1024 * 1024
ROW_LIMIT = 10_000
PAGE_SIZE = 50
LABELS = (
    "universal(?: music)?|sony music|warner music|because music|flying dog records|thirty knots|8ball music"
    "|armada music|cloud 9|make the girls dance|nrgy music|eigen beheer|gamma"
)
ALIASES = (
    {"position", "positie", "notering", "rank", "pos", "plaats", "posizione", "rang", "platz", "posición"},
    {
        "artist",
        "artiest",
        "artiesten",
        "artiestnaam",
        "uitvoerende",
        "performer",
        "artista",
        "artiste",
        "interpret",
    },
    {"title", "titel", "track", "nummer", "song", "titolo", "titre", "título"},
)
GROUP_NAMES = (
    "Earth, Wind & Fire",
    "Earth Wind & Fire",
    "Simon & Garfunkel",
    "Hall & Oates",
    "Daryl Hall & John Oates",
    "Kool & The Gang",
    "KC & The Sunshine Band",
    "Florence + The Machine",
    "Mumford & Sons",
    "Mike & The Mechanics",
    "Tom Petty & The Heartbreakers",
    "Huey Lewis & The News",
    "Crosby, Stills, Nash & Young",
    "Crosby, Stills & Nash",
    "Peter, Paul & Mary",
    "Emerson, Lake & Palmer",
    "Blood, Sweat & Tears",
    "Dave Dee, Dozy, Beaky, Mick & Tich",
    "Nick Cave & The Bad Seeds",
    "Of Monsters & Men",
    "Years & Years",
    "Belle & Sebastian",
    "Sly & The Family Stone",
    "Bob Marley & The Wailers",
    "Echo & The Bunnymen",
    "Derek & The Dominos",
    "Suzan & Freek",
    "Nick & Simon",
    "Acda & De Munnik",
    "Veldhuis & Kemper",
)
GROUP_CREDIT = re.compile(
    r"(?<!\w)(?:"
    + "|".join("(?:&|and)".join(re.escape(part) for part in name.split("&")) for name in GROUP_NAMES)
    + r")(?!\w)",
    re.IGNORECASE,
)
ARTIST_SEPARATOR = re.compile(
    r"\s*,\s*(?:(?:and|&)\s+)?|\s+(?:feat\.?|ft\.?|featuring|with|and|vs\.?)\s+"
    r"|\s*[&+]\s*|\s+/\s+",
    re.IGNORECASE,
)
# Change this marker when parsing rules need to be reapplied to stored credits.
ARTIST_CREDIT_MIGRATION = "artist-credit-commas-v1"


class ImportProblem(ValueError):
    def __init__(self, code, row=None):
        super().__init__(code)
        self.row = row


def key(text):
    return " ".join(unicodedata.normalize("NFC", text).casefold().split())


def split_artists(credit):
    credit = " ".join(unicodedata.normalize("NFC", credit).split())
    groups = [match.span() for match in GROUP_CREDIT.finditer(credit)]
    names, seen, start = [], set(), 0
    for separator in ARTIST_SEPARATOR.finditer(credit):
        if any(low <= separator.start() < high or low < separator.end() <= high for low, high in groups):
            continue
        name = credit[start : separator.start()].strip()
        if not name:
            return [credit]
        if key(name) not in seen:
            names.append(name)
            seen.add(key(name))
        start = separator.end()
    name = credit[start:].strip()
    if not name:
        return [credit]
    if key(name) not in seen:
        names.append(name)
    return names


def spreadsheet(data, suffix):
    if suffix == ".xlsx":
        stream = io.BytesIO(data)
        with ZipFile(stream) as archive:
            parts = archive.infolist()
            if len(parts) > 1024 or sum(part.file_size for part in parts) > 64 * 1024 * 1024:
                raise ImportProblem("size")
        stream.seek(0)
        book = load_workbook(stream, read_only=True, data_only=True, keep_links=False)
        try:
            if not book.worksheets:
                raise ImportProblem("empty")
            sheet = book.worksheets[0]
            sheet.reset_dimensions()
            for index, row in enumerate(sheet.iter_rows(max_col=128, values_only=True)):
                if index > ROW_LIMIT:
                    raise ImportProblem("too_many")
                yield ["" if value is None else value for value in row]
        finally:
            book.close()
        return
    if suffix == ".xls":
        book = xlrd.open_workbook(file_contents=data, on_demand=True)
        try:
            sheet = book.sheet_by_index(0)
            for index in range(sheet.nrows):
                yield sheet.row_values(index)
        finally:
            book.release_resources()
        return
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("cp1252")
    first = next((line for line in text.splitlines() if line.strip()), "")
    separator = max((",", ";", "\t"), key=first.count)
    yield from csv.reader(io.StringIO(text, newline=""), delimiter=separator, strict=True)


def top40_segments(page):
    segments, state = [], {"x": 0.0, "y": 0.0, "scale": 1.0}

    def text(value):
        if isinstance(value, bytes):
            return value.decode("cp1252", "replace")
        if isinstance(value, list):
            return "".join(text(item) for item in value if isinstance(item, (bytes, str)))
        return str(value)

    def visit(operator, args, cm, tm):
        if operator == b"Tm":
            state.update(x=float(args[4]), y=float(args[5]), scale=float(args[0]))
        elif operator == b"Td":
            state["x"] += float(args[0]) * state["scale"]
            state["y"] += float(args[1]) * state["scale"]
        elif operator in (b"Tj", b"TJ"):
            value = text(args[0]).strip()
            if value:
                segments.append((state["y"] * cm[3] + cm[5], state["x"] * cm[0] + cm[4], value))

    page.extract_text(visitor_operand_before=visit)
    return segments


def top40_rows(page):
    segments = top40_segments(page)
    headers = {}
    for y, x, value in segments:
        headers.setdefault(value, []).append((y, x))
    starts = sorted(x for _, x in headers.get("Deze", []))
    if len(starts) != 2 or any(len(headers.get(name, [])) < 2 for name in ("Vorige", "Titel", "Aantal")):
        raise ImportProblem("pdf_layout")
    top = max(y for y, _ in headers["Deze"])
    result = []
    for index, start in enumerate(starts):
        low, high = start - 10, starts[1] - 10 if index == 0 else float("inf")
        columns = {"rank": start}
        for name in ("Vorige", "Titel", "Aantal"):
            columns[name] = min((x for _, x in headers[name] if low <= x < high), default=None)
        if None in columns.values():
            raise ImportProblem("pdf_layout")
        cells = [(y, x, value) for y, x, value in segments if low <= x < high and y < top - 12]
        ranks = sorted((c for c in cells if abs(c[1] - start) < 15 and c[2].isdigit()), reverse=True)
        lines = sorted((c for c in cells if abs(c[1] - columns["Titel"]) < 6), reverse=True)
        if not ranks or len(lines) != 2 * len(ranks):
            raise ImportProblem("pdf_layout")
        for (_, _, rank), (_, _, title), (_, _, artist) in zip(ranks, lines[::2], lines[1::2], strict=True):
            artist = re.sub(rf"\s+(?:{LABELS})$", "", artist).removesuffix(" ...").strip()
            result.append([rank, artist_credit(artist), title])
    if len(result) < 10:
        raise ImportProblem("pdf_layout")
    return [["position", "artist", "title"], *result]


def artist_credit(artist):
    main, _, credited = artist.partition(" / ")
    return credited if credited.startswith(main) else artist


def pdf_rows(data):
    pdf = PdfReader(io.BytesIO(data))
    if pdf.is_encrypted or len(pdf.pages) > 250:
        raise ImportProblem("pdf_layout")
    try:
        yield from classic_pdf_rows(pdf)
    except ImportProblem as problem:
        if problem.args != ("pdf_layout",) or len(pdf.pages) != 1:
            raise
        yield from top40_rows(pdf.pages[0])


def classic_pdf_rows(pdf):
    found_header = False
    for page in pdf.pages:
        contents = page.get_contents()
        if contents and len(contents.get_data()) > 2 * FILE_LIMIT:
            raise ImportProblem("pdf_layout")
        for line in page.extract_text(extraction_mode="layout").splitlines():
            cells = re.split(r"\s{2,}", line.strip())
            if not found_header and all(any(key(cell) in aliases for cell in cells) for aliases in ALIASES):
                found_header = True
                yield cells
            elif found_header and re.match(r"^\d+(?:\s|$)", line.strip()):
                yield cells
    if not found_header:
        raise ImportProblem("pdf_layout")


def parse_file(filename, data):
    suffix = Path(filename).suffix.lower()
    if suffix not in {".csv", ".xls", ".xlsx", ".pdf"}:
        raise ImportProblem("format")
    if len(data) > FILE_LIMIT:
        raise ImportProblem("size")
    rows = pdf_rows(data) if suffix == ".pdf" else spreadsheet(data, suffix)
    result, seen = [], set()
    try:
        header = next((row for row in rows if any(str(value).strip() for value in row)), [])
        indices = [
            next((i for i, value in enumerate(header) if key(str(value)) in names), -1) for names in ALIASES
        ]
        if -1 in indices:
            raise ImportProblem("header")
        for line, row in enumerate(rows, start=2):
            if not any(str(value).strip() for value in row):
                continue
            if len(result) >= ROW_LIMIT:
                raise ImportProblem("too_many")
            if len(row) <= max(indices):
                raise ImportProblem("row", line)
            rank, artist, title = (row[i] for i in indices)
            if isinstance(rank, float) and rank.is_integer():
                rank = int(rank)
            rank = str(rank).strip()
            artist, title = str(artist).strip(), str(title).strip()
            if (
                not re.fullmatch(r"[0-9]{1,6}", rank)
                or not int(rank)
                or not all(
                    0 < len(value) <= 300 and all(char.isprintable() for char in value)
                    for value in (artist, title)
                )
            ):
                raise ImportProblem("row", line)
            position = int(rank)
            if position in seen:
                raise ImportProblem("duplicate", line)
            seen.add(position)
            result.append({"position": position, "artist": artist, "title": title})
    except (
        csv.Error,
        UnicodeError,
        xlrd.XLRDError,
        PyPdfError,
        IndexError,
        EOFError,
        BadZipFile,
        InvalidFileException,
        DefusedXmlException,
        ParseError,
        KeyError,
    ) as error:
        raise ImportProblem("unreadable") from error
    if not result:
        raise ImportProblem("empty")
    return sorted(result, key=lambda row: row["position"])


def edition_fields(form):
    chart = form.get("chart", "").strip()
    year, week = form.get("year", ""), form.get("week", "")
    if not 1 <= len(chart) <= 100 or not chart.isprintable() or not re.fullmatch(r"[0-9]{4}", year):
        raise ImportProblem("edition")
    year = int(year)
    if year < 1900 or (week and not re.fullmatch(r"[0-9]{1,2}", week)):
        raise ImportProblem("edition")
    try:
        if week and key(chart) == "top 40":
            if not 1 <= int(week) <= 53:
                raise ValueError("Invalid chart week")
        elif week:
            date.fromisocalendar(year, int(week), 1)
    except ValueError as error:
        raise ImportProblem("edition") from error
    return chart, year, int(week or 0)


def edition_date(fields, year, week):
    value = fields.get("chart_date", "")
    if not value:
        return None
    try:
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            raise ValueError("Invalid chart date")
        if date.fromisoformat(value).isocalendar()[:2] != (year, week):
            raise ValueError("Chart date does not match ISO year/week")
    except (ValueError, TypeError) as error:
        raise ImportProblem("edition") from error
    return value


def import_review_reason(chart, week, filename, rows):
    expected = {"top 40": 40, "top 2000": 2000, "top 4000": 4000, "billboard hot 100": 100}.get(key(chart))
    if expected is None:
        return "review_unknown"
    if (key(chart) in {"top 40", "billboard hot 100"}) != bool(week):
        return "review_metadata"
    if [row["position"] for row in rows] != list(range(1, expected + 1)):
        return "review_incomplete"
    if Path(filename).suffix.lower() == ".pdf":
        return "review_pdf"
    return None


class Charts:
    def __init__(self, path):
        from library_index import LibraryIndex

        self.path = path
        self._library_index = LibraryIndex()

    def connect(self):
        db = sqlite3.connect(self.path, timeout=5)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA cache_size=-8192")
        return db

    def initialize(self):
        with closing(self.connect()) as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS charts (
                    id TEXT PRIMARY KEY, name TEXT NOT NULL, name_key TEXT NOT NULL UNIQUE
                );
                CREATE TABLE IF NOT EXISTS chart_details (
                    chart_id TEXT PRIMARY KEY REFERENCES charts(id) ON DELETE CASCADE,
                    display_name TEXT NOT NULL, description TEXT NOT NULL DEFAULT '',
                    country TEXT NOT NULL DEFAULT '', logo BLOB
                );
                CREATE TABLE IF NOT EXISTS editions (
                    id TEXT PRIMARY KEY, chart_id TEXT NOT NULL REFERENCES charts(id),
                    year INTEGER NOT NULL, week INTEGER NOT NULL, UNIQUE(chart_id, year, week)
                );
                CREATE TABLE IF NOT EXISTS tracks (
                    id TEXT PRIMARY KEY, artist TEXT NOT NULL, title TEXT NOT NULL,
                    artist_key TEXT NOT NULL, title_key TEXT NOT NULL, UNIQUE(artist_key, title_key)
                );
                CREATE TABLE IF NOT EXISTS track_metadata (
                    track_id TEXT PRIMARY KEY REFERENCES tracks(id) ON DELETE CASCADE,
                    release_date TEXT, genres TEXT NOT NULL DEFAULT '[]', recording_mbid TEXT,
                    status TEXT NOT NULL DEFAULT 'pending', checked_at REAL,
                    retry_at REAL NOT NULL DEFAULT 0
                );
                CREATE INDEX IF NOT EXISTS track_metadata_retry ON track_metadata(retry_at, track_id);
                CREATE TABLE IF NOT EXISTS entries (
                    id TEXT PRIMARY KEY, edition_id TEXT NOT NULL REFERENCES editions(id),
                    position INTEGER NOT NULL, track_id TEXT NOT NULL REFERENCES tracks(id),
                    UNIQUE(edition_id, position)
                );
                CREATE TABLE IF NOT EXISTS artists (
                    id TEXT PRIMARY KEY, name TEXT NOT NULL, name_key TEXT NOT NULL UNIQUE
                );
                CREATE TABLE IF NOT EXISTS track_artists (
                    track_id TEXT NOT NULL REFERENCES tracks(id) ON DELETE CASCADE,
                    artist_id TEXT NOT NULL REFERENCES artists(id),
                    position INTEGER NOT NULL,
                    PRIMARY KEY(track_id, artist_id), UNIQUE(track_id, position)
                );
                CREATE INDEX IF NOT EXISTS track_artists_artist ON track_artists(artist_id, track_id);
                CREATE INDEX IF NOT EXISTS editions_year_week ON editions(year, week);
                CREATE TABLE IF NOT EXISTS chart_migrations (
                    name TEXT PRIMARY KEY
                );
            """)
            if "chart_date" not in {row["name"] for row in db.execute("PRAGMA table_info(editions)")}:
                db.execute("ALTER TABLE editions ADD COLUMN chart_date TEXT")
            with db:
                db.execute("BEGIN IMMEDIATE")
                rematch = not db.execute(
                    "SELECT 1 FROM chart_migrations WHERE name = ?", (ARTIST_CREDIT_MIGRATION,)
                ).fetchone()
                self.link_artists(db, rematch=rematch)
                self.queue_metadata(db)
                if rematch:
                    db.execute("INSERT INTO chart_migrations VALUES (?)", (ARTIST_CREDIT_MIGRATION,))
            from library_index import LibraryIndex

            LibraryIndex.initialize(db)
            db.execute("BEGIN")
            self._library_index.warm(db)

    @staticmethod
    def queue_metadata(db, track_ids=None):
        db.execute(
            f"""
            INSERT INTO track_metadata(track_id)
            SELECT id FROM tracks WHERE NOT EXISTS (
                SELECT 1 FROM track_metadata WHERE track_id = tracks.id
            )
            {"AND id IN (SELECT value FROM json_each(?))" if track_ids is not None else ""}
        """,
            (json.dumps(track_ids),) if track_ids is not None else (),
        )

    @staticmethod
    def link_artists(db, *, rematch=False, track_ids=None):
        where = (
            "" if rematch else ("WHERE NOT EXISTS (SELECT 1 FROM track_artists WHERE track_id = tracks.id)")
        )
        if track_ids is not None:
            where += (" AND " if where else "WHERE ") + "id IN (SELECT value FROM json_each(?))"
        tracks = db.execute(
            f"SELECT id, artist FROM tracks {where} ORDER BY rowid",
            (json.dumps(track_ids),) if track_ids is not None else (),
        )
        for track in tracks:
            names = split_artists(track["artist"])
            if rematch:
                existing = db.execute(
                    """SELECT artists.name_key FROM track_artists
                    JOIN artists ON artists.id = track_artists.artist_id
                    WHERE track_id = ? ORDER BY position""",
                    (track["id"],),
                ).fetchall()
                if [row["name_key"] for row in existing] == [key(name) for name in names]:
                    continue
                db.execute("DELETE FROM track_artists WHERE track_id = ?", (track["id"],))
            for position, name in enumerate(names):
                db.execute(
                    "INSERT INTO artists VALUES (?, ?, ?) ON CONFLICT(name_key) DO NOTHING",
                    (uuid4().hex, name, key(name)),
                )
                db.execute(
                    """INSERT INTO track_artists
                    SELECT ?, id, ? FROM artists WHERE name_key = ?""",
                    (track["id"], position, key(name)),
                )

    @staticmethod
    def with_artists(db, rows):
        rows = [dict(row) for row in rows]
        if not rows:
            return rows
        names = {}
        placeholders = ",".join("?" for _ in rows)
        for artist in db.execute(
            f"""SELECT track_id, artists.name FROM track_artists
            JOIN artists ON artists.id = track_artists.artist_id
            WHERE track_id IN ({placeholders}) ORDER BY track_id, position""",
            [row["track_id"] for row in rows],
        ):
            names.setdefault(artist["track_id"], []).append(artist["name"])
        metadata = {
            item["track_id"]: dict(item)
            for item in db.execute(
                f"""SELECT track_id, release_date, genres, status AS metadata_status, recording_mbid
                FROM track_metadata WHERE track_id IN ({placeholders})""",
                [row["track_id"] for row in rows],
            )
        }
        return [
            {
                **row,
                "artists": names[row["track_id"]],
                **metadata[row["track_id"]],
                "genres": json.loads(metadata[row["track_id"]]["genres"]),
            }
            for row in rows
        ]

    def exists(self, chart, year, week):
        with closing(self.connect()) as db:
            return (
                db.execute(
                    """SELECT editions.id FROM editions JOIN charts ON charts.id = editions.chart_id
                WHERE charts.name_key = ? AND year = ? AND week = ?""",
                    (key(chart), year, week),
                ).fetchone()
                is not None
            )

    def save(self, chart, year, week, rows, *, only_new=False, import_item=None, chart_date=None):
        chart_date = edition_date({"chart_date": chart_date}, year, week)
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if (
                import_item is not None
                and not db.execute(
                    "SELECT 1 FROM import_items WHERE id = ? AND state IN ('running', 'review')",
                    (import_item,),
                ).fetchone()
            ):
                raise ImportProblem("batch_missing")
            if (
                only_new
                and db.execute(
                    """SELECT 1 FROM editions JOIN charts ON charts.id = editions.chart_id
                WHERE charts.name_key = ? AND year = ? AND week = ?""",
                    (key(chart), year, week),
                ).fetchone()
            ):
                raise ImportProblem("review_existing")
            db.execute(
                "INSERT INTO charts VALUES (?, ?, ?) ON CONFLICT(name_key) DO NOTHING",
                (uuid4().hex, chart, key(chart)),
            )
            chart_id = db.execute("SELECT id FROM charts WHERE name_key = ?", (key(chart),)).fetchone()[0]
            db.execute(
                """INSERT INTO editions(id, chart_id, year, week) VALUES (?, ?, ?, ?)
                ON CONFLICT(chart_id, year, week) DO NOTHING""",
                (uuid4().hex, chart_id, year, week),
            )
            edition_id = db.execute(
                "SELECT id FROM editions WHERE chart_id = ? AND year = ? AND week = ?", (chart_id, year, week)
            ).fetchone()[0]
            if chart_date is not None:
                existing = db.execute(
                    "SELECT chart_date FROM editions WHERE id = ?", (edition_id,)
                ).fetchone()[0]
                if existing is not None and existing != chart_date:
                    raise ImportProblem("edition")
                db.execute("UPDATE editions SET chart_date = ? WHERE id = ?", (chart_date, edition_id))
            batch = [
                (uuid4().hex, row["artist"], row["title"], key(row["artist"]), key(row["title"]))
                for row in rows
            ]
            db.executemany(
                "INSERT INTO tracks VALUES (?, ?, ?, ?, ?) ON CONFLICT(artist_key, title_key) DO NOTHING",
                batch,
            )
            track_ids = [
                row[0]
                for row in db.execute(
                    """SELECT tracks.id FROM json_each(?) AS item JOIN tracks
                    ON artist_key = json_extract(item.value, '$[0]')
                        AND title_key = json_extract(item.value, '$[1]')""",
                    (json.dumps([(item[3], item[4]) for item in batch]),),
                )
            ]
            self.link_artists(db, track_ids=track_ids)
            self.queue_metadata(db, track_ids)
            db.executemany(
                """
                INSERT INTO entries
                SELECT ?, ?, ?, id FROM tracks WHERE artist_key = ? AND title_key = ?
                ON CONFLICT(edition_id, position) DO UPDATE SET track_id = excluded.track_id
                """,
                [
                    (uuid4().hex, edition_id, row["position"], item[3], item[4])
                    for row, item in zip(rows, batch, strict=True)
                ],
            )
            from library_index import LibraryIndex

            LibraryIndex.refresh(db)
            if import_item is not None:
                # Commit the edition and its job receipt together, including across a process crash.
                db.execute(
                    "UPDATE import_items SET state = 'saved', content = NULL, result = ? WHERE id = ?",
                    (json.dumps({"state": "saved", "edition": edition_id, "count": len(rows)}), import_item),
                )
                db.execute(
                    """UPDATE import_jobs SET updated = unixepoch('now')
                    WHERE id = (SELECT job FROM import_items WHERE id = ?)""",
                    (import_item,),
                )
        with closing(self.connect()) as db:
            db.execute("BEGIN")
            self._library_index.warm(db)
        return edition_id

    def editions(self):
        with closing(self.connect()) as db:
            return [
                dict(row)
                for row in db.execute("""
                SELECT editions.id, charts.id AS chart_id,
                    COALESCE(chart_details.display_name, charts.name) AS name,
                    charts.name AS import_name, year, week, chart_date
                FROM editions JOIN charts ON charts.id = editions.chart_id
                LEFT JOIN chart_details ON chart_details.chart_id = charts.id
                ORDER BY charts.name_key, year DESC, week DESC
            """)
            ]

    def catalog(self, chart_id=None):
        with closing(self.connect()) as db:
            return [
                dict(row)
                for row in db.execute(
                    """
                SELECT charts.id, COALESCE(chart_details.display_name, charts.name) AS name,
                    charts.name AS import_name, COALESCE(chart_details.description, '') AS description,
                    COALESCE(chart_details.country, '') AS country, chart_details.logo IS NOT NULL AS logo,
                    COUNT(editions.id) AS editions,
                    (SELECT COUNT(*) FROM entries JOIN editions AS counted ON counted.id = entries.edition_id
                        WHERE counted.chart_id = charts.id) AS entries,
                    MIN(editions.year) AS first_year, MAX(editions.year) AS last_year,
                    (SELECT week FROM editions WHERE chart_id = charts.id
                        ORDER BY year, week LIMIT 1) AS first_week,
                    (SELECT week FROM editions WHERE chart_id = charts.id
                        ORDER BY year DESC, week DESC LIMIT 1) AS last_week
                FROM charts
                LEFT JOIN chart_details ON chart_details.chart_id = charts.id
                LEFT JOIN editions ON editions.chart_id = charts.id
                WHERE (? IS NULL OR charts.id = ?)
                GROUP BY charts.id ORDER BY name COLLATE NOCASE, charts.name_key
            """,
                    (chart_id, chart_id),
                )
            ]

    def chart_edition_years(self, chart_id):
        with closing(self.connect()) as db:
            return [
                dict(row)
                for row in db.execute(
                    """SELECT year, MAX(week > 0) AS weekly, COUNT(*) AS editions
                    FROM editions WHERE chart_id = ? GROUP BY year ORDER BY year DESC""",
                    (chart_id,),
                )
            ]

    def chart_editions(self, chart_id, year=None, offset=None):
        with closing(self.connect()) as db:
            result = [
                dict(row)
                for row in db.execute(
                    """SELECT editions.id, year, week, chart_date, COUNT(entries.id) AS entries
                    FROM editions LEFT JOIN entries ON entries.edition_id = editions.id
                    WHERE editions.chart_id = ? AND (? IS NULL OR year = ?)
                    GROUP BY editions.id ORDER BY year DESC, week DESC, editions.id
                    LIMIT ? OFFSET ?""",
                    (chart_id, year, year, 12 if offset is not None else -1, offset or 0),
                )
            ]
            if not result:
                return result
            identifiers = [row["id"] for row in result]
            placeholders = ",".join("?" for _ in identifiers)
            rows = self.with_artists(
                db,
                db.execute(
                    f"""SELECT entries.edition_id, entries.position, tracks.id AS track_id,
                        tracks.title, tracks.artist
                    FROM entries JOIN tracks ON tracks.id = entries.track_id
                    WHERE entries.edition_id IN ({placeholders}) AND position BETWEEN 1 AND 5
                    ORDER BY entries.edition_id, position""",
                    identifiers,
                ),
            )
            top = {}
            for row in rows:
                top.setdefault(row["edition_id"], []).append(row)
            for edition in result:
                edition["top"] = top.get(edition["id"], [])
            return result

    def compare(self, edition_ids, start, limit):
        """Return the positions start..start+limit-1 of two or three editions side by side.

        ``positions`` maps every displayed track to its position in each compared edition,
        including positions outside the displayed range, so a record can be followed anywhere.
        """
        with closing(self.connect()) as db:
            editions = []
            for edition_id in edition_ids:
                row = db.execute(
                    """SELECT editions.id, charts.id AS chart_id,
                        COALESCE(chart_details.display_name, charts.name) AS chart,
                        year, week, chart_date,
                        (SELECT COUNT(*) FROM entries WHERE edition_id = editions.id) AS entries
                    FROM editions JOIN charts ON charts.id = editions.chart_id
                    LEFT JOIN chart_details ON chart_details.chart_id = charts.id
                    WHERE editions.id = ?""",
                    (edition_id,),
                ).fetchone()
                if not row:
                    return None
                editions.append(dict(row))
            for edition in editions:
                rows = db.execute(
                    """SELECT entries.position, tracks.id AS track_id, tracks.title, tracks.artist
                    FROM entries JOIN tracks ON tracks.id = entries.track_id
                    WHERE entries.edition_id = ? AND entries.position BETWEEN ? AND ?
                    ORDER BY entries.position""",
                    (edition["id"], start, start + limit - 1),
                ).fetchall()
                edition["rows"] = [
                    {key_: row[key_] for key_ in ("position", "track_id", "title", "artists")}
                    for row in self.with_artists(db, rows)
                ]
            positions = {}
            track_ids = sorted({row["track_id"] for edition in editions for row in edition["rows"]})
            marks = ",".join("?" for _ in edition_ids)
            for index in range(0, len(track_ids), 400):
                chunk = track_ids[index : index + 400]
                for row in db.execute(
                    f"""SELECT track_id, edition_id, MIN(position) AS position FROM entries
                    WHERE edition_id IN ({marks}) AND track_id IN ({",".join("?" for _ in chunk)})
                    GROUP BY track_id, edition_id""",
                    [*edition_ids, *chunk],
                ):
                    positions.setdefault(row["track_id"], {})[row["edition_id"]] = row["position"]
            return {"editions": editions, "positions": positions}

    def compare_search(self, edition_id, query, limit=500):
        """Positions in one edition whose artist or title contains the query, best position first."""
        needle = key(query)
        if not needle:
            return {"positions": [], "more": False}
        with closing(self.connect()) as db:
            rows = db.execute(
                """SELECT entries.position FROM entries JOIN tracks ON tracks.id = entries.track_id
                WHERE entries.edition_id = ?
                AND (instr(tracks.artist_key, ?) > 0 OR instr(tracks.title_key, ?) > 0)
                ORDER BY entries.position LIMIT ?""",
                (edition_id, needle, needle, limit + 1),
            ).fetchall()
        return {"positions": [row["position"] for row in rows[:limit]], "more": len(rows) > limit}

    def update_chart(self, chart_id, name, description, country, logo=None, *, remove_logo=False):
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if not db.execute("SELECT 1 FROM charts WHERE id = ?", (chart_id,)).fetchone():
                return False
            db.execute(
                """INSERT INTO chart_details(chart_id, display_name, description, country)
                VALUES (?, ?, ?, ?) ON CONFLICT(chart_id) DO UPDATE SET
                display_name = excluded.display_name, description = excluded.description,
                country = excluded.country""",
                (chart_id, name, description, country),
            )
            if logo is not None or remove_logo:
                db.execute("UPDATE chart_details SET logo = ? WHERE chart_id = ?", (logo, chart_id))
            return True

    def chart_logo(self, chart_id):
        with closing(self.connect()) as db:
            row = db.execute("SELECT logo FROM chart_details WHERE chart_id = ?", (chart_id,)).fetchone()
            return row["logo"] if row else None

    def delete_chart(self, chart_id, confirmation):
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                """SELECT COALESCE(chart_details.display_name, charts.name) AS name,
                    (SELECT COUNT(*) FROM editions WHERE chart_id = charts.id) AS editions
                FROM charts LEFT JOIN chart_details ON chart_details.chart_id = charts.id
                WHERE charts.id = ?""",
                (chart_id,),
            ).fetchone()
            if not row:
                return False
            if (
                confirmation.get("confirmed") is not True
                or confirmation.get("name") != row["name"]
                or type(confirmation.get("editions")) is not int
                or confirmation.get("editions") != row["editions"]
            ):
                raise ImportProblem("chart_confirmation")
            # A background import must not recreate the chart after confirmed deletion.
            if db.execute("SELECT 1 FROM sqlite_master WHERE name = 'import_jobs'").fetchone() and (
                db.execute("SELECT 1 FROM import_jobs WHERE state != 'completed'").fetchone()
                or db.execute("SELECT 1 FROM import_items WHERE state = 'review'").fetchone()
            ):
                raise ImportProblem("chart_import_busy")
            db.execute(
                "DELETE FROM entries WHERE edition_id IN (SELECT id FROM editions WHERE chart_id = ?)",
                (chart_id,),
            )
            db.execute("DELETE FROM editions WHERE chart_id = ?", (chart_id,))
            db.execute("DELETE FROM charts WHERE id = ?", (chart_id,))
            from library_index import LibraryIndex

            LibraryIndex.refresh(db)
        with closing(self.connect()) as db:
            db.execute("BEGIN")
            self._library_index.warm(db)
        return True

    def summary(self):
        per_chart = self.catalog()
        with closing(self.connect()) as db:
            tracks = db.execute("SELECT COUNT(*) FROM tracks").fetchone()[0]
        return {
            "charts": per_chart,
            "tracks": tracks,
            "editions": sum(row["editions"] for row in per_chart),
            "entries": sum(row["entries"] for row in per_chart),
        }

    def statistics(self):
        with closing(self.connect()) as db:
            db.execute("BEGIN")
            counts = dict(
                db.execute("""
                    SELECT
                        (SELECT COUNT(*) FROM charts) AS charts,
                        (SELECT COUNT(*) FROM editions) AS editions,
                        (SELECT COUNT(*) FROM entries) AS entries,
                        (SELECT COUNT(*) FROM artists) AS artists,
                        (SELECT COUNT(*) FROM tracks) AS tracks,
                        (SELECT COUNT(*) FROM chart_details WHERE logo IS NOT NULL) AS chart_logos,
                        (SELECT COUNT(*) FROM artist_image
                         JOIN artists ON artists.name_key = artist_image.artist_key
                         WHERE json_extract(payload, '$.image') IS NOT NULL) AS artist_images,
                        (SELECT COUNT(*) FROM track_preview
                         JOIN tracks ON tracks.id = track_preview.track_id
                         WHERE json_extract(payload, '$.cover') IS NOT NULL) AS track_covers
                """).fetchone()
            )
            genres = {
                key(row[0])
                for row in db.execute("""
                    SELECT value FROM track_metadata, json_each(track_metadata.genres)
                    WHERE json_each.type = 'text'
                    UNION ALL
                    SELECT value FROM artist_info
                    JOIN artists ON artists.name_key = artist_info.artist_key,
                         json_each(artist_info.payload, '$.genres')
                    WHERE json_each.type = 'text'
                """)
                if row[0].strip()
            }
            size = (
                db.execute("PRAGMA page_count").fetchone()[0] * db.execute("PRAGMA page_size").fetchone()[0]
            )
        return {
            **counts,
            "genres": len(genres),
            "images": counts["chart_logos"] + counts["artist_images"] + counts["track_covers"],
            "database_bytes": size,
            "database_name": self.path.name,
            "sqlite_version": sqlite3.sqlite_version,
        }

    def artist_tracks(self, name):
        with closing(self.connect()) as db:
            candidates = """SELECT id FROM tracks WHERE artist_key = ?
                UNION SELECT track_id FROM artists
                JOIN track_artists ON track_artists.artist_id = artists.id WHERE artists.name_key = ?"""
            rows = db.execute(
                f"""
                SELECT tracks.id AS track_id, tracks.artist, tracks.title,
                    COUNT(entries.track_id) AS entries, MIN(editions.year) AS first_year, MAX(editions.year) AS last_year,
                    MIN(entries.position) AS best
                FROM tracks
                LEFT JOIN entries ON entries.track_id = tracks.id
                LEFT JOIN editions ON editions.id = entries.edition_id
                WHERE tracks.id IN ({candidates})
                GROUP BY tracks.id ORDER BY entries DESC, tracks.title_key LIMIT 200
                """,
                (key(name), key(name)),
            ).fetchall()
            tracks = self.with_artists(db, rows)
            places = db.execute(
                """
                SELECT entries.track_id, COALESCE(chart_details.display_name, charts.name) AS chart,
                    editions.year, editions.week, editions.chart_date, entries.position
                FROM entries
                JOIN editions ON editions.id = entries.edition_id
                JOIN charts ON charts.id = editions.chart_id
                LEFT JOIN chart_details ON chart_details.chart_id = charts.id
                WHERE entries.track_id IN (SELECT value FROM json_each(?))
                ORDER BY charts.name_key, editions.year, editions.week
                """,
                (json.dumps([track["track_id"] for track in tracks]),),
            ).fetchall()
        by_track = {}
        for place in places:
            by_track.setdefault(place["track_id"], []).append(
                {k: place[k] for k in ("chart", "year", "week", "chart_date", "position")}
            )
        for track in tracks:
            track["appearances"] = by_track.get(track["track_id"], [])
        return tracks

    def track_stats(self, track_id):
        with closing(self.connect()) as db:
            track = db.execute(
                "SELECT id AS track_id, artist, title FROM tracks WHERE id = ?", (track_id,)
            ).fetchone()
            if not track:
                return None
            track = self.with_artists(db, [track])[0]
            places = db.execute(
                """
                SELECT COALESCE(chart_details.display_name, charts.name) AS chart,
                    editions.year, editions.week, editions.chart_date, entries.position
                FROM entries
                JOIN editions ON editions.id = entries.edition_id
                JOIN charts ON charts.id = editions.chart_id
                LEFT JOIN chart_details ON chart_details.chart_id = charts.id
                WHERE entries.track_id = ?
                ORDER BY charts.name_key, editions.year, editions.week
                """,
                (track_id,),
            ).fetchall()
        appearances = [dict(place) for place in places]
        per_chart = {}
        for place in appearances:
            per_chart.setdefault(place["chart"], []).append(place)
        charts_summary = [
            {
                "chart": name,
                "editions": len(rows),
                "best": min(row["position"] for row in rows),
                "average": round(sum(row["position"] for row in rows) / len(rows), 1),
                "first_year": min(row["year"] for row in rows),
                "last_year": max(row["year"] for row in rows),
            }
            for name, rows in per_chart.items()
        ]
        years = [row["year"] for row in appearances]
        return {
            **dict(track),
            "editions": len(appearances),
            "best": min((row["position"] for row in appearances), default=None),
            "first_year": min(years, default=None),
            "last_year": max(years, default=None),
            "charts": charts_summary,
            "appearances": appearances,
        }

    def track(self, track_id):
        with closing(self.connect()) as db:
            row = db.execute(
                "SELECT id AS track_id, artist, title FROM tracks WHERE id = ?", (track_id,)
            ).fetchone()
            if not row:
                return None
            track = self.with_artists(db, [row])[0]
            del track["track_id"]
            return track

    def entries(self, edition, query, after):
        with closing(self.connect()) as db:
            rows = db.execute(
                """
                SELECT entries.id, tracks.id AS track_id, position, artist, title
                FROM entries JOIN tracks ON tracks.id = entries.track_id
                WHERE edition_id = ? AND position > ?
                AND (? = '' OR instr(artist_key, ?) > 0 OR instr(title_key, ?) > 0)
                ORDER BY position LIMIT ?
            """,
                (edition, after, key(query), key(query), key(query), PAGE_SIZE + 1),
            ).fetchall()
            visible = self.with_artists(db, rows[:PAGE_SIZE])
        return {
            "rows": visible,
            "next": rows[PAGE_SIZE - 1]["position"] if len(rows) > PAGE_SIZE else None,
        }

    def library(self, filters, sort, descending, offset):
        from library_index import LibraryIndex

        with closing(self.connect()) as db:
            LibraryIndex.ready(db)
            rows = self._library_index.rows(db, filters, sort, descending, offset)
            visible = self.with_artists(db, rows[:PAGE_SIZE])
        return {
            "rows": [{**row, "charts": sorted(json.loads(row["charts"]))} for row in visible],
            "next": offset + PAGE_SIZE if len(rows) > PAGE_SIZE else None,
        }
