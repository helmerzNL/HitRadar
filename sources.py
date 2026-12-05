import csv
import io
import json
import re
import threading
import time
from datetime import date
from html.parser import HTMLParser

import requests

from charts import FILE_LIMIT, ImportProblem, artist_credit, parse_file

NPO = "https://www.nporadio2.nl"
TOP40 = "https://www.top40.nl"


class SourcePage(HTMLParser):
    def __init__(self):
        super().__init__()
        self.stack = []
        self.title = []
        self.next_data = []
        self.rows = []
        self.row = None
        self.row_depth = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        classes = attrs.get("class", "").split()
        field = self.stack[-1][1] if self.stack else None
        if "top40-list__item" in classes:
            self.row = {"position": [], "artist": [], "title": []}
            self.row_depth = len(self.stack)
        if tag == "title" and any(item[0] == "head" for item in self.stack):
            field = "page_title"
        elif tag == "script" and attrs.get("id") == "__NEXT_DATA__":
            field = "next_data"
        elif tag in {"svg", "script", "style"}:
            field = None
        elif "top40-list__item__info__position" in classes:
            field = "position"
        elif tag == "h2" and "top40-list__item__title" in classes:
            field = "title"
        elif tag == "p" and "top40-list__item__credit" in classes:
            field = "artist"
        if tag not in {
            "area",
            "base",
            "br",
            "col",
            "embed",
            "hr",
            "img",
            "input",
            "link",
            "meta",
            "source",
            "wbr",
        }:
            self.stack.append((tag, field))

    def handle_endtag(self, tag):
        index = next((i for i in range(len(self.stack) - 1, -1, -1) if self.stack[i][0] == tag), None)
        if index is None:
            return
        del self.stack[index:]
        if self.row is not None and len(self.stack) <= self.row_depth:
            self.rows.append({name: " ".join("".join(parts).split()) for name, parts in self.row.items()})
            self.row = None
            self.row_depth = None

    def handle_data(self, data):
        field = self.stack[-1][1] if self.stack else None
        if field == "page_title":
            self.title.append(data)
        elif field == "next_data":
            self.next_data.append(data)
        elif self.row is not None and field in self.row:
            self.row[field].append(data)


def page(content):
    result = SourcePage()
    result.feed(content.decode("utf-8"))
    return result


def normalized(rows, count):
    if any(not isinstance(row[name], str) for row in rows for name in ("artist", "title")):
        raise ImportProblem("source_layout")
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer)
    writer.writerow(("position", "artist", "title"))

    # Historical NPO text fields contain leading BOMs and nonbreaking spaces.
    def clean(value):
        return " ".join(value.strip().strip("\ufeff").split())

    writer.writerows((row["position"], clean(row["artist"]), clean(row["title"])) for row in rows)
    content = buffer.getvalue()
    parsed = parse_file("source.csv", content.encode("utf-8"))
    if [row["position"] for row in parsed] != list(range(1, count + 1)):
        raise ImportProblem("source_layout")
    return content, parsed


class Sources:
    def __init__(self, version):
        self.version = version
        self.lock = threading.Lock()
        self.next_request = 0
        self.catalogs = {}

    def download(self, url):
        time.sleep(max(0, self.next_request - time.monotonic()))
        self.next_request = time.monotonic() + 1
        try:
            with requests.get(
                url,
                headers={"User-Agent": f"HitRadar/{self.version} (+https://github.com/helmerzNL/HitRadar)"},
                timeout=(5, 20),
                allow_redirects=False,
                stream=True,
            ) as response:
                if response.status_code == 404:
                    raise ImportProblem("source_missing")
                if response.status_code != 200:
                    raise ImportProblem("source_unavailable")
                content = bytearray()
                for chunk in response.iter_content(64 * 1024):
                    content.extend(chunk)
                    if len(content) > FILE_LIMIT:
                        raise ImportProblem("source_layout")
                return bytes(content)
        except requests.RequestException as error:
            raise ImportProblem("source_unavailable") from error

    def catalog_locked(self, source):
        cached = self.catalogs.get(source)
        if cached and cached[0] > time.monotonic():
            return cached[1]
        if source == "top2000":
            data = json.loads("".join(page(self.download(f"{NPO}/top2000")).next_data))
            chart = next(
                item["payload"]
                for item in data["props"]["pageProps"]["contentItems"]
                if item.get("payload", {}).get("slug") == "top-2000"
            )
            editions = {}
            for edition in chart["allCmsChartEditions"]:
                year = int(edition["chartDate"][:4])
                slug = edition["slug"]
                if 1999 <= year <= date.today().year + 1 and re.fullmatch(r"[a-z0-9-]+", slug):
                    editions[year] = slug
            if not editions:
                raise ImportProblem("source_layout")
            catalog = {"chart": "Top 2000", "years": sorted(editions), "editions": editions}
        else:
            title = "".join(page(self.download(f"{TOP40}/top40")).title)
            match = re.fullmatch(r"Top 40-lijst van week (\d{1,2}), (\d{4})", title.strip())
            if (
                not match
                or not 1 <= int(match[1]) <= 53
                or not 1965 <= int(match[2]) <= date.today().year + 1
            ):
                raise ImportProblem("source_layout")
            catalog = {
                "chart": "Top 40",
                "years": list(range(1965, int(match[2]) + 1)),
                "latest_week": int(match[1]),
            }
        self.catalogs[source] = time.monotonic() + 3600, catalog
        return catalog

    def catalog(self, source):
        with self.lock:
            try:
                catalog = self.catalog_locked(source)
                return {name: value for name, value in catalog.items() if name != "editions"}
            except ImportProblem:
                raise
            except (ValueError, KeyError, TypeError, StopIteration) as error:
                raise ImportProblem("source_layout") from error

    def fetch(self, source, year, week):
        with self.lock:
            try:
                catalog = self.catalog_locked(source)
                if year not in catalog["years"] or (source == "top2000" and week != 0):
                    raise ImportProblem("source_missing")
                if source == "top2000":
                    slug = catalog["editions"][year]
                    url = f"{NPO}/api/charts/{slug}"
                    data = json.loads(self.download(url))
                    if data["slug"] != slug or int(data["chartDate"][:4]) != year:
                        raise ImportProblem("source_layout")
                    rows = [
                        {
                            "position": item["position"]["current"],
                            "artist": item["track"]["artist"],
                            "title": item["track"]["title"],
                        }
                        for item in data["positions"]
                    ]
                    count = 2000
                else:
                    if not 1 <= week <= 53 or (
                        year == catalog["years"][-1] and week > catalog["latest_week"]
                    ):
                        raise ImportProblem("source_missing")
                    url = f"{TOP40}/top40/{year}/week-{week}"
                    document = page(self.download(url))
                    if "".join(document.title).strip() != f"Top 40-lijst van week {week}, {year}":
                        raise ImportProblem("source_missing")
                    rows = [row for row in document.rows if row["position"] != "-"]
                    for row in rows:
                        row["artist"] = artist_credit(row["artist"])
                    count = 40
                content, rows = normalized(rows, count)
                return {
                    "chart": catalog["chart"],
                    "year": year,
                    "week": week,
                    "url": url,
                    "content": content,
                    "rows": rows[:20],
                    "count": len(rows),
                }
            except ImportProblem as error:
                if str(error).startswith("source_"):
                    raise
                raise ImportProblem("source_layout") from error
            except (ValueError, KeyError, TypeError, StopIteration) as error:
                raise ImportProblem("source_layout") from error
