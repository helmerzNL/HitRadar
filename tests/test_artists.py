import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
import requests

from artists import Lookup, safe_url
from charts import Charts, parse_file, split_artists


class Reply:
    def __init__(self, data, status=200):
        self.data, self.status = data, status

    def raise_for_status(self):
        if self.status >= 400:
            raise requests.HTTPError(str(self.status))

    def json(self):
        return self.data


@pytest.fixture
def charts(tmp_path):
    store = Charts(tmp_path / "charts.sqlite3")
    store.initialize()
    store.save("Top 2000", 2024, 0, [{"position": 1, "artist": "Queen", "title": "Bohemian Rhapsody"}])
    return store


def lookup_with(charts, responses):
    calls = []

    def get(url, **kwargs):
        calls.append((url, kwargs))
        return responses(url, kwargs)

    lookup = Lookup(charts, "0.0.0", get=get, clock=lambda: 1e12)
    lookup.initialize()
    return lookup, calls


def test_artist_tracks_and_track_lookup(charts):
    tracks = charts.artist_tracks("  QUEEN ")
    assert [(t["title"], t["entries"], t["best"]) for t in tracks] == [("Bohemian Rhapsody", 1, 1)]
    assert [p["position"] for p in tracks[0]["appearances"]] == [1]
    assert tracks[0]["appearances"][0]["chart"] == "Top 2000" and tracks[0]["appearances"][0]["year"] == 2024
    assert charts.track(tracks[0]["track_id"]) == {
        "artist": "Queen",
        "title": "Bohemian Rhapsody",
        "artists": ["Queen"],
        "release_date": None,
        "genres": [],
        "metadata_status": "pending",
        "recording_mbid": None,
    }
    assert charts.artist_tracks("Nobody") == []


@pytest.mark.parametrize(
    "credit,names",
    [
        ("Queen & David Bowie", ["Queen", "David Bowie"]),
        ("Artist feat. Guest ft. Other", ["Artist", "Guest", "Other"]),
        ("Artist featuring Guest / Other", ["Artist", "Guest", "Other"]),
        ("Artist and Guest + Other", ["Artist", "Guest", "Other"]),
        ("Artist & ARTIST", ["Artist"]),
        ("AC/DC", ["AC/DC"]),
        ("Earth, Wind & Fire", ["Earth, Wind & Fire"]),
        ("Simon and Garfunkel", ["Simon and Garfunkel"]),
        ("Suzan & Freek", ["Suzan & Freek"]),
        ("Nick & Simon feat. Guest", ["Nick & Simon", "Guest"]),
        ("Earth, Wind & Fire feat. Guest", ["Earth, Wind & Fire", "Guest"]),
        ("Guest & Florence + The Machine", ["Guest", "Florence + The Machine"]),
        ("Crosby, Stills, Nash & Young", ["Crosby, Stills, Nash & Young"]),
        ("Artist / Artist feat. Guest", ["Artist", "Guest"]),
        ("Queen / Queens", ["Queen", "Queens"]),
        ("Afrojack, Aloe Blacc", ["Afrojack", "Aloe Blacc"]),
        ("Afrojack, Sia & David Guetta", ["Afrojack", "Sia", "David Guetta"]),
        ("Afrojack, Sia / David Guetta", ["Afrojack", "Sia", "David Guetta"]),
        ("Afrojack,Sia", ["Afrojack", "Sia"]),
        ("Afrojack, and Sia", ["Afrojack", "Sia"]),
        ("Afrojack, & Sia", ["Afrojack", "Sia"]),
        ("Earth, Wind & Fire, Guest", ["Earth, Wind & Fire", "Guest"]),
        ("Guest, Crosby, Stills, Nash & Young", ["Guest", "Crosby, Stills, Nash & Young"]),
        ("Peter, Paul & Mary", ["Peter, Paul & Mary"]),
        ("Emerson, Lake & Palmer, Guest", ["Emerson, Lake & Palmer", "Guest"]),
        ("Blood, Sweat & Tears", ["Blood, Sweat & Tears"]),
        ("Dave Dee, Dozy, Beaky, Mick & Tich", ["Dave Dee, Dozy, Beaky, Mick & Tich"]),
        ("Afrojack, AFROJACK", ["Afrojack"]),
    ],
)
def test_split_artist_credits_preserves_groups(credit, names):
    assert split_artists(credit) == names


def test_import_matches_individual_artists_and_preserves_track_credit(charts):
    rows = parse_file(
        "collaborations.csv",
        "Position;Artist;Title\n1; QUEEN feat. David Bowie;Under Pressure\n"
        "2;David   Bowie;Heroes\n3;Beyoncé & Guest;Song\n4;BEYONCE\u0301;Solo\n".encode(),
    )
    edition = charts.save("Weekly", 2025, 1, rows)
    charts.save("Weekly", 2025, 2, rows[:1])
    queen = charts.artist_tracks("queen")
    collaboration = next(track for track in queen if track["title"] == "Under Pressure")
    assert collaboration["artist"] == "QUEEN feat. David Bowie"
    assert collaboration["artists"] == ["Queen", "David Bowie"]
    assert collaboration["entries"] == 2
    assert len(collaboration["appearances"]) == 2
    assert {track["title"] for track in charts.artist_tracks("DAVID BOWIE")} == {"Under Pressure", "Heroes"}
    assert {track["title"] for track in charts.artist_tracks("Beyoncé")} == {"Song", "Solo"}
    assert charts.artist_tracks("QUEEN feat. David Bowie")[0]["track_id"] == collaboration["track_id"]
    assert charts.track_stats(collaboration["track_id"])["editions"] == 2
    assert charts.entries(edition, "Under", 0)["rows"][0]["artists"] == ["Queen", "David Bowie"]
    assert charts.library({"q": "Under"}, "title", False, 0)["rows"][0]["artists"] == ["Queen", "David Bowie"]
    with closing(charts.connect()) as db:
        assert db.execute("SELECT COUNT(*) FROM artists WHERE name_key = 'david bowie'").fetchone()[0] == 1
        assert db.execute("SELECT COUNT(*) FROM artists").fetchone()[0] == 4
    charts.save("Weekly", 2025, 1, rows)
    assert charts.summary()["tracks"] == 5
    assert charts.summary()["entries"] == 6


@pytest.mark.parametrize("count", [1, 20_000])
@pytest.mark.parametrize("already_linked", [False, True])
def test_existing_database_backfills_artist_links_once(tmp_path, count, already_linked):
    store = Charts(tmp_path / "legacy.sqlite3")
    store.initialize()
    credits = ["Afrojack, Aloe Blacc", "Earth, Wind & Fire", "Afrojack, Sia & David Guetta", "Afrojack"]
    old_names = [[credits[0]], [credits[1]], ["Afrojack, Sia", "David Guetta"], ["Afrojack"]]
    with closing(store.connect()) as db, db:
        db.execute("DROP TABLE chart_migrations")
        db.execute("DROP TABLE track_artists")
        db.execute("DROP TABLE artists")
        db.execute("INSERT INTO charts VALUES ('chart', 'Old chart', 'old chart')")
        db.executemany(
            "INSERT INTO editions(id, chart_id, year, week) VALUES (?, 'chart', ?, 0)",
            [(f"edition-{index}", 2000 + index) for index in range((count + 1999) // 2000)],
        )
        db.executemany(
            "INSERT INTO tracks VALUES (?, ?, ?, ?, ?)",
            [
                (
                    f"{index:032x}",
                    credits[index % 4],
                    f"Song {index}",
                    credits[index % 4].casefold(),
                    f"song {index}",
                )
                for index in range(count)
            ],
        )
        db.executemany(
            "INSERT INTO entries VALUES (?, ?, ?, ?)",
            [
                (f"{index:032x}", f"edition-{index // 2000}", index % 2000 + 1, f"{index:032x}")
                for index in range(count)
            ],
        )
        original = {
            table: [tuple(row) for row in db.execute(f"SELECT * FROM {table} ORDER BY id")]
            for table in ("charts", "editions", "tracks", "entries")
        }
        if already_linked:
            db.executescript("""
                CREATE TABLE artists (
                    id TEXT PRIMARY KEY, name TEXT NOT NULL, name_key TEXT NOT NULL UNIQUE
                );
                CREATE TABLE track_artists (
                    track_id TEXT NOT NULL REFERENCES tracks(id) ON DELETE CASCADE,
                    artist_id TEXT NOT NULL REFERENCES artists(id), position INTEGER NOT NULL,
                    PRIMARY KEY(track_id, artist_id), UNIQUE(track_id, position)
                );
            """)
            for index in range(count):
                for position, name in enumerate(old_names[index % 4]):
                    db.execute(
                        "INSERT INTO artists VALUES (?, ?, ?) ON CONFLICT(name_key) DO NOTHING",
                        (name.casefold(), name, name.casefold()),
                    )
                    db.execute(
                        "INSERT INTO track_artists VALUES (?, ?, ?)",
                        (f"{index:032x}", name.casefold(), position),
                    )
            db.execute("""
                CREATE TRIGGER keep_correct_links BEFORE DELETE ON track_artists
                WHEN EXISTS (
                    SELECT 1 FROM tracks
                    WHERE id = OLD.track_id AND artist IN ('Earth, Wind & Fire', 'Afrojack')
                )
                BEGIN SELECT RAISE(ABORT, 'correct links must not be rewritten'); END
            """)
    store.initialize()
    assert store.artist_tracks("Aloe Blacc")
    assert store.track(f"{0:032x}")["artists"] == ["Afrojack", "Aloe Blacc"]
    if count > 1:
        assert store.track(f"{1:032x}")["artists"] == ["Earth, Wind & Fire"]
        assert store.track(f"{2:032x}")["artists"] == ["Afrojack", "Sia", "David Guetta"]
        if already_linked:
            with closing(store.connect()) as db:
                assert (
                    db.execute(
                        "SELECT artist_id FROM track_artists WHERE track_id = ? AND position = 2",
                        (f"{2:032x}",),
                    ).fetchone()[0]
                    == "david guetta"
                )
    with closing(store.connect()) as db:
        for table, rows in original.items():
            assert [tuple(row) for row in db.execute(f"SELECT * FROM {table} ORDER BY id")] == rows
        assert db.execute("SELECT COUNT(DISTINCT track_id) FROM track_artists").fetchone()[0] == count
        assert db.execute("SELECT COUNT(*) FROM track_artists").fetchone()[0] == (2 if count == 1 else 35_000)
        assert db.execute(
            """SELECT COUNT(*) FROM track_artists JOIN artists ON artists.id = artist_id
            WHERE name_key = 'aloe blacc'"""
        ).fetchone()[0] == (1 if count == 1 else 5_000)
        assert db.execute(
            """SELECT COUNT(*) FROM track_artists JOIN artists ON artists.id = artist_id
            WHERE name_key = 'earth, wind & fire'"""
        ).fetchone()[0] == (0 if count == 1 else 5_000)
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
        first = [tuple(row) for row in db.execute("SELECT * FROM track_artists ORDER BY track_id, position")]
        artists = [tuple(row) for row in db.execute("SELECT * FROM artists ORDER BY id")]
        db.execute("""
            CREATE TRIGGER prevent_relink BEFORE DELETE ON track_artists
            BEGIN SELECT RAISE(ABORT, 'unchanged links must not be rewritten'); END
        """)
    store.initialize()
    with closing(store.connect()) as db:
        assert [
            tuple(row) for row in db.execute("SELECT * FROM track_artists ORDER BY track_id, position")
        ] == first
        assert [tuple(row) for row in db.execute("SELECT * FROM artists ORDER BY id")] == artists


def test_artist_credit_migration_rolls_back_and_retries(charts):
    charts.save(
        "Top 40", 2026, 1, [{"position": 1, "artist": "Afrojack, Aloe Blacc", "title": "In My World"}]
    )
    track = charts.artist_tracks("Aloe Blacc")[0]
    with closing(charts.connect()) as db, db:
        db.execute("DELETE FROM chart_migrations")
        db.execute("DELETE FROM track_artists WHERE track_id = ?", (track["track_id"],))
        db.execute("INSERT INTO artists VALUES ('combined', 'Afrojack, Aloe Blacc', 'afrojack, aloe blacc')")
        db.execute("INSERT INTO track_artists VALUES (?, 'combined', 0)", (track["track_id"],))
        db.execute("""
            CREATE TRIGGER fail_relink BEFORE INSERT ON track_artists
            BEGIN SELECT RAISE(ABORT, 'simulated write failure'); END
        """)
    with pytest.raises(sqlite3.IntegrityError, match="simulated write failure"):
        charts.initialize()
    with closing(charts.connect()) as db, db:
        assert db.execute("SELECT COUNT(*) FROM chart_migrations").fetchone()[0] == 0
        assert (
            db.execute(
                "SELECT artist_id FROM track_artists WHERE track_id = ?", (track["track_id"],)
            ).fetchone()[0]
            == "combined"
        )
        db.execute("DROP TRIGGER fail_relink")
    charts.initialize()
    assert charts.track(track["track_id"])["artists"] == ["Afrojack", "Aloe Blacc"]
    assert charts.track_stats(track["track_id"])["editions"] == 1


def test_artist_info_matches_exactly_caches_and_drops_unsafe_links(charts):
    def responses(url, kwargs):
        if url.endswith("/artist"):
            return Reply(
                {
                    "artists": [
                        {"id": "x", "name": "Queen Mother", "score": 100},
                        {"id": "a" * 8 + "-" * 28, "name": "Queen", "score": 98},
                    ]
                }
            )
        return Reply(
            {
                "id": "0383dadf-2a4e-4d10-a46a-e9e041da8eb3",
                "name": "Queen",
                "type": "Group",
                "country": "GB",
                "life-span": {"begin": "1970", "ended": False},
                "genres": [{"name": "rock", "count": 5}],
                "relations": [
                    {"type": "official homepage", "url": {"resource": "https://queenonline.com/"}},
                    {"type": "social network", "url": {"resource": "javascript:alert(1)"}},
                ],
            }
        )

    lookup, calls = lookup_with(charts, responses)
    info = lookup.artist("Queen")
    assert info["status"] == "ok"
    assert info["genres"] == ["rock"] and info["begin"] == "1970"
    assert info["links"] == [{"kind": "website", "url": "https://queenonline.com/"}]
    assert "User-Agent" in calls[0][1]["headers"]
    assert lookup.artist("queen") == info
    assert len(calls) == 2


def test_artist_info_missing_unavailable_and_disabled(charts):
    lookup, _ = lookup_with(charts, lambda url, kwargs: Reply({"artists": []}))
    assert lookup.artist("Nobody")["status"] == "missing"
    failing, _ = lookup_with(charts, lambda url, kwargs: Reply({}, 503))
    assert failing.artist("Queen")["status"] == "unavailable"
    off = Lookup(charts, "0.0.0", enabled=False)
    assert off.artist("Queen") == {"status": "disabled"}
    assert off.listen("t", "Queen", "Radio Ga Ga")["preview"] is None


def test_listen_accepts_only_matching_apple_hosts(charts):
    good = {
        "artistName": "Queen",
        "trackName": "Bohemian Rhapsody (Remastered)",
        "previewUrl": "https://audio-ssl.itunes.apple.com/p.m4a",
        "trackViewUrl": "https://music.apple.com/x",
        "artworkUrl100": "https://is1-ssl.mzstatic.com/image/100x100bb.jpg",
    }
    evil = {**good, "previewUrl": "https://evil.example/p.m4a"}
    lookup, _ = lookup_with(charts, lambda url, kwargs: Reply({"results": [evil, good]}))
    result = lookup.listen("a" * 32, "Queen", "Bohemian Rhapsody")
    assert result["preview"] == good["previewUrl"] and result["apple_url"] == good["trackViewUrl"]
    assert result["cover"] == "https://is1-ssl.mzstatic.com/image/400x400bb.jpg"
    assert "Queen%20Bohemian%20Rhapsody" in result["spotify"]
    other, _ = lookup_with(charts, lambda url, kwargs: Reply({"results": [evil]}))
    assert other.listen("b" * 32, "Queen", "Bohemian Rhapsody")["preview"] is None
    assert safe_url("http://insecure.example") is None


def test_artist_image_needs_exact_name_and_trusted_host(charts):
    data = [
        {"name": "Queen Latifah", "picture_big": "https://cdn-images.dzcdn.net/other.jpg"},
        {"name": "Queen", "picture_big": "https://cdn-images.dzcdn.net/queen.jpg"},
    ]
    lookup, calls = lookup_with(charts, lambda url, kwargs: Reply({"data": data}))
    assert lookup.image("Queen") == {"image": "https://cdn-images.dzcdn.net/queen.jpg"}
    assert lookup.image("queen") == {"image": "https://cdn-images.dzcdn.net/queen.jpg"}
    assert len(calls) == 1
    evil, _ = lookup_with(
        charts,
        lambda url, kwargs: Reply(
            {"data": [{"name": "Eagles", "picture_big": "https://evil.example/e.jpg"}]}
        ),
    )
    assert evil.image("Eagles") == {"image": None}


RECORDING_ID = "b1a9c0e9-d987-4042-ae91-78d6a3267d69"


def recording(**changes):
    return {
        "id": RECORDING_ID,
        "title": "Bohemian Rhapsody",
        "score": 100,
        "artist-credit": [{"name": "Queen", "artist": {"name": "Queen"}}],
        "first-release-date": "1975-10-31",
        "genres": [{"name": "rock", "count": 5}, {"name": "Rock", "count": 1}],
        **changes,
    }


@pytest.mark.parametrize("release_date", ["1975", "1975-10", "1975-10-31", None])
def test_metadata_backfills_imports_preserves_precision_and_survives_restart(charts, release_date):
    detail = recording(**{"first-release-date": release_date})
    lookup, calls = lookup_with(
        charts, lambda url, _: Reply({"recordings": [detail]} if url.endswith("/recording") else detail)
    )
    assert lookup.backfill_one()
    track = charts.artist_tracks("Queen")[0]
    assert track["release_date"] == release_date
    assert track["genres"] == ["rock"]
    assert track["metadata_status"] == "ok"
    assert track["recording_mbid"] == RECORDING_ID
    assert calls[0][1]["params"]["query"] == 'recording:"Bohemian Rhapsody" AND artist:"Queen"'
    assert calls[1][1]["params"]["inc"] == "artists+genres"
    assert calls[0][1]["headers"]["User-Agent"].startswith("HitRadar/")
    for result in (
        charts.track(track["track_id"]),
        charts.track_stats(track["track_id"]),
        charts.library({}, "title", False, 0)["rows"][0],
        charts.entries(charts.editions()[0]["id"], "", 0)["rows"][0],
    ):
        assert result["release_date"] == release_date and result["genres"] == ["rock"]
    charts.save("Top 2000", 2024, 0, [{"position": 1, "artist": "Queen", "title": "Bohemian Rhapsody"}])
    charts.initialize()
    restarted = Lookup(charts, "0.0.0", get=lambda *_args, **_kwargs: pytest.fail("repeat lookup"))
    assert not restarted.backfill_one()
    assert charts.track(track["track_id"])["genres"] == ["rock"]
    charts.save("Weekly", 2025, 1, [{"position": 1, "artist": "Queen", "title": "New song"}])
    new = charts.library({"q": "New song"}, "title", False, 0)["rows"][0]
    assert new["metadata_status"] == "pending"


@pytest.mark.parametrize(
    "results,status",
    [
        ([], "missing"),
        ([recording(title="Bohemian Rhapsody (Live)")], "missing"),
        ([recording(**{"artist-credit": [{"name": "Queen Mother"}]})], "missing"),
        ([recording(score=89)], "missing"),
        ([recording(), recording(id="c1a9c0e9-d987-4042-ae91-78d6a3267d69")], "ambiguous"),
    ],
)
def test_metadata_rejects_wrong_or_ambiguous_recordings(charts, results, status):
    lookup, calls = lookup_with(charts, lambda *_: Reply({"recordings": results}))
    assert lookup.backfill_one()
    track = charts.artist_tracks("Queen")[0]
    assert track["release_date"] is None and track["genres"] == []
    assert track["metadata_status"] == status
    assert len(calls) == 1
    assert not lookup.backfill_one()


def test_metadata_matches_all_collaborators_and_does_not_inherit_artist_genres(charts):
    lookup, _ = lookup_with(
        charts,
        lambda url, _: Reply(
            {"recordings": [recording()]} if url.endswith("/recording") else recording(genres=[])
        ),
    )
    assert lookup.track_metadata("Queen feat. David Bowie", "Bohemian Rhapsody") == {"status": "missing"}
    payload = lookup.track_metadata("Queen", "Bohemian Rhapsody")
    assert payload["status"] == "ok" and payload["genres"] == []
    collaboration = recording(**{"artist-credit": [{"name": "Queen"}, " & ", {"name": "David Bowie"}]})
    lookup, _ = lookup_with(
        charts,
        lambda url, _: Reply(
            {"recordings": [collaboration]} if url.endswith("/recording") else collaboration
        ),
    )
    assert lookup.track_metadata("Queen feat. David Bowie", "Bohemian Rhapsody")["status"] == "ok"


@pytest.mark.parametrize("release_date", ["1975-13", "1975-02-30", "1975-00-01", "1975-1", "0000"])
def test_metadata_rejects_invalid_dates(charts, release_date):
    detail = recording(**{"first-release-date": release_date})
    lookup, _ = lookup_with(
        charts, lambda url, _: Reply({"recordings": [detail]} if url.endswith("/recording") else detail)
    )
    assert lookup.track_metadata("Queen", "Bohemian Rhapsody")["status"] == "unavailable"


def test_metadata_outage_retry_keeps_existing_data_and_disabled_stays_pending(charts, caplog):
    lookup, _ = lookup_with(
        charts,
        lambda url, _: Reply({"recordings": [recording()]} if url.endswith("/recording") else recording()),
    )
    lookup.backfill_one()
    track_id = charts.artist_tracks("Queen")[0]["track_id"]
    with closing(charts.connect()) as db, db:
        db.execute("UPDATE track_metadata SET retry_at = 0")
    failing, calls = lookup_with(charts, lambda *_: Reply({}, 503))
    assert failing.backfill_one()
    assert not failing.backfill_one()
    assert len(calls) == 1
    track = charts.track(track_id)
    assert track["release_date"] == "1975-10-31" and track["genres"] == ["rock"]
    assert track["metadata_status"] == "unavailable"
    assert "Track metadata lookup unavailable" in caplog.text
    with closing(charts.connect()) as db, db:
        db.execute("UPDATE track_metadata SET retry_at = 0")
    assert lookup.backfill_one()
    charts.save("Weekly", 2025, 1, [{"position": 1, "artist": "Queen", "title": "New song"}])
    disabled = Lookup(charts, "0.0.0", enabled=False, get=lambda *_: pytest.fail("disabled lookup"))
    assert not disabled.backfill_one()
    new = charts.library({"q": "New song"}, "title", False, 0)["rows"][0]
    assert new["metadata_status"] == "pending"


def test_metadata_upgrade_preserves_tracks_and_queues_legacy_database(charts):
    with closing(charts.connect()) as db, db:
        before = [tuple(row) for row in db.execute("SELECT * FROM tracks")]
        entries = [tuple(row) for row in db.execute("SELECT * FROM entries")]
        db.execute("DROP TABLE track_metadata")
    charts.initialize()
    with closing(charts.connect()) as db:
        assert [tuple(row) for row in db.execute("SELECT * FROM tracks")] == before
        assert [tuple(row) for row in db.execute("SELECT * FROM entries")] == entries
        row = db.execute("SELECT * FROM track_metadata").fetchone()
        assert row["status"] == "pending" and row["retry_at"] == 0
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
    charts.initialize()
    with closing(charts.connect()) as db:
        assert db.execute("SELECT COUNT(*) FROM track_metadata").fetchone()[0] == 1
        actual = [
            " ".join(
                db.execute("SELECT sql FROM sqlite_master WHERE name = ?", (name,)).fetchone()[0].split()
            )
            for name in ("track_metadata", "track_metadata_retry")
        ]
    snapshot = Path(__file__).resolve().parents[1] / "docs" / "schema" / "v0.1.47-track-metadata.sql"
    expected = [
        " ".join(statement.split()) for statement in snapshot.read_text().split(";") if statement.strip()
    ]
    assert actual == expected


@pytest.mark.parametrize("response", [[], {"recordings": [None]}, {"recordings": [recording()], "count": 26}])
def test_metadata_does_not_guess_from_malformed_or_truncated_search(charts, response):
    lookup, calls = lookup_with(charts, lambda *_: Reply(response))
    assert lookup.backfill_one()
    track = charts.artist_tracks("Queen")[0]
    assert track["metadata_status"] == (
        "ambiguous" if isinstance(response, dict) and "count" in response else "unavailable"
    )
    assert track["release_date"] is None and track["genres"] == []
    assert len(calls) == 1


def test_recording_metadata_shares_artist_lookup_rate_limit(charts, monkeypatch):
    sleeps = []
    monkeypatch.setattr("artists.time.sleep", sleeps.append)
    lookup, _ = lookup_with(
        charts,
        lambda url, _: Reply({"recordings": [recording()]} if url.endswith("/recording") else recording()),
    )
    lookup.musicbrainz("artist", {})
    assert lookup.track_metadata("Queen", "Bohemian Rhapsody")["status"] == "ok"
    assert len(sleeps) == 2 and all(wait >= 1 for wait in sleeps)


def test_metadata_search_preserves_punctuation_and_quotes_query_literals(charts):
    lookup, calls = lookup_with(charts, lambda *_: Reply({"recordings": []}))
    lookup.track_metadata("Guns N' Roses", 'Don\'t "Stop" \\ Now')
    assert calls[0][1]["params"]["query"] == (
        'recording:"Don\'t \\"Stop\\" \\\\ Now" AND artist:"Guns N\' Roses"'
    )


def test_metadata_does_not_mix_data_from_changed_recording(charts, caplog):
    lookup, _ = lookup_with(
        charts,
        lambda url, _: Reply({"recordings": [recording()]} if url.endswith("/recording") else recording()),
    )
    lookup.backfill_one()
    with closing(charts.connect()) as db, db:
        db.execute("UPDATE track_metadata SET retry_at = 0")
    different = recording(id="c1a9c0e9-d987-4042-ae91-78d6a3267d69", genres=[{"name": "pop", "count": 1}])
    lookup, _ = lookup_with(
        charts, lambda url, _: Reply({"recordings": [different]} if url.endswith("/recording") else different)
    )
    assert lookup.backfill_one()
    track = charts.artist_tracks("Queen")[0]
    assert track["metadata_status"] == "ambiguous"
    assert track["genres"] == ["rock"] and track["recording_mbid"] == RECORDING_ID
    assert "keeping existing data" in caplog.text
