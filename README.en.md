<div align="center">

<img src="static/icon-192.png" alt="HitRadar logo" width="128">

# HitRadar

**Every chart on your radar.**

Collect, organize and analyze hit charts such as the [Top 2000](https://www.nporadio2.nl/top2000), the Top 40 or
your own lists in one place. Import editions from PDF, Excel or CSV, search across every chart entry and see how
each track and artist performed over the years. For chart lovers who host the app themselves.

🇳🇱 [Nederlands](README.md) · 🇬🇧 **English**

[![Platform](https://img.shields.io/badge/platform-iOS%20%7C%20Android%20%7C%20Web-blue)](#installation-self-hosted)
[![Self-hosted](https://img.shields.io/badge/self--hosted-Docker-2496ED?logo=docker&logoColor=white)](#installation-self-hosted)
[![Languages](https://img.shields.io/badge/languages-NL%20%7C%20EN%20%7C%20IT%20%7C%20FR%20%7C%20DE%20%7C%20ES-lightgrey)](#what-can-it-do)

[![Last commit](https://img.shields.io/github/last-commit/helmerzNL/HitRadar/beta)](https://github.com/helmerzNL/HitRadar/commits/beta)
[![Commit activity](https://img.shields.io/github/commit-activity/m/helmerzNL/HitRadar/beta)](https://github.com/helmerzNL/HitRadar/graphs/commit-activity)
[![Forks](https://img.shields.io/github/forks/helmerzNL/HitRadar?style=social)](https://github.com/helmerzNL/HitRadar/forks)
[![Stars](https://img.shields.io/github/stars/helmerzNL/HitRadar?style=social)](https://github.com/helmerzNL/HitRadar/stargazers)
[![Issues](https://img.shields.io/github/issues/helmerzNL/HitRadar)](https://github.com/helmerzNL/HitRadar/issues)
[![Contributors](https://img.shields.io/github/contributors/helmerzNL/HitRadar)](https://github.com/helmerzNL/HitRadar/graphs/contributors)

[![Release](https://img.shields.io/github/v/release/helmerzNL/HitRadar)](https://github.com/helmerzNL/HitRadar/releases/latest)
[![Beta](https://img.shields.io/github/v/release/helmerzNL/HitRadar?include_prereleases&label=beta&color=orange)](https://github.com/helmerzNL/HitRadar/releases)
[![Buy me a coffee](https://img.shields.io/badge/Buy%20me%20a%20coffee-flux76-FFDD00?logo=buymeacoffee&logoColor=black)](https://buymeacoffee.com/flux76)
[![Ko-fi](https://img.shields.io/badge/Ko--fi-flux76-FF5E5B?logo=kofi&logoColor=white)](https://ko-fi.com/flux76)

[Operations guide](docs/operations.md) · [Changes](docs/releases) · [Report a bug](https://github.com/helmerzNL/HitRadar/issues/new)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/en/home-dark.png">
  <img src="docs/screenshots/en/home.png" alt="HitRadar: overview of all tracks with counters for charts, editions, unique tracks and entries, plus search, filters and each track's highest position" width="900">
</picture>

</div>

---

> [!NOTE]
> HitRadar v1.0.0 is the first stable release: import, search and analyze charts, bulk-import editions
> and give AI assistants read-only access through MCP.
> Use `latest` or `v1.0.0` for stable; `beta` remains the development channel.
> Scheduled imports and alerts for new chart entries are still coming.

## What can it do?

- **Import charts** – drop up to 60 files at once (PDF, XLS, XLSX or CSV) and import with one bulk action.
  Shared fields and recognizable filenames fill the edition; uncertain lists require review. Charts are not hard-coded: Top 2000, Top 4000, Top 40
  or your own list all work.
- **Fetch official sources** – select Top 2000 years from 1999 or Top 40 years/weeks from 1965.
  Import multiple complete years or the entire available archive with one action and an animated progress bar,
  or choose to preview everything first.
  Missing editions have their own error; existing editions are automatically skipped.
- **One library** – every track appears once, with all of its chart entries. Search by artist or title and filter by
  chart, years and weeks.
- **Chart overview** – logos, edition counts, imported periods and countries on a separate Charts page.
  Select a tile to filter tracks by that chart. **View editions** opens cards with the chart date or week/year
  and the top five, with separate track and artist links.
  Multi-year weekly charts have a year filter; pages contain up to 12 editions.
  Filter by country when charts from multiple countries are present.
  The owner can edit display names, descriptions, countries and logos, or delete a chart with all its editions
  after an extra confirmation.
- **Analyze per track** – number of editions, highest position, average position and every entry at a glance.
- **Analyze chart histories** – top-N stability, position evolution, risers/fallers and artist representation,
  with a guided drag-or-keyboard builder, graphs, details tables and private saved definitions.
  Missing editions stay visible; release-year/decade analysis awaits original release metadata.
  [Analysis semantics and limits](docs/analyses.md). Owners find **Import charts** in the Charts page header.
- **Statistics** – artist appearances, artists in multiple charts and genre proportions.
  Build, reorder and save filters by drag-and-drop or keyboard; view filters, graphs and details tables.
  Genre proportions use cached artist metadata with explicit unknown values.
  [Statistics semantics and limits](docs/statistics.md).
- **Artist page** – background from [MusicBrainz](https://musicbrainz.org), an artist photo, covers, a 30-second
  preview and links to Spotify, YouTube Music and Apple Music.
- **Spotlight** – stage illustrations and a timeline for artists; vinyl, cover art and a per-chart graph for tracks.
  Statistics and milestones come from your own library.
- **Your appearance preferences** – choose system/light/dark, rose/blue/amber, extra contrast and reduced motion
  in Settings. Preferences stay in this browser on this device.
- **About and navigation** – current database size and artist, track, genre and music-image counts
  in **Settings → About**. Collapse the navigation menu; its footer shows the version and build.
  Settings tabs use MDI icons and hide their labels on small screens.
- **Six languages** – Dutch, English, Italian, French, German and Spanish. Click the active flag beside the
  profile menu for all languages in their native names, preserving the current page and filters.
- **Installable app** – a PWA for desktop, phone and tablet, with light and dark themes.
- **Secure passkey sign-in** – no passwords. The owner can invite other users to browse along.
- **Connect your AI assistant** – search charts, tracks, artists and statistics through MCP with OAuth and
  your passkey. Assistants cannot import, change or delete data; you can revoke their access yourself.
  See also [MCP setup](docs/operations.md#mcp-and-ai-assistants).
- **Self-hosted** – a single Docker container for `linux/amd64` and `linux/arm64`; your data stays with you.

## Bulk import

As the owner, open **Import charts** and choose how to supply the editions:

1. **Official sources:** select Top 2000 or Top 40, the oldest start year and the newest end year. For complete
   Top 40 years, choose **All weeks / complete years (1–53)**. For example, 1965–2004 and weeks 1–52 process
   2,080 editions with one start, not 40 separate imports. The entire available archive fits in one job.
   Selected weeks apply to every selected year; the latest year stops at its latest published week.
   Missing historical weeks (including week 53) are reported individually and processing continues.
2. **Your own files:** drop PDF, XLS, XLSX or CSV files onto the upload area, with at most 60 editions in the
   combined queue. Each file may contain up to 4 MiB and 10,000 entries. Optionally enter a shared chart name and
   year for uploads. A filename such as `Top 40-2025-week-01.csv` fills the chart, year and week.
   Check the fields before importing.
3. Click **Import in one go**. Complete new editions from official sources are saved immediately. For uploaded
   CSV/Excel files, this applies to Top 40, Top 2000 and Top 4000 with the expected complete sequence of positions
   and appropriate annual/weekly metadata.

**Billboard Hot 100:** choose **Billboard Hot 100 · UTData**, a start/end chart date or
**Entire available archive**. HitRadar downloads only the [UTData archive](https://utdata.github.io/rwd-billboard-data/),
up to **50 MiB**, and splits it by chart date. Ordinary uploads and other source responses remain limited to
4 MiB. Only editions with exactly 100 unique positions (1–100) are saved; invalid editions fail without stopping
the rest. The original chart date is preserved; year/week filters use its ISO week-year.
Selected editions are staged on the server, so resuming or confirming does not require another download.

Existing editions are automatically skipped without changing saved data. PDFs, unknown
chart lengths, missing positions and unclear edition metadata still require review. Check the preview and choose **Import**, or confirm
several previews with **Import all ready editions**. For source imports, you can also select **Preview everything
first**. Invalid files and missing source editions have their own error messages and do not block other imports.
Results and reviews use pages of 20 editions; progress and counters always cover the entire job.

Uploads are staged on the server one file at a time; wait until staging finishes before navigating away.
Only received files are stored on the server. After an interrupted upload, return to start the received files
and select any unsubmitted files again. The batch then runs entirely on the server, even when you leave the page
or close the browser. Returning restores status and previews.

The progress bar shows completed editions, skipped editions, saved entries, reviews and failures. Animated documents, chart
positions and an equalizer visualize processing on desktop, tablet and phone; reduced-motion preferences disable
the animation. **Stop after this edition** finishes the current edition and pauses the remaining editions;
you can resume later. Staged, paused and completed batches and previews are retained for up to 7 days.
The server holds at most 4 batches; remove old batches to free space. Manual previews and confirmed reimports remain available.

## MCP: connect your AI assistant

MCP gives an AI assistant read-only access to your library: retrieve charts and editions, search tracks, inspect
entries and statistics, and look up artist information and listening links. It is not an import or administration
interface.

1. Open **Profile → AI apps** at `/profile/ai` (Settings links there) and copy the MCP address.
2. Add that address as a custom HTTP connector in your assistant, for example `https://hitradar.example.com/mcp`.
3. Sign in with your HitRadar passkey and explicitly approve access through OAuth.

For Claude Code:

```sh
claude mcp add --transport http hitradar https://hitradar.example.com/mcp
```

For VS Code, in `.vscode/mcp.json`:

```json
{"servers":{"hitradar":{"type":"http","url":"https://hitradar.example.com/mcp"}}}
```

Replace the example address with your own `HITRADAR_ORIGIN`. Connector availability in Claude, ChatGPT and other
clients depends on the client and your account. In **AI apps**, each user can view and revoke their own
connections; the owner can disable MCP for the entire installation.
The tab has separate cards for owner configuration, connecting assistants, read-only tools and connected apps.
Four expandable guides cover Claude, Claude Code, ChatGPT and GitHub Copilot / VS Code in all six languages.
The owner sees the public origin read-only: change `HITRADAR_ORIGIN` in deployment configuration to change it.
When MCP is off, connection instructions, tools and apps are hidden; the owner control remains accessible.
There is no public-origin override, automatic URL detection, per-tool switch or last-used tracking in this UI.

MCP runs at **`/mcp` on the same web port 7272**: no separate container or port 7273. Forward `/oauth/*` and
`/.well-known/oauth-*` through your HTTPS proxy too, preserve `Authorization`, `Origin` and `MCP-Protocol-Version`,
and do not cache these routes. Remote connectors need a reachable public HTTPS address.
`HITRADAR_MCP_ENABLED=true` is the initial default; the stored owner setting takes precedence.
HTTPS assistants on a public HTTPS installation need no `HITRADAR_MCP_ORIGINS` configuration. Only local HTTP
browser tools such as MCP Inspector need their exact origins in that setting, comma-separated, never `*`.
The proxy must preserve the public `Host`: HitRadar checks it against `HITRADAR_ORIGIN` to prevent DNS rebinding.
Web cookies cannot authorize MCP calls; every connection needs its own read consent. Multiple connections,
including grants for the same assistant, can coexist and be revoked individually without disconnecting the others.

## Screenshots

<table>
  <tr>
    <td width="50%"><img src="docs/screenshots/en/track.png" alt="Track page for Hey Jude with cover, preview, per-chart statistics and all chart entries"></td>
    <td width="50%"><img src="docs/screenshots/en/artist.png" alt="Artist page for The Beatles with photo, genres, links and the tracks in your library"></td>
  </tr>
  <tr>
    <td align="center"><b>Per track</b>: entries, highest and average position</td>
    <td align="center"><b>Per artist</b>: info, previews and chart entries</td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/screenshots/en/import.png" alt="Import page with a drop zone and two CSV files with chart name, year and week"></td>
    <td width="50%"><img src="docs/screenshots/en/home-dark.png" alt="The track overview in the dark theme"></td>
  </tr>
  <tr>
    <td align="center"><b>Import</b>: several files at once</td>
    <td align="center"><b>Dark theme</b></td>
  </tr>
</table>

## Installation (self-hosted)

You need a Linux host with Docker (amd64 or arm64) and an HTTPS reverse proxy. Passkeys only work over HTTPS
(or on `localhost`).

1. Get the repository onto your server and create your own `.env`:

   ```sh
   git clone -b beta https://github.com/helmerzNL/HitRadar.git && cd HitRadar
   cp .env.example .env
   ```
2. In `.env`, set at least:
   - `HITRADAR_ORIGIN` – the public HTTPS address, for example `https://hitradar.example.com`;
   - `DATA_PATH` – an absolute folder on the host for your data, for example `/srv/hitradar`;
   - `HITRADAR_SETUP_CODE` – a random code for the first owner. Generate one with:

     ```sh
     python -c "import secrets; print(secrets.token_urlsafe(32))"
     ```

3. Pick a channel with `HITRADAR_TAG`: `latest` (stable) or `beta` (with its own `DATA_PATH`). Until the first
   stable release is out, use `beta`.
4. Start HitRadar:

   ```sh
   docker compose pull app
   docker compose up -d --wait app
   ```

5. Point your reverse proxy at port `7272` on the host and open the address from `HITRADAR_ORIGIN`. Enter the setup
   code and create your passkey. You can then remove `HITRADAR_SETUP_CODE`.
6. Install the app with your browser's install option, or on iPhone/iPad via **Share → Add to Home Screen**.

To check that it runs: `GET /healthz` returns `{"status":"ok"}` and `GET /api/version` shows the version.
Stop with `docker compose stop app`; update with `sh scripts/update.sh`, which takes a backup first.

Web Push, updates and rollback, backups and local development are covered in the
[operations guide](docs/operations.md).

## Backup and restore

The owner can create, download, upload and restore ZIP backups under **Settings → Backup and restore**.
Databases, profile photos and local images are saved to `DATA_PATH/backup/hitradar-<UTC-timestamp>.zip`.
Restoration requires confirmation, creates a safety backup first and then requires signing in again.
See [the operations guide](docs/operations.md#browser-zip-backups) for limits and recovery requirements.

## Local development

With Python 3.15 and [uv](https://docs.astral.sh/uv/):

```sh
uv sync --locked
uv run --locked hypercorn --bind 127.0.0.1:7272 --workers 0 app:app
```

Open `http://localhost:7272` and stop with Ctrl+C. Set `HITRADAR_SETUP_CODE` in your shell to create the first
passkey. Enable the git hooks with `python scripts/setup_hooks.py`. New features go to `beta` through a pull request.

The [database benchmark](docs/performance.md) documents two-million-entry performance,
measurement methods and the first upgrade's startup, memory and storage implications.

## Support the project

Like HitRadar? A ⭐ on GitHub helps, as does a coffee via [Buy me a coffee](https://buymeacoffee.com/flux76) or
[Ko-fi](https://ko-fi.com/flux76).
