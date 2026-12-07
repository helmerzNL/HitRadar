import asyncio
from html import unescape

import pytest

import app
from auth import Auth
from charts import Charts


def rows(*titles):
    return [
        {"position": index, "artist": "Artist " + title, "title": title}
        for index, title in enumerate(titles, 1)
    ]


def test_compare_follows_records_across_editions_including_outside_the_range(tmp_path):
    store = Charts(tmp_path / "charts.sqlite3")
    store.initialize()
    first = store.save("Top", 1990, 0, rows("A", "B", "C", "D"))
    second = store.save("Top", 1991, 0, rows("C", "A", "E", "F", "B"))
    third = store.save("Other", 1992, 0, rows("B", "Z"))
    result = store.compare([first, second, third], 1, 2)
    assert [edition["id"] for edition in result["editions"]] == [first, second, third]
    assert result["editions"][0]["entries"] == 4
    assert [row["title"] for row in result["editions"][1]["rows"]] == ["C", "A"]
    assert result["editions"][0]["rows"][0]["artists"] == ["Artist A"]
    by_title = {
        row["title"]: result["positions"][row["track_id"]]
        for edition in result["editions"]
        for row in edition["rows"]
    }
    assert by_title["A"] == {first: 1, second: 2}
    assert by_title["B"] == {first: 2, second: 5, third: 1}
    assert by_title["C"] == {first: 3, second: 1}
    assert set(by_title) == {"A", "B", "C", "Z"}
    assert store.compare([first, "0" * 32], 1, 10) is None
    assert store.compare([first, second], 99, 10)["editions"][0]["rows"] == []


def test_compare_api_validates_input_and_requires_an_account(monkeypatch, tmp_path):
    monkeypatch.setenv("HITRADAR_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(
        Auth,
        "account_for_token",
        lambda _, token: (
            {"id": token, "name": token, "avatar": False, "owner": False} if token == "member" else None
        ),
    )

    async def check():
        async with app.create_app().test_app() as instance:
            store = instance.app.extensions["import_jobs"].charts
            one = store.save("Top", 1990, 0, rows("A", "B"))
            two = store.save("Top", 1991, 0, rows("B", "A"))
            three = store.save("Top", 1992, 0, rows("B"))
            many = [store.save("Many", 1950 + number, 0, rows("A")) for number in range(31)]
            client = instance.app.test_client(use_cookies=False)
            member = {"Cookie": "hitradar-local=member"}

            def query(*ids, **extra):
                return "/api/charts/compare?" + "&".join(
                    [f"edition={i}" for i in ids] + [f"{k}={v}" for k, v in extra.items()]
                )

            assert (await client.get(query(one, two))).status_code == 401
            response = await client.get(query(one, two, three, limit=1), headers=member)
            assert response.status_code == 200
            assert response.headers["Cache-Control"] == "no-store"
            data = await response.get_json()
            assert [len(edition["rows"]) for edition in data["editions"]] == [1, 1, 1]
            for bad in (
                query(one),
                query(*many),
                query(one, one),
                query(one, "nothex"),
                query(one, two, start=0),
                query(one, two, limit=0),
                query(one, two, limit=201),
                query(one, two, start="x"),
            ):
                assert (await client.get(bad, headers=member)).status_code == 400, bad
            thirty = await client.get(query(*many[:30], limit=1), headers=member)
            assert thirty.status_code == 200
            assert len((await thirty.get_json())["editions"]) == 30
            assert (await client.get(query(one, "0" * 32), headers=member)).status_code == 404
            assert (await client.get(query(one, two), headers={})).status_code == 401

    asyncio.run(check())


def test_compare_page_is_localized_in_every_language(monkeypatch, tmp_path):
    monkeypatch.setenv("HITRADAR_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(
        Auth,
        "account_for_token",
        lambda _, token: (
            {"id": token, "name": token, "avatar": False, "owner": False} if token == "member" else None
        ),
    )

    async def check():
        async with app.create_app().test_app() as instance:
            client = instance.app.test_client(use_cookies=False)
            member = {"Cookie": "hitradar-local=member"}
            assert 'id="compare-form"' not in await (await client.get("/compare")).get_data(as_text=True)
            for locale, copy in app.CHART_MESSAGES.items():
                response = await client.get("/compare?lang=" + locale, headers=member)
                html = await response.get_data(as_text=True)
                assert response.status_code == 200
                assert response.headers["Cache-Control"] == "no-store"
                assert f'<h1 id="chart-compare-title">{copy["compare"]}</h1>' in html
                assert 'src="/static/compare.js' in html and 'aria-current="page"' in html
                assert 'id="compare-slots"' in html and "{{" not in html

    asyncio.run(check())


@pytest.mark.parametrize("key", ["compare", "compare_help", "compare_slot", "compare_range", "compare_to"])
def test_compare_texts_exist_in_all_languages(key):
    assert all(key in copy and copy[key] for copy in app.CHART_MESSAGES.values())


def test_back_link_keeps_a_fallback_and_a_translated_label_for_returning(monkeypatch, tmp_path):
    monkeypatch.setenv("HITRADAR_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(
        Auth,
        "account_for_token",
        lambda _, token: (
            {"id": token, "name": token, "avatar": False, "owner": False} if token == "member" else None
        ),
    )

    async def check():
        async with app.create_app().test_app() as instance:
            track = instance.app.extensions["import_jobs"].charts.save("Top", 1990, 0, rows("A"))
            track_id = instance.app.extensions["import_jobs"].charts.entries(track, "", 0)["rows"][0][
                "track_id"
            ]
            client = instance.app.test_client(use_cookies=False)
            member = {"Cookie": "hitradar-local=member"}
            pages = ("/track?id=" + track_id, "/artist?name=Artist%20A")
            for locale, copy in app.CHART_MESSAGES.items():
                for page in pages:
                    html = unescape(
                        await (await client.get(f"{page}&lang={locale}", headers=member)).get_data(
                            as_text=True
                        )
                    )
                    assert f'href="/?lang={locale}" data-previous="{copy["back_previous"]}"' in html
                    assert f"<span>{copy['back']}</span>" in html

    asyncio.run(check())
