<div align="center">

<img src="static/icon-192.png" alt="Logo van HitRadar" width="128">

# HitRadar

**Elke hitlijst op je radar.**

Hitlijsten zoals de [Top 2000](https://www.nporadio2.nl/top2000), de Top 40 of je eigen lijstjes verzamelen,
organiseren en analyseren op één plek. Importeer edities uit PDF, Excel of CSV, zoek door alle noteringen heen
en zie per nummer en artiest hoe ze het door de jaren heen deden. Voor wie van hitlijsten houdt en de app zelf host.

🇳🇱 **Nederlands** · 🇬🇧 [English](README.en.md)

[![Platform](https://img.shields.io/badge/platform-iOS%20%7C%20Android%20%7C%20Web-blue)](#installatie-zelf-hosten)
[![Self-hosted](https://img.shields.io/badge/self--hosted-Docker-2496ED?logo=docker&logoColor=white)](#installatie-zelf-hosten)
[![Talen](https://img.shields.io/badge/languages-NL%20%7C%20EN%20%7C%20IT%20%7C%20FR%20%7C%20DE%20%7C%20ES-lightgrey)](#wat-kan-het)

[![Laatste commit](https://img.shields.io/github/last-commit/helmerzNL/HitRadar/beta)](https://github.com/helmerzNL/HitRadar/commits/beta)
[![Commitactiviteit](https://img.shields.io/github/commit-activity/m/helmerzNL/HitRadar/beta)](https://github.com/helmerzNL/HitRadar/graphs/commit-activity)
[![Forks](https://img.shields.io/github/forks/helmerzNL/HitRadar?style=social)](https://github.com/helmerzNL/HitRadar/forks)
[![Sterren](https://img.shields.io/github/stars/helmerzNL/HitRadar?style=social)](https://github.com/helmerzNL/HitRadar/stargazers)
[![Issues](https://img.shields.io/github/issues/helmerzNL/HitRadar)](https://github.com/helmerzNL/HitRadar/issues)
[![Bijdragers](https://img.shields.io/github/contributors/helmerzNL/HitRadar)](https://github.com/helmerzNL/HitRadar/graphs/contributors)

[![Release](https://img.shields.io/github/v/release/helmerzNL/HitRadar)](https://github.com/helmerzNL/HitRadar/releases/latest)
[![Beta](https://img.shields.io/github/v/release/helmerzNL/HitRadar?include_prereleases&label=beta&color=orange)](https://github.com/helmerzNL/HitRadar/releases)
[![Buy me a coffee](https://img.shields.io/badge/Buy%20me%20a%20coffee-flux76-FFDD00?logo=buymeacoffee&logoColor=black)](https://buymeacoffee.com/flux76)
[![Ko-fi](https://img.shields.io/badge/Ko--fi-flux76-FF5E5B?logo=kofi&logoColor=white)](https://ko-fi.com/flux76)

[Beheerhandleiding (EN)](docs/operations.md) · [Wijzigingen](docs/releases) · [Een fout melden](https://github.com/helmerzNL/HitRadar/issues/new)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/nl/home-dark.png">
  <img src="docs/screenshots/nl/home.png" alt="HitRadar: overzicht van alle tracks met tellers voor hitlijsten, edities, unieke tracks en noteringen, plus zoeken, filters en de hoogste notering per nummer" width="900">
</picture>

</div>

---

> [!NOTE]
> HitRadar is volop in ontwikkeling. De basis staat: hitlijsten importeren, doorzoeken en per nummer of artiest
> bekijken en Top 2000- en Top 40-edities automatisch ophalen. Periodieke imports, meldingen bij nieuwe
> noteringen volgen nog. Alleen-lezen MCP voor AI-assistenten is beschikbaar met OAuth-toestemming per gebruiker.

## Wat kan het?

- **Hitlijsten importeren** – sleep tot 20 bestanden tegelijk (PDF, XLS, XLSX of CSV) naar de app. Je kiest per
  bestand de naam van de hitlijst, het jaar en eventueel de week, bekijkt eerst een voorbeeld en importeert daarna.
  Hitlijsten liggen niet vast: Top 2000, Top 4000, Top 40 of je eigen lijst, alles kan.
- **Officiële bronnen ophalen** – kies Top 2000-jaren vanaf 1999 of Top 40-jaren/weken vanaf 1965.
  Haal tot 60 edities per batch op, controleer de voorbeelden en importeer afzonderlijk of allemaal tegelijk.
  Ontbrekende edities krijgen een eigen foutmelding; bestaande edities worden niet gedupliceerd.
- **Eén bibliotheek** – elk nummer staat er één keer in, met al zijn noteringen. Zoek op artiest of titel en filter
  op hitlijst, jaren en weken.
- **Analyseren per nummer** – hoeveel edities, de hoogste notering, de gemiddelde positie en alle noteringen op een rij.
- **Artiestenpagina** – achtergrondinformatie van [MusicBrainz](https://musicbrainz.org), een artiestfoto, hoezen,
  een fragment van 30 seconden en links naar Spotify, YouTube Music en Apple Music.
- **Zes talen** – Nederlands, Engels, Italiaans, Frans, Duits en Spaans.
- **Installeerbaar als app** – een PWA voor computer, telefoon en tablet, met een lichte en donkere weergave.
- **Veilig inloggen met passkeys** – geen wachtwoorden. De eigenaar nodigt andere gebruikers uit om mee te kijken.
- **AI-assistenten via MCP** – lees hitlijsten, tracks, artiesten en statistieken via `/mcp`, met passkey-login,
  OAuth-toestemming en intrekken per gebruiker. Geen import- of verwijdertools. Zie [MCP instellen](docs/operations.md#mcp-and-ai-assistants).
- **Zelf hosten** – één Docker-container voor `linux/amd64` en `linux/arm64`; je gegevens blijven bij jou.

## Screenshots

<table>
  <tr>
    <td width="50%"><img src="docs/screenshots/nl/track.png" alt="Trackpagina van Hey Jude met hoes, fragment, statistieken per hitlijst en alle noteringen"></td>
    <td width="50%"><img src="docs/screenshots/nl/artist.png" alt="Artiestenpagina van The Beatles met foto, genres, links en de tracks uit je bibliotheek"></td>
  </tr>
  <tr>
    <td align="center"><b>Per nummer</b>: noteringen, hoogste en gemiddelde positie</td>
    <td align="center"><b>Per artiest</b>: info, fragmenten en noteringen</td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/screenshots/nl/import.png" alt="Importpagina met een sleepvlak en twee CSV-bestanden met hitlijstnaam, jaar en week"></td>
    <td width="50%"><img src="docs/screenshots/nl/home-dark.png" alt="Het trackoverzicht in de donkere weergave"></td>
  </tr>
  <tr>
    <td align="center"><b>Importeren</b>: meerdere bestanden tegelijk</td>
    <td align="center"><b>Donkere weergave</b></td>
  </tr>
</table>

## Installatie (zelf hosten)

Je hebt een Linux-host met Docker (amd64 of arm64) en een reverse proxy met HTTPS nodig. Passkeys werken alleen
via HTTPS (of `localhost`).

1. Haal de repository op je server binnen en maak je eigen `.env`:

   ```sh
   git clone -b beta https://github.com/helmerzNL/HitRadar.git && cd HitRadar
   cp .env.example .env
   ```
2. Vul in `.env` minimaal in:
   - `HITRADAR_ORIGIN` – het publieke HTTPS-adres, bijvoorbeeld `https://hitradar.example.com`;
   - `DATA_PATH` – een absolute map op de host voor de gegevens, bijvoorbeeld `/srv/hitradar`;
   - `HITRADAR_SETUP_CODE` – een willekeurige code voor de eerste eigenaar. Maak er een met:

     ```sh
     python -c "import secrets; print(secrets.token_urlsafe(32))"
     ```

3. Kies het kanaal met `HITRADAR_TAG`: `latest` (stabiel) of `beta` (met een eigen `DATA_PATH`). Zolang er nog
   geen stabiele release is, gebruik je `beta`.
4. Start HitRadar:

   ```sh
   docker compose pull app
   docker compose up -d --wait app
   ```

5. Laat je reverse proxy naar poort `7272` van de host wijzen en open het adres uit `HITRADAR_ORIGIN`. Vul de
   setupcode in en maak je passkey aan. Daarna kun je `HITRADAR_SETUP_CODE` weer weghalen.
6. Installeer de app via de installatieoptie van je browser, of op iPhone/iPad via **Deel → Zet op beginscherm**.

Controleren of alles draait: `GET /healthz` geeft `{"status":"ok"}` en `GET /api/version` toont de versie.
Stoppen doe je met `docker compose stop app`; bijwerken met `sh scripts/update.sh`, dat eerst een back-up maakt.

Web Push, updates en terugdraaien, back-ups en lokale ontwikkeling staan in de
[beheerhandleiding](docs/operations.md) (Engels).

## Lokaal ontwikkelen

Met Python 3.15 en [uv](https://docs.astral.sh/uv/):

```sh
uv sync --locked
uv run --locked hypercorn --bind 127.0.0.1:7272 --workers 0 app:app
```

Open `http://localhost:7272` en stop met Ctrl+C. Zet `HITRADAR_SETUP_CODE` in je shell om de eerste passkey aan te
maken. Activeer de git-hooks met `python scripts/setup_hooks.py`. Nieuwe functies gaan via een pull request naar `beta`.

## Steun het project

Vind je HitRadar handig? Een ⭐ op GitHub helpt, net als een kop koffie via
[Buy me a coffee](https://buymeacoffee.com/flux76) of [Ko-fi](https://ko-fi.com/flux76).
