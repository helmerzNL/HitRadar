# Database performance

## Targets and evidence

HitRadar keeps SQLite in WAL mode as the authoritative database. The performance
target is library/filter p95 at most **200 ms**, and authenticated artist/track
core-content p95 at most **2,000 ms**, with **2,000,000 chart entries**.
These are measured budgets, not guarantees for every device or disk.

The 2026-12-06 benchmark used 100,000 tracks, 23 populated charts and 2,000
editions. Twenty charts are additional to three reference charts. All records
are synthetic; no production library or external music provider was accessed.
The host was Windows 11, an Intel Core i7-11370H with four cores/eight logical
processors and 31.82 GiB RAM, Python 3.15.2 and SQLite 3.54.1. Dependencies were locked, including
NumPy 2.5.5. Shared-host scheduling and storage affect latency.

Each backend measurement opens a new SQLite connection. Five samples are taken
per case; nearest-rank p95 therefore equals the largest of those five samples.
The first application request is included. The optimized library column store
is initialized before serving requests; this is **not OS-cold I/O**. The
page-cache-cleared results below clear the bounded page cache before every
sample, so a remembered response does not hide expensive filter work.

| Case | Original p95, ms | Optimized page-cache-cleared p95, ms |
| --- | ---: | ---: |
| Default library | 29,048.025 | 20.310 |
| Title ordering | 30,259.256 | 21.696 |
| Edition-count ordering | 29,002.960 | 24.035 |
| Best-position ordering | 34,074.342 | 22.778 |
| Chart filter | 1,331.460 | 7.955 |
| Year filter | 12,151.264 | 127.092 |
| Week filter | 7,418.900 | 162.935 |
| Combined filters | 401.724 | 50.036 |
| Search | 30,381.518 | 40.844 |
| Substring search | 29,562.684 | 8.845 |
| Short search | 37,528.446 | 10.418 |
| Deep pagination | 45,096.248 | 17.760 |

Additional broad sorts were tested without page-cache hits: week/count
41.699 ms, week/year ascending 87.541 ms, week/best descending 163.164 ms,
and year/count 32.863 ms. They remain inside the same 200 ms budget.

| Core read | Original p95, ms | Optimized p95, ms |
| --- | ---: | ---: |
| Artist database query | 142,380.172 | 7.310 |
| Track database query | 1,214.142 | 4.196 |
| Authenticated artist HTML plus core-content API | 145,635.151 | 58.580 |
| Authenticated track HTML plus core-content API | 766.321 | 17.472 |

A concurrent 1,000-entry chart append took 1.536 seconds. Library reads during
that append had p95 **14.079 ms**, with an isolated maximum of **443.235 ms**.
The p95 gate passes; not every request during a write was below 200 ms.

Actual localhost browser measurements included fetching and painting content:
artist pages 561/242/242 ms, track pages 241/184/217 ms and initial library
rendering 291/259/200 ms. Fresh text queries took **76/70/78/92/86/72 ms** from
the browser's input event to the painted replacement rows, measured on the
browser clock with two animation frames after the DOM replacement. Painted
track IDs matched each API response. Cancelling a request followed by invalid
filters also cleared the loading state correctly. There were no JavaScript
errors. External MusicBrainz,
artwork and audio requests were disabled and are outside the core-content
budget. This is local synthetic-data evidence, not a deployment measurement.

## What changed

The [App-Guidance performance playbook](https://github.com/Flux76HQ/App-Guidance/blob/main/shared/guidelines/performance-playbook.md)
and the applicable MealieShopper approach informed the work: measure first,
index hot paths, narrow reads, warm derived data after writes, bound caches,
and guard query plans. MealieShopper's smaller published datasets are not
evidence of HitRadar's two-million-entry performance.

- Artist candidates use indexed direct-name and individual-artist lookups.
  History is fetched only for returned tracks, preserving the existing
  200-track artist response cap.
- A covering track/edition index avoids whole-entry scans for track histories.
- `track_editions` stores one fact per track/edition; `track_summaries` stores
  global and per-chart aggregates. Duplicate positions still count as one
  edition in library results, while raw artist entry counts remain unchanged.
- SQLite dirty journals and read-model refreshes share the chart transaction.
  New editions update summaries incrementally. Replacements and deletion
  recompute only affected tracks, preserving count/minimum/maximum correctness.
- FTS5 trigram candidates accelerate substring search. Residual checks preserve
  normalization and the original contract: every word matches either artist
  or title. Short words and punctuation remain supported.
- Compact NumPy columns handle broad filtered aggregate ordering without
  repeating large SQL groupings. A bounded 16-revision journal updates changed
  editions after commit. Current/previous immutable snapshots preserve WAL
  reader consistency during imports.
- The 16-page revisioned cache uses bounded single-flight locks, separately
  from column warming. Restore rotates the database token so an older revision
  cannot reuse unrelated cached results. Visible metadata is freshly enriched.
- Text search waits 40 ms for typing to settle. Other controls fetch
  immediately; obsolete requests are aborted, and existing rows stay visible
  until the replacement arrives.

No Redis, PostgreSQL, extra service, port or deployment setting is required.

## Storage, startup and backup implications

On the clean fixture, `charts.sqlite3` grew from **481,886,208 bytes** to
**1,507,864,576 bytes** because the indexes and read models trade disk space
for predictable reads. Numeric facts occupy **58,000,000 bytes** in memory:
29 bytes per fact. Current and previous images can occupy 116,000,000 bytes
together, excluding Python mappings, aggregate arrays and transient copies.
These are column sizes, not measured total process RSS.

The clean-fixture read-model build took **195.185 seconds** on this host.
A separate copy of the original pre-optimization database exercised the real
legacy-schema upgrade, including index creation, in **175.849 seconds**.
That run also passed every gate: first library requests at most 193.681 ms,
page-cache-cleared p95 at most 169.649 ms, artist core content 89.868 ms and
track core content 45.912 ms. Its concurrent append took 2.121 seconds, with
library p95 18.276 ms and a 481.795 ms maximum. The two runs produced different
initialization timings; neither is a universal migration duration.

A previously initialized fixture started in **7.165 seconds** in the earlier
warm-start run. Read models and columns are ready before normal requests are
served; the two-second content target does not apply during startup/migration.

The image's startup health grace and `scripts/update.sh` health wait are both
**600 seconds**. A healthy app is accepted immediately; the grace is not a
mandatory ten-minute delay. Reserve maintenance time for the first upgrade,
take the automatic pre-update backup, and inspect logs if startup exceeds the
wait. Existing Compose and `.env` files need no edits.

Budget space for the larger database, WAL, temporary restore copies and safety
backups; peak migration disk usage was not measured. The existing backup
limits remain 1 GiB compressed and 2 GiB expanded. They are independent limits,
not a promise that every future library can be backed up through the UI.

The schema changes in 1.0.1. Older-schema ZIPs remain incompatible with the
current in-app restore validator. Keep the pre-update backup for the matching
older app version, and create a fresh backup after upgrading. For rollback,
restore using the matching older version before upgrading again; do not mix
database files from different backups. See [Operations](operations.md).

Do not manually renumber SQLite rowids or run an unsupported database rewrite:
the search/read models use numeric identities. Supported import, deletion,
startup and restore paths refresh or invalidate their derived state.

## Repeat the checks

From the repository root:

```sh
uv sync --locked
uv run --locked python -m pytest -q tests/test_database_performance.py
uv run --locked python scripts/benchmark_database.py \
  --database /tmp/hitradar-benchmark/charts.sqlite3 \
  --prepare --enforce --output /tmp/hitradar-performance.json
```

On Windows, supply writable Windows paths for `--database` and `--output`.
Use a disposable directory: `--prepare` creates the synthetic fixture and
refuses to overwrite an existing database. Never point it at production data.

The dedicated `database-performance` CI job runs the same two-million-entry
fixture and fails if library first-request, repeated or page-cache-cleared
p95 exceeds 200 ms, or core-page content exceeds 2,000 ms. It also measures
reads during import and publishes the JSON result artifact. Plan and semantic
tests cover indexed history reads, all library sorts/directions, filters,
pagination, rebuilds, rollback, restore invalidation and snapshot concurrency.
General regressions remain covered by the existing full suite.
