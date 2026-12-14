# Chart statistics

**Statistics** (`/statistics`) is separate from **Analyze**. All signed-in accounts can compute statistics;
saved definitions are private. The editor adds, removes and reorders real filter blocks by drag-and-drop,
with click/keyboard alternatives. Filters are shown in the editor, saved-definition preview and results.
Loading a definition restores its block order and settings; running recalculates against current imported data.

## Measures

- **Artist appearances:** one appearance per distinct track per imported edition. Reports distinct tracks,
  editions and charts per normalized imported artist credit. Collaborations remain together, not split.
- **Artists in multiple charts:** only credits observed in at least two distinct selected charts.
  Sort by chart count, then appearance count, then normalized credit.
- **Artists by number of tracks:** `artist_tracks`; sort by distinct tracks, then appearances, then credit. Includes highest position.
- **Artists by highest position:** `artist_peak`; sort by best original rank, then appearances, then credit.
- **Most-charted tracks:** `top_tracks`; one row per track with appearances, highest position, editions and charts.
  Combine with the artist filter for the full track overview of one artist.
- **Appearances per year:** `by_year`; one row per edition year, oldest first (the display limit keeps the earliest
  years; narrow the year filter to see later ones). Combine with the artist filter for an artist's development.
- **Comparison per chart:** `by_chart`; one row per selected chart with appearances, distinct artists/tracks,
  editions and highest position. Select several (yearly) charts to compare them.
- **Genre proportions:** locally cached MusicBrainz artist genres/tags, not verified track genres. No provider
  requests are made. Normalize and deduplicate labels; divide each track appearance equally among its labels.
  Missing labels contribute to a separate Unknown group. Display cache coverage as known/total appearances.
  Cached labels may be old and may include MusicBrainz tags. No release dates or track genres are inferred.

Shares use **all matching observations**, not only displayed groups. Artist ranking uses appearance count,
then normalized credit. Display 1–50 groups and report displayed/total group counts. Charts and tables show
the same returned groups. Annual and weekly editions both contribute to counts, with separate edition totals:
this is not a time-normalized popularity comparison. Missing imports are not fabricated as zero observations.
Duplicate track rows within an edition use the best imported rank before rank filtering.

## Definition and API

```json
{
  "version": 1,
  "metric": "cross_charts",
  "filters": [
    {"type": "charts", "ids": ["32-lowercase-hex-chart-id"]},
    {"type": "years", "min": 2020, "max": 2026},
    {"type": "positions", "min": 1, "max": 40},
    {"type": "artist", "value": "artist substring"},
    {"type": "genre", "value": "rock"}
  ],
  "limit": 10,
  "presentation": "both"
}
```

`metric` is `artists`, `cross_charts`, `artist_tracks`, `artist_peak`, `top_tracks`, `by_year`, `by_chart` or `genres`; `presentation` is `both` or `table`.
An empty filter list means the whole library. At most one block per type; all blocks use AND.
Charts within a block use OR (1–100 unique existing chart IDs). Years are inclusive edition years (1900–9999),
not release years; positions are inclusive original ranks (1–10000). Artist is a normalized literal substring,
genre a normalized exact cached label. Text values are printable, nonempty and at most 100 characters.
Unknown fields, invalid types, duplicate block types, arbitrary SQL and reversed ranges are rejected.
Block order is persisted but does not affect AND semantics.

The chart read uses one SQLite snapshot. The 100,000-observation cap applies **after chart/year/artist/rank
filters but before genre filtering**, with an explicit `too_large` error; no silent truncation.

- `GET /api/statistics/sources`: existing chart/type source groups from Analyze, deduplicated by chart ID in the editor.
- `POST /api/statistics/run`: definition above; returns definition, rows, group count, total appearances,
  distinct artists/tracks/editions/charts, annual/weekly edition totals, genre coverage and explicit empty state.
- `GET /api/statistics/saved`: this account's saved definitions.
- `POST /api/statistics/saved`: `{name, definition}`; returns ID.
- `PUT /api/statistics/saved/<id>`: same body, updates only the account's own definition.
- `DELETE /api/statistics/saved/<id>`: deletes only the account's own definition.

Existing account authentication, exact Origin checks on writes/run, cancellation-safe calculation lock and
maintenance guards apply. Page/API responses are `no-store`; POST/PUT bodies are capped at 8 KiB.
Definitions are at most 4 KiB UTF-8, names 1–80 printable trimmed characters, and each account may save
50 statistics definitions in addition to 50 analyses. Validation/storage errors are logged and shown in all six locales.
Malformed cached artist metadata gives `metadata_error`, never a success-shaped empty result.

## Upgrade and backup

The runtime image includes the statistics module and locale file. The Docker build imports the application
after copying its runtime files, so a missing module or required data file fails the build before deployment.
The packaging regression test imports the application from an isolated directory populated by the Docker COPY manifest.

Startup idempotently adds `saved_statistics` and `statistics_account` to `auth.sqlite3`, without changing
existing chart/account/analysis data. The committed additive schema is
`schema/v0.1.49-saved-statistics.sql`; an upgrade test starts with the pre-statistics database and checks parity
and preserved data. Account deletion cascades to saved statistics.

Saved definitions and filter order remain in `auth.sqlite3`: data-only ZIP restores preserve current
statistics without exporting or replacing them. Separate host pre-update database backups include them
and remain suitable for deployment rollback. Use the synthetic isolated acceptance setup in
`analyses.md`, opening `/statistics`.
