import json
import logging
import re
import threading
import time
from contextlib import closing
from datetime import date
from urllib.parse import quote, urlsplit

import requests

from charts import key, split_artists

MUSICBRAINZ = "https://musicbrainz.org/ws/2"
ITUNES = "https://itunes.apple.com/search"
DEEZER = "https://api.deezer.com/search/artist"
FOUND_TTL = 30 * 86400
MISSING_TTL = 86400
PREVIEW_HOSTS = (".itunes.apple.com", ".mzstatic.com")
IMAGE_HOSTS = (".mzstatic.com", ".dzcdn.net")
LINK_TYPES = {
    "official homepage": "website",
    "wikipedia": "wikipedia",
    "wikidata": "wikidata",
    "social network": "social",
    "streaming": "streaming",
    "free streaming": "streaming",
    "youtube": "video",
    "bandcamp": "bandcamp",
    "discogs": "discogs",
}


def listen_links(artist, title):
    term = quote(f"{artist} {title}")
    return {
        "spotify": f"https://open.spotify.com/search/{term}",
        "youtube_music": f"https://music.youtube.com/search?q={term}",
        "apple_music": f"https://music.apple.com/search?term={term}",
    }


def safe_url(url, hosts=None):
    parts = urlsplit(url or "")
    if parts.scheme != "https" or not parts.hostname:
        return None
    if hosts and not parts.hostname.endswith(hosts):
        return None
    return url


class Lookup:
    """Cached MusicBrainz and iTunes lookups, serialized to respect MusicBrainz' 1 request/second rule."""

    def __init__(self, charts, version, enabled=True, get=requests.get, clock=time.monotonic):
        self.charts = charts
        self.enabled = enabled
        self.get = get
        self.clock = clock
        self.lock = threading.Lock()
        self.next_call = 0
        self.agent = f"HitRadar/{version} (+https://github.com/helmerzNL/HitRadar)"
        self.logger = logging.getLogger(__name__)

    def initialize(self):
        with closing(self.charts.connect()) as db, db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS artist_info (
                    artist_key TEXT PRIMARY KEY, fetched_at REAL NOT NULL, payload TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS artist_image (
                    artist_key TEXT PRIMARY KEY, fetched_at REAL NOT NULL, payload TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS track_preview (
                    track_id TEXT PRIMARY KEY, fetched_at REAL NOT NULL, payload TEXT NOT NULL
                );
            """)

    def cached(self, table, column, value, ttl_for):
        with closing(self.charts.connect()) as db:
            row = db.execute(
                f"SELECT fetched_at, payload FROM {table} WHERE {column} = ?", (value,)
            ).fetchone()
        if row:
            payload = json.loads(row["payload"])
            if time.time() - row["fetched_at"] < ttl_for(payload):
                return payload
        return None

    def store(self, table, column, value, payload):
        with closing(self.charts.connect()) as db, db:
            db.execute(
                f"INSERT INTO {table} ({column}, fetched_at, payload) VALUES (?, ?, ?) "
                f"ON CONFLICT({column}) DO UPDATE SET fetched_at = excluded.fetched_at, payload = excluded.payload",
                (value, time.time(), json.dumps(payload)),
            )

    def musicbrainz(self, path, params):
        with self.lock:
            wait = self.next_call - self.clock()
            if wait > 0:
                time.sleep(wait)
            try:
                response = self.get(
                    f"{MUSICBRAINZ}/{path}",
                    params={**params, "fmt": "json"},
                    headers={"User-Agent": self.agent},
                    timeout=8,
                )
            finally:
                self.next_call = self.clock() + 1.1
        response.raise_for_status()
        return response.json()

    def artist(self, name):
        if not self.enabled:
            return {"status": "disabled"}
        name_key = key(name)
        cached = self.cached(
            "artist_info", "artist_key", name_key, lambda p: FOUND_TTL if p.get("mbid") else MISSING_TTL
        )
        if cached is not None:
            return cached
        try:
            found = self.musicbrainz(
                "artist", {"query": f'artist:"{name.replace(chr(34), " ")}"', "limit": 5}
            )
            match = next(
                (
                    item
                    for item in found.get("artists", [])
                    if item.get("score", 0) >= 90 and key(item.get("name", "")) == name_key
                ),
                None,
            )
            if match is None:
                payload = {"status": "missing"}
            else:
                detail = self.musicbrainz(f"artist/{match['id']}", {"inc": "url-rels+genres+tags"})
                payload = self.shape(detail)
        except requests.RequestException, ValueError:
            return {"status": "unavailable"}
        self.store("artist_info", "artist_key", name_key, payload)
        return payload

    def track_metadata(self, artist, title):
        if not self.enabled:
            return {"status": "disabled"}
        terms = []
        for field, value in (("recording", title), ("artist", split_artists(artist)[0])):
            escaped = re.sub(r'(["\\])', r"\\\1", value)
            terms.append(f'{field}:"{escaped}"')
        query = " AND ".join(terms)
        try:
            found = self.musicbrainz("recording", {"query": query, "limit": 25})
            if not isinstance(found, dict) or not isinstance(found.get("recordings"), list):
                raise TypeError("Unexpected MusicBrainz recording search response")
            if any(not isinstance(item, dict) for item in found["recordings"]):
                raise ValueError("Unexpected MusicBrainz recording search result")
            if int(found.get("count", len(found["recordings"]))) > len(found["recordings"]):
                return {"status": "ambiguous"}
            expected = {key(name) for name in split_artists(artist)}
            matches = {
                item["id"]: item
                for item in found.get("recordings", [])
                if int(item.get("score", 0)) >= 90
                and key(item.get("title", "")) == key(title)
                and self.recording_artists(item) == expected
            }
            if len(matches) != 1:
                return {"status": "ambiguous" if matches else "missing"}
            mbid = next(iter(matches))
            if not re.fullmatch(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", mbid):
                raise ValueError("Unexpected MusicBrainz recording identifier")
            detail = self.musicbrainz(f"recording/{mbid}", {"inc": "artists+genres"})
            if not isinstance(detail, dict):
                raise TypeError("Unexpected MusicBrainz recording response")
            if (
                detail.get("id") != mbid
                or key(detail.get("title", "")) != key(title)
                or self.recording_artists(detail) != expected
            ):
                return {"status": "ambiguous"}
            release_date = detail.get("first-release-date") or matches[mbid].get("first-release-date")
            if release_date is not None:
                if not re.fullmatch(r"\d{4}(?:-\d{2}){0,2}", release_date):
                    raise ValueError("Unexpected MusicBrainz release date")
                parts = release_date.split("-")
                date(
                    int(parts[0]),
                    int(parts[1]) if len(parts) > 1 else 1,
                    int(parts[2]) if len(parts) > 2 else 1,
                )
            genres, seen = [], set()
            source_genres = detail.get("genres") or []
            if not isinstance(source_genres, list) or any(
                not isinstance(genre, dict) or not isinstance(genre.get("name"), str)
                for genre in source_genres
            ):
                raise ValueError("Unexpected MusicBrainz recording genres")
            for genre in sorted(source_genres, key=lambda item: -item.get("count", 0)):
                name = genre["name"].strip()
                if name and genre.get("count", 0) > 0 and key(name) not in seen:
                    genres.append(name)
                    seen.add(key(name))
            return {
                "status": "ok",
                "recording_mbid": mbid,
                "release_date": release_date,
                "genres": genres,
            }
        except (requests.RequestException, ValueError, KeyError, TypeError) as error:
            self.logger.warning("Track metadata lookup unavailable for %r / %r: %s", artist, title, error)
            return {"status": "unavailable"}

    @staticmethod
    def recording_artists(recording):
        credits = recording.get("artist-credit") or []
        if not isinstance(credits, list):
            raise TypeError("Unexpected MusicBrainz artist credit")
        names = set()
        for credit in credits:
            if isinstance(credit, str):
                continue
            if not isinstance(credit, dict):
                raise TypeError("Unexpected MusicBrainz artist credit")
            artist = credit.get("artist") or {}
            if not isinstance(artist, dict):
                raise TypeError("Unexpected MusicBrainz credited artist")
            name = credit.get("name") or artist.get("name")
            if not isinstance(name, str) or not name.strip():
                raise ValueError("Unexpected MusicBrainz artist credit name")
            names.add(key(name))
        return names

    def backfill_one(self):
        if not self.enabled:
            return False
        with closing(self.charts.connect()) as db:
            row = db.execute(
                """SELECT tracks.id, artist, title, recording_mbid FROM track_metadata
                JOIN tracks ON tracks.id = track_metadata.track_id
                WHERE retry_at <= ? ORDER BY retry_at, track_id LIMIT 1""",
                (time.time(),),
            ).fetchone()
        if row is None:
            return False
        payload = self.track_metadata(row["artist"], row["title"])
        if (
            payload["status"] == "ok"
            and row["recording_mbid"] is not None
            and row["recording_mbid"] != payload["recording_mbid"]
        ):
            self.logger.warning("Track metadata recording changed; keeping existing data: %s", row["id"])
            payload = {"status": "ambiguous"}
        now = time.time()
        complete = payload.get("release_date") and payload.get("genres")
        retry_at = now + (FOUND_TTL if complete else MISSING_TTL)
        with closing(self.charts.connect()) as db, db:
            if payload["status"] == "ok":
                db.execute(
                    """UPDATE track_metadata SET
                    release_date = COALESCE(?, release_date),
                    genres = CASE WHEN ? = '[]' THEN genres ELSE ? END,
                    recording_mbid = ?, status = ?, checked_at = ?, retry_at = ?
                    WHERE track_id = ?""",
                    (
                        payload["release_date"],
                        json.dumps(payload["genres"]),
                        json.dumps(payload["genres"]),
                        payload["recording_mbid"],
                        payload["status"],
                        now,
                        retry_at,
                        row["id"],
                    ),
                )
            else:
                db.execute(
                    """UPDATE track_metadata SET status = ?, checked_at = ?, retry_at = ?
                    WHERE track_id = ?""",
                    (payload["status"], now, retry_at, row["id"]),
                )
        self.logger.info("Track metadata %s: %s", payload["status"], row["id"])
        return True

    @staticmethod
    def shape(detail):
        span = detail.get("life-span") or {}
        genres = sorted(detail.get("genres") or [], key=lambda g: -g.get("count", 0))
        tags = sorted(detail.get("tags") or [], key=lambda g: -g.get("count", 0))
        links, seen = [], set()
        for relation in detail.get("relations") or []:
            kind = LINK_TYPES.get(relation.get("type"))
            url = safe_url((relation.get("url") or {}).get("resource"))
            if kind and url and url not in seen:
                seen.add(url)
                links.append({"kind": kind, "url": url})
        mbid = detail["id"]
        if not re.fullmatch(r"[0-9a-f-]{36}", mbid):
            raise ValueError("Unexpected MusicBrainz identifier")
        return {
            "status": "ok",
            "mbid": mbid,
            "name": detail.get("name"),
            "type": detail.get("type"),
            "country": detail.get("country") or (detail.get("area") or {}).get("name"),
            "disambiguation": detail.get("disambiguation") or None,
            "begin": span.get("begin"),
            "end": span.get("end"),
            "ended": bool(span.get("ended")),
            "genres": [g["name"] for g in (genres or tags)[:8]],
            "links": links[:12],
            "url": f"https://musicbrainz.org/artist/{mbid}",
        }

    def image(self, name):
        if not self.enabled:
            return {"image": None}
        name_key = key(name)
        cached = self.cached(
            "artist_image", "artist_key", name_key, lambda p: FOUND_TTL if p.get("image") else MISSING_TTL
        )
        if cached is not None:
            return cached
        try:
            response = self.get(
                DEEZER, params={"q": name, "limit": 5}, headers={"User-Agent": self.agent}, timeout=8
            )
            response.raise_for_status()
            found = next(
                (item for item in response.json().get("data", []) if key(item.get("name", "")) == name_key),
                {},
            )
        except requests.RequestException, ValueError:
            return {"image": None}
        payload = {"image": safe_url(found.get("picture_big") or found.get("picture_medium"), IMAGE_HOSTS)}
        self.store("artist_image", "artist_key", name_key, payload)
        return payload

    def listen(self, track_id, artist, title):

        links = listen_links(artist, title)
        preview = None
        if self.enabled:
            cached = self.cached(
                "track_preview",
                "track_id",
                track_id,
                lambda p: FOUND_TTL if p.get("preview") else MISSING_TTL,
            )
            if cached is None or ("preview" in cached and "cover" not in cached):
                try:
                    response = self.get(
                        ITUNES,
                        params={"term": f"{artist} {title}", "entity": "song", "limit": 5},
                        headers={"User-Agent": self.agent},
                        timeout=8,
                    )
                    response.raise_for_status()
                    cached = self.best_preview(response.json().get("results", []), artist, title)
                    self.store("track_preview", "track_id", track_id, cached)
                except requests.RequestException, ValueError:
                    cached = {}
            preview = cached.get("preview") and cached
        return {
            **links,
            "preview": preview and preview["preview"],
            "apple_url": preview and preview.get("url"),
            "cover": preview and preview.get("cover"),
        }

    @staticmethod
    def best_preview(results, artist, title):
        for item in results:
            preview = safe_url(item.get("previewUrl"), PREVIEW_HOSTS)
            if (
                preview
                and key(item.get("artistName", "")) == key(artist)
                and key(title) in key(item.get("trackName", ""))
            ):
                cover = safe_url((item.get("artworkUrl100") or "").replace("100x100", "400x400"), IMAGE_HOSTS)
                return {
                    "preview": preview,
                    "cover": cover,
                    "url": safe_url(item.get("trackViewUrl"), (".apple.com",)),
                }
        return {}
