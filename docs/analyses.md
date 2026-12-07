# Chart history analyses

Analyze uses imported data only, the existing Quart / SQLite / vanilla-JavaScript stack and local SVG rendering.
There are no metadata providers or new dependencies. The owner imports from the **Charts** page header; all signed-in
accounts can analyze the shared chart library, but saved definitions are private to their account.

## Definition v1

Every field below is required; unknown fields, arbitrary SQL, release-year calculations and invalid types are rejected.

```json
{
  "version": 1,
  "chart_id": "32-lowercase-hex-chart-id",
  "cadence": "annual",
  "start": {"year": 2022, "week": 0},
  "end": {"year": 2025, "week": 0},
  "calculation": "stability",
  "top_n": 25,
  "threshold": 2,
  "limit": 10,
  "track_ids": [],
  "presentation": "both"
}
```

`chart_id` must be an actual 32-character lowercase hex chart ID. `calculation` is `stability`, `evolution`,
`movement`, `artists` or `report`. `presentation` is `both` (graph and table) or `table`. Graphs are browser-rendered
from bounded results, not full chart dumps.

- Inclusive `(year, week)` boundaries, ordered chronologically. Years 1900–9999.
- `annual` includes only `week=0` editions. `weekly` uses the source's week calendar: ISO for ordinary charts,
  publisher weeks 1–53 for the immutable `Top 40` import identity, even when its display name has been edited.
  Publisher chronology uses 52 week slots per year, extended to 53 when a week 53 is imported anywhere in that
  chart/year or explicitly included as a boundary. This keeps 53 distinct from next year's week 1 and does not
  invent an unavailable extra week in every ordinary 52-week publisher year. Gap counts use this disclosed
  available-data convention, not a claim that every missing slot was published.
  Annual and weekly observations are never mixed. This is a continuous interval, not a recurring week-number filter.
- `top_n`: 1–100, default 25; ranks stay original, never renumbered.
- `threshold`: 0–100, default 2; applies only to stability.
- `limit`: 1–50 rows per pair for movement or per edition for artist representation; default 10.
- `track_ids`: 1–10 unique existing IDs belonging to the selected chart for evolution; empty for other calculations.
- Maximum 60 selected editions and 100,000 distinct `(edition, track)` observations per run. Too-large selections
  are rejected explicitly, not silently truncated. At most 2,950 movement / 3,000 artist result rows,
  600 evolution rows or 59 stability rows. Bar graphs display the first 12 chronological result rows; the full
  returned table remains accessible. Track search returns at most 20 matches; sources at most 400 chart/type groups.
- Missing imported editions are reported between available editions and at range boundaries. A completely empty
  range has an explicit empty result. Null positions are **not observed**, never zero.
- All calculations use a consistent SQLite read snapshot; duplicate tracks in one imported edition use `MIN(position)`.
  Existing import behavior (including partial/re-imported editions) is unchanged.

## Calculations

**Stability:** compare each adjacent available pair inside the selected range (not a comparison against an edition
outside the range). A pair spanning missing editions is still compared and explicitly marked with its gap.
Baseline = observed distinct tracks in the previous top N. Among tracks remaining in both top Ns: `unchanged`
is identical rank; `near_same` is `0 < absolute change <= threshold`; `moved` is beyond the threshold.
`stability_pct = 100 * (unchanged + near_same) / baseline`, or null for an empty baseline.
`left_top` includes both `left_top_still_chart` (observed below N) and `left_chart` (absent from the imported edition).
`entered_top` counts current top-N tracks not in the previous top N, including previous lower-ranked tracks.
Absence from an import does **not** establish absence from a complete real-world chart.

**Evolution:** selected track positions in every available edition, including null observations. Graph rank 1 is at
the top; lines break at null positions or edition gaps. Selected tracks outside the range remain null.

**Movement:** tracks observed in both adjacent available editions and in either top N; nonzero rank changes sorted
by descending absolute size with deterministic artist/title/ID tie-breaks. Positive = previous rank minus current rank
(rising), negative = falling. New arrivals and exits have no fictitious ranks.

**Artists:** count distinct top-N tracks grouped by normalized imported artist credit. Collaborations stay together
as recorded. Share denominator is the whole observed top-N cohort, not just the displayed groups. Sort by count
descending then artist.

**Report (automatic analysis):** one call that summarises the range; `track_ids` is empty. Only ranks within `top_n`
(default 100 = whole chart) are used and adjacent editions are compared exactly as above. The result carries
`report` instead of `rows` (`empty` is only true when the range has no editions): `overview`, `distribution`
(moves between adjacent editions bucketed into `big_rise`/`small_rise`/`steady`/`small_fall`/`big_fall`, plus
`unchanged`; steady = within `threshold` places, large = at least `max(10, threshold + 1)` places), `risers` and
`fallers` (best single jump per track), `net_risers`/`net_fallers` (first vs last edition), `steadiness` (per
adjacent pair share of retained tracks within the threshold), `steady_tracks` (tracks that never moved more than
the threshold, at least two comparisons), `artists` (editions present, share and per-edition track counts),
`artists_always`, `artist_peak`, `longevity` (tracks per number of editions), `longest_runs`, `churn` (new / left /
retained per edition), `debuts`, `number_ones` and `volatile`. Lists hold at most `limit` rows.
`GET /api/analyze/latest?chart_id=…&cadence=annual|weekly&count=1–60` returns the `start`/`end` bounds of the most
recent imported editions for the quick-range control.

The browser draws the report as local SVG (`static/analyze_report.js`) and exports it without a server round trip:
PNG/SVG poster, print/PDF (charts redrawn light), summary text, JSON, CSV (text cells starting with `=+-@` are
prefixed against spreadsheet formula injection) and a link of the form `/analyze#r=<base64url definition>`. The link
holds only the definition; opening it requires a normal sign-in and runs on the recipient's own data.

**PDF report:** every analysis (not only the automatic report) can be exported as a coloured A4 PDF
(`static/analyze_pdf.js`). A neutral document description (title, key figures, findings, charts, tables) is laid out
as SVG pages in the light theme with the chosen accent colour, rasterised at 2x in the browser and written as a
minimal PDF (JPEG pages). The text is therefore an image, not selectable; use CSV/JSON for data. Tables are capped
at 200 rows with a notice. Nothing leaves the browser.

Original release years are not present in the track schema. Decade / release-year analysis is disabled with an
explanation in every locale; chart edition years are never reused as original release years.

## HTTP and persistence

- `GET /analyze`: native page (signed-out visitors get the existing login page).
- `GET /api/analyze/sources`: `{id, name, cadence, calendar, editions, first, last}` source groups; `name` is the
  current chart display name, `calendar` is `annual`, `iso` or `publisher`, and `first/last` encode
  `year * 100 + week`.
- `GET /api/analyze/tracks?chart_id=…&q=…`: bounded chart-scoped search, normalized literal substring matching,
  returning `{id, artist, title}`; query length 1–100.
- `POST /api/analyze/run`: definition above. Result has `definition`, `chart`, `calendar`, chronological `editions`
  (`id/year/week/label/missing_before`), `gaps` (`from/to/missing`), `boundary_gaps` (`side/missing`),
  `series` (evolution track metadata), `rows` and `empty`. Column keys follow the calculation definitions above.
- `GET /api/analyze/saved`: this account's `{id, name, definition, tracks}` records; `tracks` resolves saved
  evolution IDs to current title/artist display metadata.
- `POST /api/analyze/saved`: `{name, definition}`, returns ID as a JSON string.
- `PUT /api/analyze/saved/<id>`: same body, updates only this account's record; returns ID.
- `DELETE /api/analyze/saved/<id>`: deletes only this account's record; returns JSON null.

API requests require a valid existing account session. Every mutation and analysis POST requires the configured
exact `Origin`. POST/PUT body cap is 8 KiB, and definitions are at most 4 KiB serialized UTF-8; reverse proxies must
allow that body size and preserve `Cache-Control: no-store`. All Analyze pages/API responses are non-cacheable.
Names are printable, trimmed, 1–80 characters. Maximum 50 saved definitions per account, enforced transactionally.
No results, browser chart histories or raw SQL are persisted.

In `auth.sqlite3`, startup adds `saved_analyses(id TEXT PRIMARY KEY, account_id TEXT REFERENCES accounts(id)
ON DELETE CASCADE NOT NULL, name TEXT NOT NULL CHECK(length(name) BETWEEN 1 AND 80), definition TEXT NOT NULL
CHECK(length(definition) <= 4096))` and index `analyses_account(account_id)`. This additive, idempotent change preserves
existing authentication tables and chart data. Saved definitions remain in `auth.sqlite3` and are
preserved, not exported or replaced, by data-only ZIP backup/restore. Separate host pre-update
database backups include definitions and remain suitable for deployment rollback.
`docs/schema/v0.1.45-saved-analyses.sql` records the new table/index and the upgrade test checks it.
Analyze uses the existing maintenance request guard and cancellation-safe `finish_thread`, so a disconnected request
cannot release the restore lock while its database operation is still running. Upstream import workers and recovery
initialization remain unchanged.

Errors: 400 JSON `{error: definition|range|tracks|source|too_large|name|saved_limit}`, 404 `not_found`
(including attempts to change another account's record), 503 `storage`; existing 401/403 authentication/origin
and 413 body-limit responses remain explicit. The client shows localized errors, empty states and loading status.

## Isolated synthetic browser acceptance

Use an **empty new data directory** and disable external lookup/update checks. Do not copy production databases.
The repository's Python 3.15.2 environment is available through `uv run --locked`.

Create fixture editions with the public storage helper (no HTTP import bypass needed):

```python
from charts import Charts

charts = Charts(test_directory / "charts.sqlite3")
charts.initialize()
charts.save(
    "Synthetic Annual",
    2022,
    0,
    [
        {"position": 1, "artist": "Example A", "title": "One"},
        {"position": 2, "artist": "Example B", "title": "Two"},
        {"position": 25, "artist": "Example C", "title": "Three"},
    ],
)
charts.save(
    "Synthetic Annual",
    2023,
    0,
    [
        {"position": 2, "artist": "Example A", "title": "One"},
        {"position": 26, "artist": "Example B", "title": "Two"},
        {"position": 1, "artist": "Example D", "title": "Four"},
    ],
)
# Add 2025 to test annual gaps; use year=2020/week=53 and year=2021/week=1,3 for ISO boundaries.
```

To authenticate an isolated browser without a real passkey, initialize `Auth` with that same directory and
`origin="http://localhost:7272", rp_id="localhost", setup_code=""`. Insert a **synthetic** account with a random handle
into `accounts`, and a synthetic session row into `sessions`:
`(token=digest(random_token), expires=int(time.time())+3600, account_id=synthetic_account_id, step_up_until=0)`.
Use `secrets.token_urlsafe(32)` for the 43-character session token. Set the browser's `hitradar-local` cookie
to that token on `http://localhost:7272` (httpOnly, sameSite=Lax), using your local browser harness.
Keep the raw token only in the local acceptance process; never commit, log or publish it.
Use ID `owner` for the owner fixture or any other synthetic ID for a member; check both import visibility/403
and account-owned saved CRUD. The API uses this same browser session, not an additional token/header.

Start with `HITRADAR_DATA_DIR` pointing at the fixture directory, `HITRADAR_ORIGIN=http://localhost:7272`,
`HITRADAR_ARTIST_LOOKUP=false`, `HITRADAR_UPDATE_CHECK=false`:

```sh
uv run --locked hypercorn --bind 127.0.0.1:7272 --workers 0 app:app
```

Open `/analyze?lang=nl` or another supported locale. Check keyboard/drag preset choice, range steps, evolution search,
null/gap graph breaks, table output, save/load/update/delete, responsive light/dark themes and disabled metadata.
Stop with Ctrl+C or the exact helper shell ID when acceptance completes. No preview server is needed for backend tests.
