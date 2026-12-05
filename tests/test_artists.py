import pytest
import requests

from artists import Lookup, safe_url
from charts import Charts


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
    assert charts.track(tracks[0]["track_id"]) == {"artist": "Queen", "title": "Bohemian Rhapsody"}
    assert charts.artist_tracks("Nobody") == []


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
