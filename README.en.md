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
> HitRadar is in active development. The foundation is in place: import charts, search them and explore them per
> track or artist, and fetch Top 2000 and Top 40 editions automatically. Scheduled imports, alerts for new
> chart entries are coming. Read-only MCP for AI assistants is available with per-user OAuth consent.

## What can it do?

- **Import charts** – drop up to 20 files at once (PDF, XLS, XLSX or CSV). For each file you set the chart name, the
  year and optionally the week, check a preview, then import. Charts are not hard-coded: Top 2000, Top 4000, Top 40
  or your own list all work.
- **Fetch official sources** – select Top 2000 years from 1999 or Top 40 years/weeks from 1965.
  Fetch up to 60 editions per batch, review the previews and import individually or all at once.
  Missing editions have their own error; existing editions are not duplicated.
- **One library** – every track appears once, with all of its chart entries. Search by artist or title and filter by
  chart, years and weeks.
- **Analyze per track** – number of editions, highest position, average position and every entry at a glance.
- **Artist page** – background from [MusicBrainz](https://musicbrainz.org), an artist photo, covers, a 30-second
  preview and links to Spotify, YouTube Music and Apple Music.
- **Six languages** – Dutch, English, Italian, French, German and Spanish.
- **Installable app** – a PWA for desktop, phone and tablet, with light and dark themes.
- **Secure passkey sign-in** – no passwords. The owner can invite other users to browse along.
- **AI assistants via MCP** – read charts, tracks, artists and statistics through `/mcp`, with passkey sign-in,
  OAuth consent and revocation per user. No imports or destructive tools. See [MCP setup](docs/operations.md#mcp-and-ai-assistants).
- **Self-hosted** – a single Docker container for `linux/amd64` and `linux/arm64`; your data stays with you.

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

## Local development

With Python 3.15 and [uv](https://docs.astral.sh/uv/):

```sh
uv sync --locked
uv run --locked hypercorn --bind 127.0.0.1:7272 --workers 0 app:app
```

Open `http://localhost:7272` and stop with Ctrl+C. Set `HITRADAR_SETUP_CODE` in your shell to create the first
passkey. Enable the git hooks with `python scripts/setup_hooks.py`. New features go to `beta` through a pull request.

## Support the project

Like HitRadar? A ⭐ on GitHub helps, as does a coffee via [Buy me a coffee](https://buymeacoffee.com/flux76) or
[Ko-fi](https://ko-fi.com/flux76).
