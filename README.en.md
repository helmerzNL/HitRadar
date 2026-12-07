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
- **Compare charts** – place two to thirty chart editions side by side; lines between them show where each record went.
  Hover over a record to follow it across all editions; zoom with + and −, pinch or Ctrl + scroll. Export the comparison as SVG or as an A3/A2 PDF.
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
- **Secure sign-in** – passkeys, password with mandatory authenticator MFA, and optional OpenID Connect.
  The owner can invite other users and control password login without locking accounts out.
  [Authentication and recovery](docs/authentication.md).
- **Connect your AI assistant** – search charts, tracks, artists and statistics through MCP with OAuth and
  your account. Assistants cannot import, change or delete data; you can revoke their access yourself.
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
3. Sign in to your HitRadar account and explicitly approve access through OAuth.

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

Explore HitRadar **v1.0.2** in light and dark: the gallery follows your browser's theme.
The complete catalogue below covers **38 screens**, each in both themes and in
[Dutch](docs/screenshots/nl) and [English](docs/screenshots/en).

These captures use an isolated demonstration library with 3 charts, 40 editions, 36 tracks and 960 entries.
Positions and metadata are illustrative sample data, not official historical rankings.
HitRadar's own illustrations appear where photos, covers or audio previews are unavailable.
The desktop viewport is 1440 × 1000 pixels; long settings panels and builders are captured in full.
Tablet captures are 768 × 1024 pixels.

<table>
  <tr>
    <td width="50%"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/en/charts-dark.png"><img src="docs/screenshots/en/charts.png" alt="Chart overview with country filter, imported periods and edition links" width="450"></picture></td>
    <td width="50%"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/en/track-dark.png"><img src="docs/screenshots/en/track.png" alt="Bohemian Rhapsody with vinyl illustration, listening links, counts and position history" width="450"></picture></td>
  </tr>
  <tr>
    <td align="center"><b>Your charts</b> — countries, periods and editions</td>
    <td align="center"><b>The story of a hit</b> — track spotlight and chart history</td>
  </tr>
  <tr>
    <td width="50%"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/en/artist-dark.png"><img src="docs/screenshots/en/artist.png" alt="Queen in the spotlight with stage illustration, library statistics and artist information" width="450"></picture></td>
    <td width="50%"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/en/analyze-evolution-dark.png"><img src="docs/screenshots/en/analyze-evolution.png" alt="Position evolution for three Queen tracks with line graph, legend and detail table" width="450"></picture></td>
  </tr>
  <tr>
    <td align="center"><b>Artists in the spotlight</b> — information, tracks and milestones</td>
    <td align="center"><b>Analyze chart histories</b> — from definition to graph</td>
  </tr>
  <tr>
    <td width="50%"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/en/statistics-dark.png"><img src="docs/screenshots/en/statistics.png" alt="Artist appearances in the top 10 of 2024–2025 with filters, bar chart and detail table" width="450"></picture></td>
    <td width="50%"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/en/import-files-dark.png"><img src="docs/screenshots/en/import-files.png" alt="Upload area with two CSV files and automatically recognized chart names, years and weeks" width="450"></picture></td>
  </tr>
  <tr>
    <td align="center"><b>Statistics</b> — compare artists, charts and genres</td>
    <td align="center"><b>Bulk import</b> — drop, review and process together</td>
  </tr>
  <tr>
    <td width="50%"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/en/settings-dark.png"><img src="docs/screenshots/en/settings.png" alt="Settings for light or dark mode, accent color, contrast, reduced motion and language" width="450"></picture></td>
    <td width="50%"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/en/backups-dark.png"><img src="docs/screenshots/en/backups.png" alt="Backup management with ZIP backup, download, upload and restore controls" width="450"></picture></td>
  </tr>
  <tr>
    <td align="center"><b>Your appearance</b> — theme, color and accessibility</td>
    <td align="center"><b>Your data stays yours</b> — backup and restore</td>
  </tr>
</table>

<details>
<summary><b>All screenshots — open any screen in light or dark</b></summary>

### Library, charts and music

| Screen | Light | Dark |
|---|---|---|
| Track library and counters | [Light](docs/screenshots/en/home.png) | [Dark](docs/screenshots/en/home-dark.png) |
| Search and chart/year filters | [Light](docs/screenshots/en/library-filters.png) | [Dark](docs/screenshots/en/library-filters-dark.png) |
| Charts and country filter | [Light](docs/screenshots/en/charts.png) | [Dark](docs/screenshots/en/charts-dark.png) |
| Weekly editions, year filter and top five | [Light](docs/screenshots/en/editions.png) | [Dark](docs/screenshots/en/editions-dark.png) |
| Manage chart name, description, country and logo | [Light](docs/screenshots/en/chart-edit.png) | [Dark](docs/screenshots/en/chart-edit-dark.png) |
| Track spotlight and listening links | [Light](docs/screenshots/en/track.png) | [Dark](docs/screenshots/en/track-dark.png) |
| Track statistics and individual chart entries | [Light](docs/screenshots/en/track-entries.png) | [Dark](docs/screenshots/en/track-entries-dark.png) |
| Artist spotlight and background | [Light](docs/screenshots/en/artist.png) | [Dark](docs/screenshots/en/artist-dark.png) |
| Artist tracks, chart graphs and milestones | [Light](docs/screenshots/en/artist-tracks.png) | [Dark](docs/screenshots/en/artist-tracks-dark.png) |

### Import

| Screen | Light | Dark |
|---|---|---|
| Official sources, complete years and preview option | [Light](docs/screenshots/en/import.png) | [Dark](docs/screenshots/en/import-dark.png) |
| Billboard Hot 100 through UTData and chart dates | [Light](docs/screenshots/en/import-billboard.png) | [Dark](docs/screenshots/en/import-billboard-dark.png) |
| Multiple files and recognized edition fields | [Light](docs/screenshots/en/import-files.png) | [Dark](docs/screenshots/en/import-files-dark.png) |
| Preview and review before importing | [Light](docs/screenshots/en/import-preview.png) | [Dark](docs/screenshots/en/import-preview-dark.png) |
| Server batch, progress and editions requiring review | [Light](docs/screenshots/en/import-batch.png) | [Dark](docs/screenshots/en/import-batch-dark.png) |

### Analysis and statistics

| Screen | Light | Dark |
|---|---|---|
| Analysis presets and guided builder | [Light](docs/screenshots/en/analyze.png) | [Dark](docs/screenshots/en/analyze-dark.png) |
| Select tracks for position evolution | [Light](docs/screenshots/en/analyze-evolution-builder.png) | [Dark](docs/screenshots/en/analyze-evolution-builder-dark.png) |
| Top-N stability | [Light](docs/screenshots/en/analyze-stability.png) | [Dark](docs/screenshots/en/analyze-stability-dark.png) |
| Position evolution | [Light](docs/screenshots/en/analyze-evolution.png) | [Dark](docs/screenshots/en/analyze-evolution-dark.png) |
| Risers and fallers | [Light](docs/screenshots/en/analyze-movement.png) | [Dark](docs/screenshots/en/analyze-movement-dark.png) |
| Artist representation per edition | [Light](docs/screenshots/en/analyze-artists.png) | [Dark](docs/screenshots/en/analyze-artists-dark.png) |
| Private saved analyses | [Light](docs/screenshots/en/analyze-saved.png) | [Dark](docs/screenshots/en/analyze-saved-dark.png) |
| Build and reorder statistics filters | [Light](docs/screenshots/en/statistics-builder.png) | [Dark](docs/screenshots/en/statistics-builder-dark.png) |
| Artist appearances | [Light](docs/screenshots/en/statistics.png) | [Dark](docs/screenshots/en/statistics-dark.png) |
| Artists in multiple charts | [Light](docs/screenshots/en/statistics-cross-charts.png) | [Dark](docs/screenshots/en/statistics-cross-charts-dark.png) |
| Genre proportions and metadata coverage | [Light](docs/screenshots/en/statistics-genres.png) | [Dark](docs/screenshots/en/statistics-genres-dark.png) |
| Private saved statistics | [Light](docs/screenshots/en/statistics-saved.png) | [Dark](docs/screenshots/en/statistics-saved-dark.png) |

### Account, settings and app

| Screen | Light | Dark |
|---|---|---|
| Passkey sign-in | [Light](docs/screenshots/en/login.png) | [Dark](docs/screenshots/en/login-dark.png) |
| Profile and profile photo | [Light](docs/screenshots/en/profile.png) | [Dark](docs/screenshots/en/profile-dark.png) |
| Manage passkeys | [Light](docs/screenshots/en/passkeys.png) | [Dark](docs/screenshots/en/passkeys-dark.png) |
| Users and invitations | [Light](docs/screenshots/en/users.png) | [Dark](docs/screenshots/en/users-dark.png) |
| AI apps, MCP guides and read-only tools | [Light](docs/screenshots/en/ai.png) | [Dark](docs/screenshots/en/ai-dark.png) |
| Appearance, accessibility and languages | [Light](docs/screenshots/en/settings.png) | [Dark](docs/screenshots/en/settings-dark.png) |
| Backup and restore | [Light](docs/screenshots/en/backups.png) | [Dark](docs/screenshots/en/backups-dark.png) |
| PWA installation and notifications | [Light](docs/screenshots/en/device.png) | [Dark](docs/screenshots/en/device-dark.png) |
| Version, database size and library counts | [Light](docs/screenshots/en/about.png) | [Dark](docs/screenshots/en/about-dark.png) |
| Language menu with all six languages | [Light](docs/screenshots/en/languages.png) | [Dark](docs/screenshots/en/languages-dark.png) |
| Collapsed navigation menu | [Light](docs/screenshots/en/navigation.png) | [Dark](docs/screenshots/en/navigation-dark.png) |
| Library on tablet | [Light](docs/screenshots/en/tablet.png) | [Dark](docs/screenshots/en/tablet-dark.png) |

</details>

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
   code and choose a passkey, password with authenticator MFA, or OpenID Connect. You can configure the OIDC
   provider in the same wizard. You can then remove `HITRADAR_SETUP_CODE`.
   See [authentication](docs/authentication.md) for provider settings and preserving the encryption key separately.
6. Install the app with your browser's install option, or on iPhone/iPad via **Share → Add to Home Screen**.

To check that it runs: `GET /healthz` returns `{"status":"ok"}` and `GET /api/version` shows the version.
Stop with `docker compose stop app`; update with `sh scripts/update.sh`, which takes a backup first.

Web Push, updates and rollback, backups and local development are covered in the
[operations guide](docs/operations.md).

## Backup and restore

The owner can create, download, upload and restore ZIP backups under **Settings → Backup and restore**.
Chart data and local images are saved to `DATA_PATH/backup/hitradar-<UTC-timestamp>.zip`.
Upload using the file picker or drag-and-drop; Download, Restore and Delete sit beside each backup,
with its original creation time as DD-MM-YYYY - HH:MM. Deletion requires confirmation.
Progress appears only in this panel; navigating away keeps the operation running invisibly.
Returning shows the current progress again. Restore creates a safety backup first.
Accounts, passkeys, passwords, sign-in settings and sessions remain unchanged; no new sign-in is needed.
Create a fresh data backup after this update: old ZIP backups containing accounts are no longer accepted.
See [the operations guide](docs/operations.md#browser-zip-backups) for limits and recovery requirements.

## Local development

With Python 3.15 and [uv](https://docs.astral.sh/uv/):

```sh
uv sync --locked
uv run --locked hypercorn --bind 127.0.0.1:7272 --workers 0 app:app
```

Open `http://localhost:7272` and stop with Ctrl+C. Set `HITRADAR_SETUP_CODE` in your shell to create the first
owner with a passkey, password with MFA, or OpenID Connect. Enable the git hooks with `python scripts/setup_hooks.py`.
New features go to `beta` through a pull request.

The [database benchmark](docs/performance.md) documents two-million-entry performance,
measurement methods and the first upgrade's startup, memory and storage implications.

## Support the project

Like HitRadar? A ⭐ on GitHub helps, as does a coffee via [Buy me a coffee](https://buymeacoffee.com/flux76) or
[Ko-fi](https://ko-fi.com/flux76).
