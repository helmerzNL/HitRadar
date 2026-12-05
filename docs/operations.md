# HitRadar operations guide

This guide covers running, deploying and maintaining HitRadar. See the [README](../README.en.md) for an overview.
HitRadar provides an installable PWA in six languages,
passkey login, manual chart import, on-demand Top 2000/Top 40 source imports, opt-in Web Push test notifications
and an update notice. Scheduled source imports and MCP are not in this checkout yet.
The [first-release specification](https://github.com/Flux76HQ/App-Guidance/blob/main/projects/hitradar/specs/first-release.md)
tracks that scope.

## Local setup

With Python 3.15.2 and uv 0.13.13:

```sh
uv sync --locked
uv run --locked hypercorn --bind 127.0.0.1:7272 --workers 0 app:app
```

Open `http://localhost:7272` and stop with Ctrl+C. `GET /healthz` returns `{"status":"ok"}`;
`GET /api/version` reports the running version, build and channel.

## Deploy and install

Use a Linux Docker host (amd64 or arm64). Copy `.env.example` to `.env`, set the public HTTPS origin, and set
`DATA_PATH` to an absolute path on the Docker host, outside the Dockhand checkout (for example `/srv/hitradar-beta`).
Compose creates a missing directory and initializes its ownership for UID/GID `10001` before the app starts. For an
existing directory, keep the same path and ensure it is writable by that user; existing data is not re-owned.
Compose publishes the web port (`7272` by default) on all host IPv4 interfaces. Point the HTTPS reverse proxy
at the Docker host's IP and published port, and use the host firewall to restrict direct access to trusted clients
or the proxy. With a published image available, run `docker compose pull app` and `docker compose up -d --wait app`;
stop with `docker compose stop app`. To build this checkout before the first image is published, run
`docker build -t ghcr.io/helmerznl/hitradar:dev .` and set `HITRADAR_TAG=dev` before `docker compose up -d --wait app`.

### First sign-in

Open the exact HTTPS URL configured as `HITRADAR_ORIGIN`; plain HTTP on a LAN IP cannot use passkeys.
For a new installation or an upgrade without an owner, generate a random setup code locally:

```sh
python -c "import secrets; print(secrets.token_urlsafe(32))"
```

Set `HITRADAR_SETUP_CODE` in Dockhand or `.env`, redeploy, then enter it on the setup screen and save a passkey.
For local development, set the same variable in your shell before starting Hypercorn and use `localhost`.
After registration the code cannot enroll another owner and can be removed from the deployment configuration.
Keep access to your passkey (for example via a synced password manager). Under **Settings → Passkeys**, choose a name
and confirm with an existing passkey before enrolling another one. There is no password fallback or automated recovery.
A server backup retains public credentials, not the authenticators' private keys.

Open the profile menu to change your display name or upload a PNG, JPEG or WebP profile photo (up to 512 KiB;
the reverse proxy must allow the same body size on `/api/auth/avatar`). In **Settings → User management** the owner can
create a single-use invitation and copy its link, cancel pending invitations, or remove members and revoke their sessions.
Invitations expire after 24 hours. Invited members can browse charts and manage their own profile and passkeys; the
owner alone can import charts and manage other users.

Use the browser's install option to open HitRadar in its own window. On iOS/iPadOS 16.4 or newer, add it to the Home
Screen and open it there to opt into push. This is a PWA, not an App Store binary. It requires a network connection;
the service worker does not cache application responses.
Refreshing loads the current server build: pages and static assets use `Cache-Control: no-store`, and CSS/JavaScript
URLs include a content fingerprint that changes even when a rebuild keeps the same version or commit.
The reverse proxy must preserve these cache headers and must not force caching for HitRadar.

### Web Push

Generate and store a VAPID key once, outside Git:

```sh
uv run --locked python -c 'import base64; from py_vapid import Vapid; v = Vapid(); v.generate_keys(); print(base64.urlsafe_b64encode(v.private_key.private_numbers().private_value.to_bytes(32)).decode().rstrip("="))'
```

Set the generated text as `HITRADAR_VAPID_PRIVATE_KEY`: 43 base64url characters without padding, encoding a 32-byte
P-256 private key. This is not the passkey setup code. Set `HITRADAR_VAPID_SUBJECT=mailto:operator@example.com`
using your own contact, or use an HTTPS contact URL. Leave both settings empty to disable Web Push. Keep the same key
across normal updates. Users enable or disable their device subscription explicitly.
This foundation sends only test notifications, to supported Apple, Mozilla and Google browser push services. It does not
keep device endpoints server-side or send chart alerts yet. Reverse proxies must allow 8 KiB request bodies on
`/api/push/test`; that route is limited to five test sends per minute per installation and a five-second provider timeout.

## Artist info and previews

Opening an artist queries MusicBrainz (rate limited to one request per second, cached 30 days in `charts.sqlite3`) and
the iTunes Search API for a 30-second preview and cover art, and Deezer for the artist image, all on the native
`/artist` page. Only the artist and track names leave the container. Set
`HITRADAR_ARTIST_LOOKUP=false` to disable both.

## Updates and rollback

Stable instances check the latest stable GitHub Release and show a dismissible popup for a newer version, with a link to
release notes. A dismissal applies to that version on that device. The check sends only a fixed user agent (no instance
or user data); set `HITRADAR_UPDATE_CHECK=false` to turn it off. Beta does not announce stable builds as an update.
The popup never pulls or restarts anything. An installed PWA offers a reload separately after the server changes.

1. Note the running version from `/api/version` and save a copy of `.env` off-host. Make sure the previous version is
   available as a pinned registry image before updating.
2. Keep `HITRADAR_TAG=latest` for stable, `beta` for beta (with a separate `DATA_PATH`), or set a pinned release tag such
   as `v0.1.0`. Run `sh scripts/update.sh` from the deployment checkout. The script validates Compose, takes an online
   SQLite backup if needed, pulls, recreates, waits for health, and reports what is running.
3. If an update fails, inspect `docker compose logs app`, put the previous tag in `.env`, then run
   `docker compose pull app` and `docker compose up -d --wait app`. Verify `/api/version` and `/healthz`. Restore data
   only if required for the version you are returning to. When rolling back from 0.1.10 to an older version, restore
   the pre-update `auth.sqlite3` backup: older versions cannot read the new account schema.

## Data and backups

One Quart/Hypercorn container serves web and push. `DATA_PATH/push.sqlite3` holds the test-notification rate limit and
`DATA_PATH/auth.sqlite3` holds profiles, passkeys and login state, and `DATA_PATH/charts.sqlite3` holds imported charts.
Host backups under `DATA_PATH/backups/` include chart data, profiles and public credentials but not active sessions, challenges,
pending invitations or setup codes. Copy the backups and separate `.env` to
protected off-host storage. To restore, stop the app, preserve the current databases and their sidecar files separately,
and install the corresponding backups under their original names with UID/GID `10001` before restarting.

## Releases

Feature PRs go to `beta`; only promotions go to `main`. Every branch push and pull request builds and smoke-tests
Docker images for `linux/amd64` and `linux/arm64`. Validation builds are not published. Only pushes to `beta`
automatically publish to GHCR (`beta` and `beta-<sha>`).

For each version bump, write `docs/releases/vX.Y.Z.md` with `## Nederlands` and `## English` sections. CI checks
that both sections contain notes. Run the publish workflow manually with reviewed `docs/releases/<tag>.md`
to publish an immutable version from `main` (`vX.Y.Z`, also `latest`) or a prerelease from `beta` (`vX.Y.Z-beta.N`).
Both languages are required for each release tag, and the same Markdown is used in the GitHub Release.

## Import charts

After signing in as the owner, drop or select up to 60 files. Optional shared chart/year fields fill uploads without
edition metadata; filenames such as `Top 40-2025-week-01.csv` prefill chart, year and week. Check these fields before
choosing **Import in one go**. Weeks use ISO numbering except Top 40, which uses its own numbered chart weeks.
Complete CSV/Excel lists named Top 40, Top 2000 or Top 4000 can be saved automatically. Unknown chart lengths,
missing positions, inconsistent annual/weekly metadata and PDF extraction require review. Invalid files show an
error and are not saved. Each review shows up to 20 rows, the total and the reason; **Import** confirms that file.
Manual **Preview** remains available. Each file is validated in full before any entries are saved. A chart appearance is linked
to its chart edition (year and optional week); a track can appear in more than one edition. The home table
filters as you type, with chart, year and week filters and sorting. A week range only matches weekly editions.

### Official source imports

On **Import charts**, choose **Top 2000** or **Top 40**, an inclusive year range, and for Top 40 an inclusive
week range. The selected weeks are fetched for each selected year. Use the same start/end to fetch one edition.
Choose the **Start year (oldest)** first, then the **End year (newest, included)**; for example, 2014 to 2025
selects 12 annual editions. Earlier end years are unavailable. Raising the start beyond the end also raises the
end, with a visible notice. Week endpoints likewise stay ordered when either changes. The live edition count
includes both endpoints; fetching is disabled for empty/invalid weeks or a selection exceeding the remaining
queue capacity. Weeks apply to every selected year, not a continuous cross-year date interval.
The queue holds at most 60 editions, enough for the full Top 2000 archive or a Top 40 year; split larger ranges
into batches. Top 2000 years are discovered from the official NPO Radio 2 page (currently 1999–2025).
Top 40 uses the official weekly archive from 1965 through the latest published year/week.
Week 53 is allowed when published, even in a year without ISO week 53. Missing weeks are reported separately.

**Import in one go** fetches, validates and saves each complete new edition without a separate preview click.
Each edition must contain every unique position from 1–2000 or 1–40. Existing editions are never automatically
overwritten, even by concurrent imports: they are offered for review. **Preview everything first** preserves the
read-only workflow. Reviews show position, artist, title, chart, year and week with an official source link.
The exact validated download is retained as CSV in the browser; confirmation does not download it again.
Reloading discards unsaved reviews, but completed editions remain in SQLite.
Confirmed reimports update the same chart/year/week instead of creating duplicates. Failed editions are never
saved and do not prevent other editions from being processed; their errors remain visible.

Both source and file batches show actual completed editions, imported entries, reviews and failures in a
responsive progress panel with animated documents, chart rankings and an equalizer. Reduced-motion preferences
disable the animation. **Stop after this edition** finishes the in-flight request before stopping, so completed
imports remain saved. Keep the page open while importing; this is not a server-side background job.

Only fixed HTTPS NPO/Top 40 endpoints are requested; arbitrary URLs and redirects are not supported.
Requests send a fixed HitRadar user agent and selected edition identifiers, never account or library data.
Source traffic is serialized at no more than one request per second per application process, with 5-second
connect and 20-second read timeouts and a 4 MiB response limit. Discovery is cached for one hour.
No scheduler runs and no new environment variables or database schema changes are needed.

- CSV: UTF-8 or Windows-1252; use `Position,Artist,Title` or `Positie;Artiest;Titel` as column headings.
- Excel (`.xls` and `.xlsx`): first worksheet with the same three headings. For `.xlsx`, place them within the first
  128 columns. Formula cells need values saved by Excel; HitRadar does not evaluate formulas.
  The NPO Radio 2 Top 2000 workbook uses `Notering` for position. Enter the edition year separately; `Jaartal` is
  the track year in that workbook and is not imported.
- PDF: selectable text in aligned columns, with a recognized heading row and the position in the first column.
  The official Dutch Top 40 PDF (two columns, Deze week / Vorige week / Titel / Aantal weken) is also recognized;
  use chart "Top 40", the year and the issue week.
  Scans, wrapped entries and publisher-specific layouts may need conversion to CSV first.

The limit is 4 MiB and 10,000 entries per file. The browser sends one file per request; the reverse proxy must
allow a request body of at least **4,210,688 bytes** on `/api/charts/import/`. Reimporting an edition updates the
positions in the file and keeps their IDs; positions absent from the file are not deleted. Tracks are matched
by normalized artist and title, not fuzzy matching.
