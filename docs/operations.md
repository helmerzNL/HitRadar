# HitRadar operations guide

This guide covers running, deploying and maintaining HitRadar. See the [README](../README.en.md) for an overview.
HitRadar provides an installable PWA in six languages,
passkey/password-with-MFA/optional OIDC login, manual chart import, on-demand Top 2000/Top 40 source imports, opt-in Web Push test notifications
and an update notice. Read-only MCP with per-user OAuth consent is available; scheduled source imports are not.
Chart-history analysis is available on **Analyze**, with private saved definitions and bounded SVG/table results.
See [analysis semantics, API, limits and isolated acceptance setup](analyses.md). Owners import from the Charts header.
**Statistics** adds artist appearances, cross-chart artists and cached artist-genre proportions with private,
ordered drag-and-drop filters. See [statistics semantics, API and upgrade/backup requirements](statistics.md).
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

Set `HITRADAR_SETUP_CODE` in Dockhand or `.env`, redeploy, then verify it on the setup screen and choose a passkey,
password with mandatory authenticator MFA, or OpenID Connect. The same wizard can configure the OIDC provider.
Saved provider settings override the complete OIDC environment fallback, including `HITRADAR_OIDC_ENABLED=false`;
no Compose edits or OIDC environment variables are needed for wizard configuration. Register the callback URI shown
in the wizard. After setup only the owner can change the provider, after fresh authentication.
For local development, set the same variable in your shell before starting Hypercorn and use `localhost`.
After registration the code cannot enroll another owner and can be removed from the deployment configuration.
Keep access to your passkey (for example via a synced password manager). Under **Settings → Passkeys**, choose a name
and confirm with an existing passkey, password + MFA or fresh linked-provider login before enrolling another one.
The same tab manages password/MFA and optional OIDC. The owner can persistently disable/re-enable password login,
with remaining-method guards for every account. See [authentication and recovery](authentication.md).
There is no automated recovery.
A server backup retains public credentials, not the authenticators' private keys.

Settings uses the same tab navigation as the profile page. **General** contains appearance, language and the AI
connection link; **Passkeys** manages all sign-in methods; **App and notifications** contains installation and Web Push.
The owner additionally sees **User management** and **Backups**. Only the selected tab's controls are loaded.
Tab links preserve the selected language and work without JavaScript; browser Back/Forward returns to the previous tab.

**About** (`/settings?tab=about`) is available to every signed-in user. It shows version, full build identifier,
chart database filename, SQLite version and logical size (`page_count × page_size`, including live WAL data
and reusable free pages, not the total data directory or backups). Library counts cover artists, unique tracks,
unique non-empty genres, music images, charts, editions and entries. Genres combine stored track metadata and
cached info for library artists, normalized with the same name key used by the library; unavailable metadata is
not estimated. Music images count stored chart-logo blobs plus non-null cached artist-photo and track-cover links
for library items. Expired cached links remain counted until refreshed; they are not checked or downloaded by this
page. Artist photos and covers are loaded externally, and profile photos are excluded. Counts are read from one SQLite snapshot whenever
About is opened or refreshed, without external lookups.

Settings tabs use bundled Material Design Icons (`@mdi/svg` 7.4.47, Apache-2.0); the original license notice and
license text are in `static/mdi-LICENSE.txt` and `static/mdi-APACHE-2.0.txt`. At widths up to 640 px, tab labels are
hidden while accessible names, tooltips and icons remain. The navigation collapse button keeps its state in this
browser under `hitradar.navigationCollapsed`; a storage failure is reported without disabling the button.
Version and shortened build remain visible at the bottom of navigation; hover over the build for the full
identifier, or open About. Without JavaScript, navigation stays expanded and the version/build remain visible.

The flag beside the profile dropdown opens a native language dropdown with all six flags and native names.
Flags are bundled SVG artwork rather than platform-dependent emoji. Language links preserve the current route
and every query parameter except the replaced `lang` value (including the Settings tab and chart filters);
they also work without JavaScript. Escape and clicks outside dismiss the dropdown.

Open the profile menu to change your display name or upload a PNG, JPEG or WebP profile photo (up to 512 KiB;
the reverse proxy must allow the same body size on `/api/auth/avatar`). In **Settings → User management** the owner can
create a single-use invitation and copy its link, cancel pending invitations, or remove members and revoke their sessions.
Invitations expire after 24 hours. Invited members can browse charts and manage their own profile and sign-in methods; the
owner alone can import and edit charts, delete charts and manage other users.

### Chart overview and management

Open **Charts** next to **Tracks** to see every chart's logo, edition count, imported period and country.
Periods include the first and last imported year/week; they do not imply that every intervening edition exists.
The larger-logo tile opens the track library filtered to that chart. **View editions** opens
newest-first edition cards with the source chart date (when stored), otherwise the week/year or annual year,
entry count and positions 1–5. Track titles and individual artist credits open their own pages.
The edition heading opens the library filtered to that exact chart and year/week.
Both members and the owner can browse editions.
Weekly charts spanning multiple imported years offer a year filter, initially the newest year;
annual charts retain all years without that filter. Pages contain at most 12 editions, and older/newer
links preserve the selected year and language. Top-five previews are queried together for the displayed page,
not separately per edition. Date-based charts still use their stored ISO week-year for year/week filters.
The overview's country filter contains only countries assigned to existing charts, with names in
the current language. It stays hidden when fewer than two countries are present.
**All countries** includes charts without an assigned country; an individual country excludes them.

Only the owner sees the MDI pencil and trash actions. The edit page accepts a display name (1–100 characters),
a description (up to 2,000 characters), an optional ISO 3166-1 country selection and a PNG, JPEG or WebP logo
(up to 512 KiB). Country names follow the current interface language. Existing charts start with no country;
no country is guessed. Logos are converted to WebP with transparency preserved and a maximum of 192 × 192 pixels.
The proxy must allow a 512 KiB logo plus up to 16 KiB of multipart overhead on `/api/charts/catalog/<id>`.
Leaving the file field empty keeps the logo; the removal checkbox clears it.

Display names do not change the original import name or chart ID. The editor shows the original name:
continue using it for file imports, including charts from different countries with similar display names.
Official source imports stay attached to their original chart.

Deletion first warns that the chart, every edition and its entries will be removed permanently.
The next step requires typing the exact display name. The server enforces owner access and rechecks the name
and edition count in the deletion transaction; a changed chart requires reloading and confirming again.
Finish or remove unfinished import batches and pending previews before deletion, so the import worker cannot
recreate a deleted chart. Other charts, shared tracks and artist information remain intact.

Chart metadata and logo bytes live in `charts.sqlite3` alongside the editions and are covered by the existing
database backup procedure. Upgrades add the metadata table without replacing existing chart IDs or editions.
Restore a backup to recover an accidentally deleted chart; there is no undo button.

### Track release dates, genres and backfill

Imports persist a `pending` metadata row for each new track in `charts.sqlite3`.
On upgrade, existing tracks are queued automatically without changing their IDs or chart entries.
The existing single-process import worker enriches one track at a time whenever no import edition
is ready. Imports therefore do not depend on MusicBrainz availability; a saved import receipt does
not mean its metadata lookup has finished. The worker shares the MusicBrainz one-request-per-second
limiter with artist lookups and pauses with other database work during backup/restore.

MusicBrainz recording search must yield one exact title and matching complete artist credit,
with score at least 90. Ambiguous or truncated results are not guessed. Genres belong to the
matched recording, not its artist or album. `first-release-date` is the recording's earliest
known release date; retain `YYYY`, `YYYY-MM` or `YYYY-MM-DD` exactly as supplied, rather than
inventing a month or day. Unknown dates remain null and unknown genres an empty list.

Track, library, edition and artist-track API responses include `release_date`, `genres`,
`recording_mbid` and `metadata_status`. The `track_metadata` table stores lookup timestamps
and retry scheduling: incomplete, missing, ambiguous or unavailable results retry after one day;
complete results refresh after 30 days. Provider outages are logged and never erase previously
saved metadata. Reimporting and restarting preserve results and retry scheduling.
`HITRADAR_ARTIST_LOOKUP=false` leaves queued work pending and disables all external music lookups.
The backfill resumes automatically when lookups are enabled again.

To inspect progress, run this read-only query against `charts.sqlite3`:

```sql
SELECT status, COUNT(*) AS tracks,
       SUM(release_date IS NOT NULL) AS with_release_date,
       SUM(genres != '[]') AS with_genres
FROM track_metadata GROUP BY status;
```

Create a new ZIP backup after upgrading: the existing exact-schema restore check rejects backups
that predate `track_metadata`. Restore an old backup with its matching app version before upgrading.

### MCP and AI assistants

HitRadar follows the [MealieShopper in-process OAuth pattern](https://github.com/Flux76HQ/App-Guidance/blob/main/shared/framework/technical-framework/mcp-oauth-server.md).
The Streamable HTTP endpoint is **`HITRADAR_ORIGIN/mcp`**, on the existing web port **7272**.
There is no separate MCP process or port 7273. Forward `/mcp`, `/oauth/*` and `/.well-known/oauth-*` through the
same HTTPS reverse proxy, preserving `Authorization`, `Origin` and `MCP-Protocol-Version`. Do not cache these
routes or place an additional interactive proxy-login page in front of them. `HITRADAR_ORIGIN` is the single
authoritative public address for passkeys and OAuth; it is deliberately not guessed from forwarded headers.
Changing that address invalidates existing assistant tokens. Remote connectors require publicly reachable HTTPS;
local development can use `http://localhost:7272`.

In **Profile → AI apps** at `/profile/ai?lang=en` (Settings links to this tab), copy the MCP address and add it as a custom HTTP connector
in your assistant. Sign in to your HitRadar account and explicitly approve read access. First-time sign-in
returns to the consent page. Claude Code can use:

```sh
claude mcp add --transport http hitradar https://hitradar.example.com/mcp
```

For VS Code, save this as `.vscode/mcp.json`, replacing the example origin:

```json
{"servers":{"hitradar":{"type":"http","url":"https://hitradar.example.com/mcp"}}}
```

Claude/ChatGPT remote connector availability depends on the client and account. The application provides OAuth
discovery, dynamic public-client registration, mandatory PKCE S256, one-hour access tokens and rotating
30-day refresh tokens. Codes and tokens are hashed in `auth.sqlite3`; no tokens are displayed or stored in Git.
Cookie sessions do not authenticate MCP, and OAuth tokens do not authenticate the web API. Deleted users and
changed passkeys, password/MFA, linked OIDC identities or password-login policy invalidate assistant grants.
Reusing a code or rotated refresh token revokes its grant family.
Each user sees and revokes only their own apps, including the owner. Back up `auth.sqlite3` as before; it now also
contains OAuth grants and the persistent consent-signing secret. Protect backups as credentials. Browser ZIP
backup/restore removes grants and tokens; manually restoring an older SQLite backup can restore previously revoked
grants, so revoke connected apps after manual recovery when appropriate.

Tools can read chart editions, summaries and entries, search the track library with its existing filters, and read
track statistics, artist tracks/info and listening links. They cannot import, change or delete chart data.
Artist-info and listening tools respect `HITRADAR_ARTIST_LOOKUP` and reuse the existing providers and cache.
Returned names and metadata are untrusted content, not instructions. Request bodies are limited to 64 KiB and
tool output is bounded. The stateless endpoint returns JSON; notifications get `202` and authenticated
`GET`/`DELETE` return `405` (`Allow: POST`), because no SSE stream or session is required.
Supported protocol versions are `2025-11-25`, `2025-06-18` and `2025-03-26`; initialization negotiates one of
these versions. Newer transport revisions are not advertised.

The owner can disable MCP in **AI apps**. This stored switch overrides the initial `HITRADAR_MCP_ENABLED=true`
default; turning it off makes MCP, OAuth and discovery endpoints return `404` without deleting grants.
The server is unavailable until the first owner registers. Unauthenticated requests to an enabled `/mcp` get
`401` with a `WWW-Authenticate` OAuth-discovery challenge.
The owner-only configuration card comes first, followed by separate cards for connection guides, translated
read-only tools and the current user's connected apps. General profile details stay on `/profile`; both tabs
preserve the `lang` query. When MCP is off, connection content and the tools/apps cards are hidden, while the
owner can still enable the stored switch. Loading, unavailable, failure and empty states are shown explicitly.
The public origin is displayed read-only from deployment configuration. Unlike MealieShopper, HitRadar has no
UI public-origin override, automatic URL mode, per-tool toggles or last-used timestamps; creation time is not
presented as usage time. This is layout alignment, not new runtime functionality.

On a public HTTPS deployment, HTTPS browser assistants need no `HITRADAR_MCP_ORIGINS` configuration.
The cookie-less MCP, registration, token, revocation and discovery endpoints accept syntactically valid HTTPS
origins, including clients not known in advance. This is a browser interoperability policy, not a trust claim
about those websites: even an untrusted HTTPS website can read public metadata, but cannot read chart data
without its own user-approved bearer grant. CORS never allows credentials and does not apply to web login,
consent or management. Consent POSTs require the exact HitRadar Origin, signed consent and the same logged-in user.

DNS-rebinding protection checks the destination `Host` against `HITRADAR_ORIGIN` (hostname and effective port)
before OAuth or MCP processing, including requests without Origin. Preserve the public `Host` in the reverse
proxy; forwarded-host/proto headers are not trusted. A proxy that replaces Host with its upstream address must
be corrected before deploying this version. Internal HTTP between the proxy and container remains supported.
Malformed, opaque (`null`), credential-bearing and non-loopback HTTP origins get a JSON `403` with a safe
diagnostic, as do mismatched hosts. Origin validation does not authenticate an assistant.

Only local HTTP browser tools such as MCP Inspector need their exact origin in `HITRADAR_MCP_ORIGINS`, for example
`http://127.0.0.1:6274`, then a container recreation. It defaults to empty, accepts comma-separated HTTPS or HTTP
loopback origins, and adds exceptions rather than restricting public HTTPS clients. Never use `*`.
For a local HTTP HitRadar installation, only its own origin and explicitly configured client origins are allowed;
remote HTTPS sites are not automatically admitted to local services. Server clients without Origin still use OAuth.
This preserves MealieShopper's cookie-less browser setup without copying its unchecked wildcard policy.

Several connections can coexist for one user, including separate grants to the same registered client.
**Your connected apps** shows one row per grant, even if names match. Refreshing or revoking one connection
does not replace or revoke the others; revocation invalidates that connection's access and refresh tokens.
The owner cannot list or revoke another user's grants.

For hosted Claude, enter `https://betahitradar.flux76.app/mcp` as the custom connector address. Claude's documented
dynamic registration uses `https://claude.ai/api/mcp/auth_callback`; native Claude Code supports loopback callbacks
with varying ports. Both are exercised locally, as are discovery, PKCE, initialization and read-only calls.
The consent page displays the return address; check it before allowing access. Discovery challenges include
`scope="mcp.read"`; no write or `offline_access` scope is advertised.

On 2026-12-05, deployed beta 0.1.41 returned `401` with correct discovery without Origin, but `403` without discovery
for a probe carrying `Origin: https://claude.ai`. That establishes an Origin blockade, not the actual headers sent
by Claude or the complete cause of its reported connection failure. This change has not been deployed or verified
with a real hosted Claude account.

The automated OAuth and HTTP tests exercise registration, passkey-login return, consent, refresh/replay,
revocation, isolation and the read-only ceiling. Real Claude, ChatGPT and VS Code accounts must still be connected
against your deployed public origin; local automated checks do not certify those vendors' current clients.

Only a validated, signed-in OAuth consent page permits its registered callback source in CSP `form-action`;
other pages retain same-origin-only form submissions. This allows both approval and denial to return to an
external assistant without changing CORS, Origin, session or PKCE checks. If a connection was attempted before
updating this fix, start a fresh connection in the assistant after deployment: consent expires after ten minutes,
and a code issued by an earlier blocked redirect expires after five minutes.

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

For large-library query targets, measurements, migration costs and repeatable benchmarks,
see [Database performance](performance.md). Updating a large existing library builds its read
models before serving requests. The image has a **600-second startup health grace**, and
`scripts/update.sh` waits up to **600 seconds** for health. No Compose or `.env` edit is required.

Opening an artist queries MusicBrainz (rate limited to one request per second, cached 30 days in `charts.sqlite3`) and
the iTunes Search API for a 30-second preview and cover art, and Deezer for the artist image, all on the native
`/artist` page. Only the artist and track names leave the container. Set
`HITRADAR_ARTIST_LOOKUP=false` to disable both.

## Appearance and accessibility

Settings offers system/light/dark modes, rose/blue/amber accent palettes, extra contrast and reduced motion.
Changes apply immediately across the app, including the artist and track Spotlight illustrations. System
preferences for increased contrast and reduced motion always take precedence; animations never autoplay audio.
Native radio buttons, labelled checkboxes, visible focus rings and a skip link support keyboard navigation.
Graphs have accessible descriptions and retain the exact values in the existing chart tables.

Preferences use the `hitradar-appearance` localStorage key on the app's origin. They are shared between tabs
of that browser, not between accounts or devices, and are not part of database backups. **Restore defaults**
returns to the system display mode and the rose accent. Clearing site data also clears these preferences.
If browser storage is blocked or invalid, Settings reports it; changes can still apply to the current page.

Spotlight totals, timelines and chart graphs use imported appearances, not a release date or the artist's
complete career. A graph shows one chart at a time in imported-edition order; absent editions are not invented.
Each track card on an artist page has this graph and its own chart selector, without an appearance table
or show-more button. The information icon beside the chart name shows the explanation on hover, focus or tap;
Escape dismisses it. The track title opens the track page, where all exact appearance tables remain available.
Hovering a plotted point shows a native tooltip with the chart name, year, week when applicable and exact
position. The same text labels the point; the track-page tables retain the values without requiring hover.
Artist photos and cover art retain local SVG fallbacks when lookups are disabled or an image cannot load.

## Updates and rollback

Stable instances check the latest stable GitHub Release and show a dismissible popup for a newer version, with a link to
release notes. A dismissal applies to that version on that device. The check sends only a fixed user agent (no instance
or user data); set `HITRADAR_UPDATE_CHECK=false` to turn it off. Beta does not announce stable builds as an update.
The popup never pulls or restarts anything. After the server changes or a new service worker is ready, the profile
menu offers a reload separately; the notice does not appear below the page content.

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
`DATA_PATH/auth.sqlite3` holds profiles, passkeys, encrypted password/MFA credentials, external identities,
saved login policy, encrypted provider configuration and login state; `DATA_PATH/auth.key`
(or `HITRADAR_AUTH_KEY`) encrypts MFA secrets and the saved provider snapshot.
`DATA_PATH/charts.sqlite3` holds imported charts.
### Browser ZIP backups

The owner opens **Settings → Backup and restore** to create a backup, download it, upload an existing ZIP,
or restore a listed backup. Archives are saved under **`DATA_PATH/backup/`** (inside the container:
`HITRADAR_DATA_DIR/backup/`) as `hitradar-YYYYMMDDTHHMMSSffffffZ.zip`, with a UTC timestamp.
Uploads receive a new timestamped HitRadar filename; uploading validates and stores the archive, but does not restore it.

On the backup settings page, progress is integrated below the backup actions and archive list, inside the same panel,
not above the page. Retry, dismiss and save controls remain usable while backup actions are disabled.
The upload area matches chart import: choose one ZIP or drag and drop it onto the area.
Multiple files, non-ZIP files and oversized files show localized errors without starting an upload.
Each archive has adjacent Download, Restore and Delete buttons with filename-specific accessible labels.
The original creation time from the ZIP manifest is displayed as **DD-MM-YYYY - HH:MM** in browser-local time;
uploading a backup preserves that original date rather than showing the upload time. A damaged/missing timestamp is
reported as unknown and logged; the archive remains listed so it can still be deleted.
Completed operations re-enable backup actions immediately; dismissing their result is optional before the next action.
Delete permanently removes that archive only, including created, uploaded and safety backups, after confirmation.
Current chart data and users are unchanged. Deletion requires owner access and the configured Origin, and is
blocked while a server backup/upload/restore operation is active. Keep an off-host copy before removing your last backup.
After navigation, other pages keep transfers and polling running without displaying a backup panel.
Returning to backup settings shows the current progress in its original panel. Transfers show actual bytes and MiB; server work shows
its phase (waiting, checking, creating the safety backup, replacing) and completed/total files. Unknown totals use
an indeterminate bar, not an estimated percentage. Uploads and downloads use chunks of at most **4 MiB**.
The chosen upload file and received download chunks are kept in IndexedDB, while the current operation is kept in
sessionStorage. Navigating or reloading resumes from acknowledged bytes; an interrupted chunk can be retried safely.
Use a current browser with IndexedDB and Web Locks on the configured secure origin. Browser storage must have room
for the ZIP; storage/quota errors are shown rather than silently losing the transfer. Dismissing the outcome removes
its stored transfer data. Downloads provide a save link as well as requesting the browser's automatic download.

Creating, validating an uploaded ZIP and restoring run as background server tasks, independent of the browser request.
Closing the browser does not cancel server work. An unfinished byte transfer needs an open app page to continue;
on reopening **Settings → Backup and restore**, an unfinished server upload is recovered if its file is still in browser
storage. The server stores the latest operation in `backup/.operation.json` and receives chunks in `backup/.transfer.zip`;
neither is included in ZIP backups. Only one server operation runs at a time. Restart recovery rolls back an incomplete
restore using the existing journal, marks unfinished operations as interrupted and removes the partial upload.
Graceful shutdown waits for an active disk operation to finish. A failed upload can be stopped from its progress card.
The operation's random identifier plus the initiating session cookie can read progress,
but cannot authorize other data access. A signed-in owner can also read the latest operation.

The format-2 archive contains a consistent SQLite snapshot of **`charts.sqlite3` only**,
plus local PNG, JPEG, WebP, GIF and AVIF files under the data directory.
`auth.sqlite3` and `push.sqlite3` are neither exported nor replaced. Accounts, passkeys, password hashes,
MFA secrets, provider settings, password-login policy, profile photos, account-scoped saved analyses/statistics,
invitations, sessions, OAuth grants and push subscriptions stay in the current installation.
Saved analyses/statistics are deliberate account-scoped exclusions, not part of the portable chart-data archive.
Cached artist/cover URLs are in `charts.sqlite3`. Images hosted by Deezer/iTunes remain external URLs, not offline copies.
Hidden paths, backup folders, SQLite sidecars, process locks and `.env` are excluded.
The manifest records the HitRadar format/application version and each file's size and SHA-256 checksum.
These checks detect damage, not provenance: only upload archives from a trusted source.

The upload limit is **1 GiB per ZIP**, with at most **2 GiB expanded** and **10,000 archive entries**.
The reverse proxy must allow at least a **1 GiB request body** on `/api/backups/upload`; allow sufficient proxy
timeouts for upload and backup/restore. Other upload limits are unchanged. Reserve free disk space for the ZIPs,
expanded incoming databases and a complete automatic safety backup. Archives are not automatically deleted.
They are not encrypted: protect the data directory and copy downloads to protected off-host storage.
Back up deployment configuration and `auth.key` separately; this feature does not include `.env`, `auth.key`,
environment OIDC secrets or VAPID/private passkey keys. Saved OIDC configuration is also excluded.
The chunked UI uses `PUT /api/backups/operations/<id>/upload`, with at most **4 MiB per request**;
the proxy must pass `Upload-Offset`, `Range`, `Content-Range` and `Content-Length` unchanged. The legacy whole-ZIP
upload remains supported. No Compose or `.env` changes are needed.

Restore requires owner access, the configured origin and an explicit browser confirmation. It validates all paths,
checksums, SQLite integrity and schema compatibility before replacing anything. Backups from a newer application
version or a different database schema are rejected. Old format-1 ZIPs containing accounts are also rejected;
create a fresh data-only ZIP after updating. Authentication files cannot be injected into a format-2 archive.
HitRadar creates another timestamped data-only ZIP of the current state before restoration.
Requests and the import worker drain before replacement; new data requests temporarily return `503` with
`Retry-After: 5`, while `/healthz`, static assets and operation progress remain available. The initiating owner's
page navigation shows the progress screen during maintenance instead of a raw error. Imports already processing finish first.
Restored incomplete batches are paused and can be resumed explicitly.

After restoration, existing users and all their sign-in methods continue working. Web sessions,
pending invitations/challenges, credential revisions and OAuth grants/tokens remain unchanged.
Users or passkeys created after the backup are preserved too; no sign-in or assistant reconnection is required.
The app need not restart. Replacement failures roll back the original files; an interrupted replacement journal
is recovered on the next startup, before any database is opened. The automatic safety ZIP remains available in `backup/`.
Run only one application process per data directory; the process lock also protects startup recovery.

### Pre-update SQLite backups

The existing host update script continues to write separate SQLite backups under **`DATA_PATH/backups/`** (plural).
These include chart data, profiles and public credentials but not active sessions, challenges, pending invitations
or setup codes. They are not browser ZIP archives. To restore these manually, stop the app, preserve the current
databases and their sidecar files separately, and install the corresponding backups under their original names
with UID/GID `10001` before restarting. Older auth backups can contain OAuth grants; revoke them after manual recovery.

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
includes both endpoints; fetching is disabled for empty/invalid selections.
Weeks apply to every selected year, not a continuous cross-year date interval.
**All weeks / complete years (1–53)** selects every candidate week for all selected years.
There is no 60-edition source cap: 40 years with weeks 1–52 queue 2,080 editions in one request and one job,
processed year by year without another start. The entire available archive is supported.
Top 2000 years are discovered from the official NPO Radio 2 page.
Top 40 uses the official weekly archive from 1965 through the latest published year/week.
Both year endpoints must be in the publisher catalog; future/unlisted years are rejected before expansion.
The latest year's weeks are clipped to its latest published week in both the selection count and server job;
an entirely unpublished week selection is rejected. Week 53 is allowed when published, even in a year without
ISO week 53. Historical missing weeks are reported individually without stopping the remaining editions.

**Import in one go** fetches, validates and saves each complete new edition without a separate preview click.
Each edition must contain every unique position from 1–2000 or 1–40. Existing editions are never automatically
overwritten, even by concurrent imports: automatic mode skips matching normalized chart/year/week editions
before fetching their official source or parsing uploaded bytes. **Preview everything first** preserves the
read-only workflow. Reviews show position, artist, title, chart, year and week with an official source link.
The exact validated download and uploaded review files are retained server-side; confirmation does not download
them again. Returning or reloading restores job status and review previews.
Confirmed reimports update the same chart/year/week instead of creating duplicates. Failed editions are never
saved and do not prevent other editions from being processed; their errors remain visible.

Both source and file batches show actual completed editions, skipped editions, imported entries, reviews and failures in a
responsive progress panel with animated documents, chart rankings and an equalizer. Reduced-motion preferences
disable the animation. **Stop after this edition** finishes the in-flight edition and pauses remaining work.
Resume later using **Process received editions / resume**; completed imports remain saved.

### Background job lifecycle and storage

Official selections create server-owned jobs immediately. Uploads first create a staging job and send one file
per request; the UI reports the number acknowledged by the server, not files still waiting in the browser.
Processing starts only after staging completes. If navigation interrupts staging, only received files are retained:
return to start those files and select unsubmitted files again. Browser polling displays status but does not drive
processing. Closing a page, signing out, or disconnecting does not cancel a submitted batch.

One worker processes editions sequentially inside the existing Quart process. Run **one application process
per data directory** (the supplied Hypercorn command uses `--workers 0`); an OS-held lock rejects a second process.
Jobs, bounded preview rows and staged bytes are stored in `charts.sqlite3`, including its regular SQLite backups.
Only the job's owning account can read or modify it; all job endpoints require owner access, and mutations require
the configured origin. Item identifiers are opaque IDs, never filesystem paths.

Graceful shutdown waits for the current edition and leaves remaining jobs queued for the next start.
The supplied Compose service allows 60 seconds for shutdown; forced termination falls back to crash recovery.
After an unclean restart, an unfinished item is retried; a stopping batch becomes paused.
Edition writes and saved-item receipts share one SQLite transaction, so a crash cannot turn a saved receipt into
an ambiguous retry. The transactional new-edition guard also prevents concurrent manual or automatic imports
from overwriting an edition in automatic mode. Explicit manual confirmations retain existing reimport semantics.

Uploads remain limited to **60 files per batch, 4 MiB each**. Source selections have a separate catalog-derived
bound: at most `(latest year - 1965) × 53 + latest week` candidate Top 40 editions per job. Catalog discovery
rejects implausible years beyond the next calendar year; the catalog still decides what is actually published.
One unfinished batch per owner and **4 retained batches globally** are allowed, for both kinds of job.
Saved, skipped and failed items release their staged bytes immediately; reviews retain their exact original bytes.
Staging, paused and completed jobs expire after **7 days without a job mutation**, with cleanup on status reads,
job creation and application startup. Remove an inactive batch explicitly to release its previews sooner.
Worst-case uploaded payload capacity remains 960 MiB (4 × 60 × 4 MiB), plus SQLite/preview overhead.
Top 40 and Top 2000 source jobs initially store only edition metadata. Downloads remain sequential;
only reviews retain their normalized CSV. UTData jobs instead stage every selected normalized edition from
the bounded archive at creation, so restart and confirmation use the same snapshot.
A validated Top 40 CSV has 40 rows with artist/title capped at 300
characters each (under 100 KiB UTF-8 per edition); preview-all mode retains these for every selected edition.
Budget separately for these reviews, their 20-row previews, the imported library and backups.
SQLite reuses freed pages but does not automatically shrink its file. Backups also retain staged
content: apply the normal backup retention policy. Stop the app before manually replacing a chart database;
browser ZIP restore handles the maintenance pause itself.
Job tables and an index on job/state/ordinal are installed automatically on startup; existing jobs and receipts
are preserved without re-expanding their selections. Deploy the updated image, keep the existing data mount
and do not add extra Hypercorn workers. No environment variables or separate service are required.
An unexpected worker-level failure is logged and job status returns an error rather than stale success;
restart HitRadar to recover pending work. Individual invalid editions remain normal per-item failures.

`GET /api/charts/jobs` returns each owned job with global `total`, `done`, `saved`, `skipped`, `review`, `failed`
and `entries` counters, the `current` filename (or null), and at most **20** `items`. `offset` starts at zero;
`next` is the next offset or null. Use `GET /api/charts/jobs/<id>?offset=20` for another page of the same job
with the same global counters. Only that job's owner can read a page. Status queries take a consistent database
snapshot and never select content BLOBs; the browser renders at most 20 edition results/reviews per retained job
instead of thousands of cards. Pagination remains usable during processing; stop/resume and review actions keep
their existing origin and ownership checks. Existing API consumers must follow `next` to enumerate all items.

Only fixed HTTPS NPO/Top 40 endpoints are requested; arbitrary URLs and redirects are not supported.
Requests send a fixed HitRadar user agent and selected edition identifiers, never account or library data.
Source traffic is serialized at no more than one request per second per application process, with 5-second
connect and 20-second read timeouts and a 4 MiB response limit. Discovery is cached for one hour.
No scheduled source discovery runs; the worker only processes explicitly submitted jobs.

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
allow a request body of at least **4,210,688 bytes** on `/api/charts/import/` and `/api/charts/jobs/*/files`. Reimporting an edition updates the
positions in the file and keeps their IDs; positions absent from the file are not deleted. Tracks are matched
by normalized artist and title, not fuzzy matching.

Artist credits are also matched separately by Unicode-normalized, case-insensitive names with collapsed
whitespace. Imports reuse one local artist record per name and link every credited artist to the track in
credit order; the original full credit and existing track/entry IDs remain unchanged. Collaborations separated
by commas, `feat.`, `ft.`, `featuring`, `with`, `vs.`, `&`, `+`, `and` or a spaced ` / ` are split.
For example, `Afrojack, Aloe Blacc` becomes two artists, and `Afrojack, Sia & David Guetta` becomes three.
Unspaced slashes are not separators (for example, `AC/DC` remains intact). A maintained list in `charts.py`
(`GROUP_NAMES`) protects known groups, including Earth, Wind & Fire, Simon & Garfunkel and Suzan & Freek,
also when they collaborate with another artist. This is local parsing, not an exhaustive external group lookup;
unlisted group names containing a separator may need adding to that list.

Library and track pages link each individual artist. Artist pages and the read-only MCP artist-track tool
include collaborations in that artist's statistics; combined-credit queries remain supported. Track/library
API responses retain `artist` and additionally return ordered `artists` names. No network lookup runs during
import. Keep the existing data mount and back up the chart database before upgrading; artist records and
links live in `artists` and `track_artists` in the same database.

Existing libraries do not need reimporting: upgrade the image to version **0.1.42 or later**, keep the same
data mount and restart the container. Startup reapplies the comma-aware parser to all stored credits before
serving requests, including tracks already linked by earlier versions. Only links whose ordered normalized
names differ are replaced; existing individual artist IDs and cached metadata are reused. Unused former
combined-artist records are retained, but no longer linked to corrected tracks. The original credits, track
IDs, editions, positions and entry IDs stay unchanged.

The completed migration is recorded in `chart_migrations` in the same transaction as the link updates.
If an update fails, it rolls back and startup fails explicitly; the next start retries. Later starts only
backfill missing links, without rewriting existing ones. Before version 0.1.42, startup only backfilled
missing links, which left incorrect comma credits linked as combined artists. The upgrade
regression test covers **20,000 existing tracks** across ten 2,000-entry editions, including collaborations
and protected group names, both without artist links and with the earlier incorrect links. It checks every
original track, edition and entry remains unchanged. A second startup leaves the artist records and links
unchanged too. Future parsing-rule changes requiring a rematch must advance `ARTIST_CREDIT_MIGRATION`.

This update adds the `chart_migrations` table. The exact-schema backup restore check rejects chart backups
from before this update; create a new backup after upgrading. To restore an older backup, first use its
matching older app version, then upgrade again so the artist repair runs.

### Billboard Hot 100 via UTData

Choose **Billboard Hot 100 · UTData** and an inclusive chart-date range, or **Entire available archive**.
The app fetches the fixed HTTPS CSV URL
`https://raw.githubusercontent.com/utdata/rwd-billboard-data/main/data-out/hot-100-current.csv`;
it never downloads charts directly from Billboard. The archive response limit is **50 MiB (52,428,800 bytes)**,
enforced while streaming even without a Content-Length header. Ordinary uploads and other source responses
retain their **4 MiB** limit; this does not raise the app or proxy's upload limit.
Existing source timeouts (5 seconds connect, 20 seconds read), redirect refusal and request pacing still apply.

Discovery is cached for one hour. The archive can be unordered: rows are grouped by `chart_week` (the source
date), with `current_week`, `performer` and `title` mapped to position, artist and title. Unknown headers,
invalid dates or two dates mapping to the same ISO year/week reject discovery rather than silently merging editions.
Published chart dates up to seven days ahead are accepted because a chart may be published before its dated edition.
Each edition must have exactly the unique positions 1–100 and valid artist/title fields. Duplicate, missing or
invalid positions fail that edition without renumbering or saving any of its entries; the rest of the batch continues.
The source is a third-party archive, not an official Billboard API. Known historical errors can fail validation.

Creating a batch stages its selected normalized edition snapshots transactionally in `charts.sqlite3`.
Resume, process restart and manual confirmation use those snapshots without fetching the archive again.
The original chart date is stored in `editions.chart_date` and shown in reviews, artist/track appearances and
chart history. Year/week filters use its ISO week-year, not its calendar year: `2021-01-02` is ISO year 2020,
week 53. Existing editions are skipped; source-review forms cannot change the edition identity or accept
invalid Billboard data. The existing four-batch capacity, seven-day retention and per-edition pause/resume apply.

Existing chart databases gain the nullable `chart_date` column at startup without changing older editions.
Backups made before this schema update are rejected by the existing exact-schema restore check; create a new
backup after updating, or restore an old backup using the matching older app version before updating.
