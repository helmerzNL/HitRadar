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
> HitRadar v1.0.0 is de eerste stabiele release: hitlijsten importeren, doorzoeken en analyseren,
> edities in bulk importeren en AI-assistenten alleen-lezen-toegang geven via MCP.
> Gebruik `latest` of `v1.0.0` voor stabiel; `beta` blijft het ontwikkelkanaal.
> Periodieke imports en meldingen bij nieuwe noteringen volgen nog.

## Wat kan het?

- **Hitlijsten importeren** – sleep tot 60 bestanden tegelijk (PDF, XLS, XLSX of CSV) naar de app en importeer
  met één bulkactie. Gedeelde velden en herkenbare bestandsnamen vullen de editie in; twijfelgevallen blijven ter controle staan.
  Hitlijsten liggen niet vast: Top 2000, Top 4000, Top 40 of je eigen lijst, alles kan.
- **Officiële bronnen ophalen** – kies Top 2000-jaren vanaf 1999 of Top 40-jaren/weken vanaf 1965.
  Importeer meerdere volledige jaargangen of het hele beschikbare archief met één actie en een geanimeerde
  voortgangsbalk. Je kunt ook eerst alle voorbeelden tonen.
  Ontbrekende edities krijgen een eigen foutmelding; bestaande edities worden automatisch overgeslagen.
- **Eén bibliotheek** – elk nummer staat er één keer in, met al zijn noteringen. Zoek op artiest of titel en filter
  op hitlijst, jaren en weken.
- **Hitlijstenoverzicht** – logo's, aantallen edities, geïmporteerde periodes en landen op een aparte pagina Hitlijsten.
  Klik op de tegel om de tracks op die hitlijst te filteren. **Bekijk edities** toont kaartjes met de
  chartdatum of week/jaar en de top 5, met aparte links naar tracks en artiesten.
  Weeklijsten met meerdere jaren krijgen een jaarfilter; er staan maximaal 12 edities op een pagina.
  Filter op land wanneer hitlijsten uit meerdere landen aanwezig zijn.
  De eigenaar kan weergavenamen, omschrijvingen, landen en logo's aanpassen, of na een extra bevestiging een
  hitlijst met alle bijbehorende edities verwijderen.
- **Analyseren per nummer** – hoeveel edities, de hoogste notering, de gemiddelde positie en alle noteringen op een rij.
- **Chartgeschiedenis analyseren** – top-N-stabiliteit, positieverloop, stijgers/dalers en artiestenverdeling,
  met een stapsgewijze sleep-/toetsenbordbouwer, grafieken, detailtabellen en privé bewaarde definities.
  Ontbrekende edities blijven zichtbaar; releasejaar-/decenniumanalyses wachten op oorspronkelijke releasemetadata.
  [Betekenis en limieten (EN)](docs/analyses.md). De eigenaar vindt **Charts importeren** in de kop van Charts.
- **Vergelijken** – zet twee tot dertig edities van hitlijsten naast elkaar; lijnen tussen de edities laten zien waar elke plaat
  naartoe is gegaan. Beweeg over een plaat om hem door alle edities te volgen; zoom met + en −, knijpen of Ctrl + scrollen. Exporteer de vergelijking als SVG of als PDF op A3/A2.
- **Statistieken** – artiestvermeldingen, artiesten in meerdere hitlijsten en genreverhoudingen.
  Bouw, orden en bewaar filters met drag-and-drop of het toetsenbord; bekijk filters, grafieken en detailtabellen.
  Genreverhoudingen gebruiken opgeslagen artiestmetadata met zichtbare onbekende waarden.
  [Betekenis en limieten (EN)](docs/statistics.md).
- **Artiestenpagina** – achtergrondinformatie van [MusicBrainz](https://musicbrainz.org), een artiestfoto, hoezen,
  een fragment van 30 seconden en links naar Spotify, YouTube Music en Apple Music.
- **Spotlight** – podiumillustraties en een tijdlijn bij artiesten; vinyl, hoesontwerp en een grafiek per hitlijst
  bij tracks. Statistieken en mijlpalen komen uit je eigen bibliotheek.
- **Weergave naar wens** – kies in Instellingen systeem/licht/donker, roze/blauw/amber, extra contrast en minder
  beweging. Je voorkeuren blijven in deze browser op dit apparaat bewaard.
- **Over en navigatie** – actuele databasegrootte en aantallen artiesten, tracks, genres en muziekafbeeldingen
  in **Instellingen → Over**. Het menu is inklapbaar en toont onderin versie en build.
  Instellingentabs hebben MDI-iconen; op kleine schermen verdwijnen de labels.
- **Zes talen** – Nederlands, Engels, Italiaans, Frans, Duits en Spaans. Klik naast je profielmenu op de actieve
  vlag voor alle talen met hun eigen naam; de huidige pagina en filters blijven behouden.
- **Installeerbaar als app** – een PWA voor computer, telefoon en tablet, met een lichte en donkere weergave.
- **Veilig inloggen** – passkeys, wachtwoord met verplichte authenticator-MFA en optioneel OpenID Connect.
  De eigenaar nodigt gebruikers uit en kan inloggen met wachtwoord uitschakelen zonder accounts buiten te sluiten.
  [Authenticatie en herstel](docs/authentication.md).
- **Je AI-assistent aansluiten** – doorzoek hitlijsten, tracks, artiesten en statistieken via MCP met OAuth en
  je account. Een assistent kan niets importeren, wijzigen of verwijderen; je kunt de toegang zelf intrekken.
  Zie ook [MCP instellen](docs/operations.md#mcp-and-ai-assistants).
- **Zelf hosten** – één Docker-container voor `linux/amd64` en `linux/arm64`; je gegevens blijven bij jou.

## Bulkimport

Open als eigenaar **Hitlijsten importeren** en kies hoe je de edities wilt aanleveren:

1. **Officiële bronnen:** kies Top 2000 of Top 40, het oudste beginjaar en het nieuwste eindjaar. Kies bij Top 40
   **Alle weken / volledige jaargangen (1–53)** voor volledige jaren. Bijvoorbeeld: 1965–2004 en weken 1–52
   verwerkt 2.080 edities met één start, niet 40 losse imports. Het hele beschikbare archief past in één taak.
   De gekozen weken gelden voor elk gekozen jaar; het nieuwste jaar stopt bij de laatst gepubliceerde week.
   Ontbrekende historische weken (ook week 53) krijgen een eigen melding; de import gaat verder.
2. **Eigen bestanden:** sleep PDF-, XLS-, XLSX- of CSV-bestanden naar het uploadvlak, maximaal 60 edities in de
   gezamenlijke wachtrij. Elk bestand mag 4 MiB en 10.000 noteringen bevatten. Vul eventueel één hitlijstnaam en
   jaar voor de uploads in. Een bestandsnaam zoals `Top 40-2025-week-01.csv` vult hitlijst, jaar en week in.
   Controleer de velden vóór het importeren.
3. Klik op **Alles in één keer importeren**. Volledige nieuwe edities uit officiële bronnen worden direct
   opgeslagen. Bij eigen CSV-/Excel-bestanden geldt dat voor Top 40, Top 2000 en Top 4000 met de verwachte
   volledige reeks posities en een passende jaar-/weekkoppeling.

**Billboard Hot 100:** kies **Billboard Hot 100 · UTData**, een begin- en eindchartdatum of
**Hele beschikbare archief**. HitRadar haalt uitsluitend het [UTData-archief](https://utdata.github.io/rwd-billboard-data/)
op, maximaal **50 MiB**, en splitst het per chartdatum. Gewone uploads en andere bronresponses blijven maximaal
4 MiB. Alleen edities met precies 100 unieke posities (1–100) worden opgeslagen; ongeldige edities krijgen een
foutmelding zonder de rest te stoppen. De chartdatum blijft bewaard; jaar/weekfilters gebruiken het ISO-weekjaar.
De geselecteerde edities worden op de server klaargezet, zodat hervatten en bevestigen geen nieuwe download vereisen.

Bestaande edities worden automatisch overgeslagen, zonder opgeslagen gegevens te wijzigen.
PDF’s, onbekende hitlijstlengtes, ontbrekende posities en onduidelijke editiegegevens blijven ter controle staan. Controleer de preview en kies
**Importeren**, of bevestig meerdere previews met **Alle klaargezette edities importeren**. Voor bronimports kun
je ook **Eerst alles als voorbeeld tonen** aanvinken. Ongeldige bestanden en ontbrekende bronedities krijgen een
eigen foutmelding en blokkeren de overige imports niet. Resultaten en controles staan op pagina's van 20 edities;
de voortgang en aantallen gelden altijd voor de hele taak.

Uploads worden eerst bestand voor bestand op de server klaargezet; wacht tot dit klaar is voordat je weg navigeert.
Alleen daadwerkelijk ontvangen bestanden staan op de server. Bij onderbroken uploads kun je bij terugkeer deze
bestanden starten en de niet-verstuurde bestanden opnieuw selecteren. Daarna loopt de batch volledig op de
server door, ook als je de pagina verlaat of de browser sluit. Bij terugkeer worden status en previews hersteld.

De voortgangsbalk toont afgeronde edities, overgeslagen edities, opgeslagen noteringen, controles en fouten. Bewegende documenten,
hitlijstposities en een equalizer maken de verwerking zichtbaar op computer, tablet en telefoon; bij verminderde
beweging staat de animatie uit. **Stoppen na deze editie** rondt de huidige editie af en pauzeert de resterende
edities; je kunt later doorgaan. Klaargezette, gepauzeerde en afgeronde batches en previews blijven maximaal
7 dagen bewaard. De server bewaart maximaal 4 batches; verwijder oude batches om ruimte te maken.
Handmatige previews en bevestigde herimports blijven mogelijk.

## MCP: je AI-assistent verbinden

MCP geeft een AI-assistent alleen-lezen-toegang tot je bibliotheek: hitlijsten en edities opvragen, tracks zoeken,
noteringen en statistieken bekijken, en artiestinformatie en luisterlinks ophalen. Het is geen import- of
beheerinterface.

1. Open **Profiel → AI-apps** op `/profile/ai` (Instellingen verwijst daarheen) en kopieer het MCP-adres.
2. Voeg dat adres als eigen HTTP-connector toe aan je assistent, bijvoorbeeld `https://hitradar.example.com/mcp`.
3. Log in op je HitRadar-account en geef expliciet toestemming via OAuth.

Voor Claude Code:

```sh
claude mcp add --transport http hitradar https://hitradar.example.com/mcp
```

Voor VS Code, in `.vscode/mcp.json`:

```json
{"servers":{"hitradar":{"type":"http","url":"https://hitradar.example.com/mcp"}}}
```

Vervang het voorbeeldadres door je eigen `HITRADAR_ORIGIN`. De beschikbaarheid van connectors in Claude,
ChatGPT en andere clients hangt af van de client en je account. Via **AI-apps** bekijkt en verwijdert iedere
gebruiker zijn eigen verbindingen; de eigenaar kan MCP voor de hele installatie uitschakelen.
De tab heeft aparte kaarten voor eigenaarconfiguratie, assistenten verbinden, alleen-lezen-tools en verbonden apps.
Vier uitklapbare handleidingen behandelen Claude, Claude Code, ChatGPT en GitHub Copilot / VS Code in alle zes talen.
De eigenaar ziet de publieke origin alleen-lezen: wijzig `HITRADAR_ORIGIN` in de deploymentconfiguratie.
Als MCP uitstaat, zijn verbindingsinstructies, tools en apps verborgen; de eigenaarbediening blijft bereikbaar.
Deze UI heeft geen publieke-adresoverride, automatische URL-detectie, schakelaars per tool of registratie van het laatste gebruik.

MCP draait op **`/mcp` via dezelfde webpoort 7272**: geen aparte container of poort 7273. Laat je HTTPS-proxy ook
`/oauth/*` en `/.well-known/oauth-*` doorgeven, behoud `Authorization`, `Origin` en `MCP-Protocol-Version` en cache
deze routes niet. Voor externe connectors moet je publieke HTTPS-adres bereikbaar zijn.
`HITRADAR_MCP_ENABLED=true` is de initiële standaard; de opgeslagen eigenaarinstelling gaat voor.
HTTPS-assistenten hebben op een publieke HTTPS-installatie geen `HITRADAR_MCP_ORIGINS` nodig. Alleen lokale
HTTP-browsertools zoals MCP Inspector vereisen hun exacte origin, gescheiden door komma’s, nooit `*`.
De proxy moet de publieke `Host` behouden: HitRadar controleert die tegen `HITRADAR_ORIGIN` om DNS-rebinding te weren.
Webcookies geven geen MCP-toegang; elke verbinding vereist eigen leestoestemming. Meerdere verbindingen kunnen
tegelijk bestaan, ook voor dezelfde assistent, en afzonderlijk worden ingetrokken zonder de andere te verbreken.

## Screenshots

Bekijk HitRadar **v1.0.2** in licht en donker: de galerij volgt het thema van je browser.
De volledige catalogus hieronder bevat **38 schermen**, elk in beide thema's en in
[het Nederlands](docs/screenshots/nl) en [het Engels](docs/screenshots/en).

De opnamen gebruiken een geïsoleerde demonstratiebibliotheek met 3 hitlijsten, 40 edities, 36 tracks en
960 noteringen. Posities en metadata zijn illustratieve voorbeelddata, geen officiële historische ranglijsten.
Waar foto's, hoezen of audiofragmenten ontbreken, zie je de eigen illustraties van HitRadar.
De desktopviewport is 1440 × 1000 pixels; lange instellingen en bouwers zijn volledig vastgelegd.
De tabletopnamen zijn 768 × 1024 pixels.

<table>
  <tr>
    <td width="50%"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/nl/charts-dark.png"><img src="docs/screenshots/nl/charts.png" alt="Hitlijstenoverzicht met landenfilter, geïmporteerde periodes en links naar edities" width="450"></picture></td>
    <td width="50%"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/nl/track-dark.png"><img src="docs/screenshots/nl/track.png" alt="Bohemian Rhapsody met vinylillustratie, luisterlinks, aantallen en positieverloop" width="450"></picture></td>
  </tr>
  <tr>
    <td align="center"><b>Je hitlijsten</b> — landen, periodes en edities</td>
    <td align="center"><b>Het verhaal van een hit</b> — trackspotlight en chartgeschiedenis</td>
  </tr>
  <tr>
    <td width="50%"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/nl/artist-dark.png"><img src="docs/screenshots/nl/artist.png" alt="Queen in de spotlight met podiumillustratie, bibliotheekstatistieken en artiestinformatie" width="450"></picture></td>
    <td width="50%"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/nl/analyze-evolution-dark.png"><img src="docs/screenshots/nl/analyze-evolution.png" alt="Positieverloop van drie Queen-tracks met lijngrafiek, legenda en detailtabel" width="450"></picture></td>
  </tr>
  <tr>
    <td align="center"><b>Artiesten in de spotlight</b> — informatie, tracks en mijlpalen</td>
    <td align="center"><b>Chartgeschiedenis analyseren</b> — van definitie naar grafiek</td>
  </tr>
  <tr>
    <td width="50%"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/nl/statistics-dark.png"><img src="docs/screenshots/nl/statistics.png" alt="Artiestvermeldingen in de top 10 van 2024–2025 met filters, staafdiagram en detailtabel" width="450"></picture></td>
    <td width="50%"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/nl/import-files-dark.png"><img src="docs/screenshots/nl/import-files.png" alt="Uploadvlak met twee CSV-bestanden en automatisch herkende hitlijstnaam, jaar en week" width="450"></picture></td>
  </tr>
  <tr>
    <td align="center"><b>Statistieken</b> — artiesten, hitlijsten en genres vergelijken</td>
    <td align="center"><b>Bulkimport</b> — slepen, controleren en samen verwerken</td>
  </tr>
  <tr>
    <td width="50%"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/nl/settings-dark.png"><img src="docs/screenshots/nl/settings.png" alt="Instellingen voor licht of donker, accentkleur, contrast, minder beweging en taal" width="450"></picture></td>
    <td width="50%"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/nl/backups-dark.png"><img src="docs/screenshots/nl/backups.png" alt="Back-upbeheer met ZIP-back-up, download, upload en herstelbediening" width="450"></picture></td>
  </tr>
  <tr>
    <td align="center"><b>Jouw weergave</b> — thema, kleur en toegankelijkheid</td>
    <td align="center"><b>Je gegevens blijven van jou</b> — back-up en herstel</td>
  </tr>
</table>

<details>
<summary><b>Alle screenshots — open ieder scherm in licht of donker</b></summary>

### Bibliotheek, hitlijsten en muziek

| Scherm | Licht | Donker |
|---|---|---|
| Trackbibliotheek en tellers | [Licht](docs/screenshots/nl/home.png) | [Donker](docs/screenshots/nl/home-dark.png) |
| Zoeken en filteren op hitlijst en jaren | [Licht](docs/screenshots/nl/library-filters.png) | [Donker](docs/screenshots/nl/library-filters-dark.png) |
| Hitlijsten en landenfilter | [Licht](docs/screenshots/nl/charts.png) | [Donker](docs/screenshots/nl/charts-dark.png) |
| Weekedities, jaarfilter en top 5 | [Licht](docs/screenshots/nl/editions.png) | [Donker](docs/screenshots/nl/editions-dark.png) |
| Hitlijstnaam, omschrijving, land en logo beheren | [Licht](docs/screenshots/nl/chart-edit.png) | [Donker](docs/screenshots/nl/chart-edit-dark.png) |
| Trackspotlight en luisterlinks | [Licht](docs/screenshots/nl/track.png) | [Donker](docs/screenshots/nl/track-dark.png) |
| Trackstatistieken en afzonderlijke noteringen | [Licht](docs/screenshots/nl/track-entries.png) | [Donker](docs/screenshots/nl/track-entries-dark.png) |
| Artiestenspotlight en achtergrondinformatie | [Licht](docs/screenshots/nl/artist.png) | [Donker](docs/screenshots/nl/artist-dark.png) |
| Artiesttracks, chartgrafieken en mijlpalen | [Licht](docs/screenshots/nl/artist-tracks.png) | [Donker](docs/screenshots/nl/artist-tracks-dark.png) |

### Importeren

| Scherm | Licht | Donker |
|---|---|---|
| Officiële bronnen, volledige jaargangen en previewoptie | [Licht](docs/screenshots/nl/import.png) | [Donker](docs/screenshots/nl/import-dark.png) |
| Billboard Hot 100 via UTData en chartdatums | [Licht](docs/screenshots/nl/import-billboard.png) | [Donker](docs/screenshots/nl/import-billboard-dark.png) |
| Meerdere bestanden en herkende editievelden | [Licht](docs/screenshots/nl/import-files.png) | [Donker](docs/screenshots/nl/import-files-dark.png) |
| Preview en controle vóór importeren | [Licht](docs/screenshots/nl/import-preview.png) | [Donker](docs/screenshots/nl/import-preview-dark.png) |
| Serverbatch, voortgang en edities ter controle | [Licht](docs/screenshots/nl/import-batch.png) | [Donker](docs/screenshots/nl/import-batch-dark.png) |

### Analyses en statistieken

| Scherm | Licht | Donker |
|---|---|---|
| Analysepresets en stapsgewijze bouwer | [Licht](docs/screenshots/nl/analyze.png) | [Donker](docs/screenshots/nl/analyze-dark.png) |
| Tracks kiezen voor positieverloop | [Licht](docs/screenshots/nl/analyze-evolution-builder.png) | [Donker](docs/screenshots/nl/analyze-evolution-builder-dark.png) |
| Top-N-stabiliteit | [Licht](docs/screenshots/nl/analyze-stability.png) | [Donker](docs/screenshots/nl/analyze-stability-dark.png) |
| Positieverloop | [Licht](docs/screenshots/nl/analyze-evolution.png) | [Donker](docs/screenshots/nl/analyze-evolution-dark.png) |
| Stijgers en dalers | [Licht](docs/screenshots/nl/analyze-movement.png) | [Donker](docs/screenshots/nl/analyze-movement-dark.png) |
| Artiestenverdeling per editie | [Licht](docs/screenshots/nl/analyze-artists.png) | [Donker](docs/screenshots/nl/analyze-artists-dark.png) |
| Privé bewaarde analyses | [Licht](docs/screenshots/nl/analyze-saved.png) | [Donker](docs/screenshots/nl/analyze-saved-dark.png) |
| Statistiekfilters bouwen en ordenen | [Licht](docs/screenshots/nl/statistics-builder.png) | [Donker](docs/screenshots/nl/statistics-builder-dark.png) |
| Artiestvermeldingen | [Licht](docs/screenshots/nl/statistics.png) | [Donker](docs/screenshots/nl/statistics-dark.png) |
| Artiesten in meerdere hitlijsten | [Licht](docs/screenshots/nl/statistics-cross-charts.png) | [Donker](docs/screenshots/nl/statistics-cross-charts-dark.png) |
| Genreverhoudingen en metadatadekking | [Licht](docs/screenshots/nl/statistics-genres.png) | [Donker](docs/screenshots/nl/statistics-genres-dark.png) |
| Privé bewaarde statistieken | [Licht](docs/screenshots/nl/statistics-saved.png) | [Donker](docs/screenshots/nl/statistics-saved-dark.png) |

### Account, instellingen en app

| Scherm | Licht | Donker |
|---|---|---|
| Inloggen met een passkey | [Licht](docs/screenshots/nl/login.png) | [Donker](docs/screenshots/nl/login-dark.png) |
| Profiel en profielfoto | [Licht](docs/screenshots/nl/profile.png) | [Donker](docs/screenshots/nl/profile-dark.png) |
| Passkeys beheren | [Licht](docs/screenshots/nl/passkeys.png) | [Donker](docs/screenshots/nl/passkeys-dark.png) |
| Gebruikers en uitnodigingen | [Licht](docs/screenshots/nl/users.png) | [Donker](docs/screenshots/nl/users-dark.png) |
| AI-apps, MCP-handleidingen en alleen-lezen-tools | [Licht](docs/screenshots/nl/ai.png) | [Donker](docs/screenshots/nl/ai-dark.png) |
| Weergave, toegankelijkheid en talen | [Licht](docs/screenshots/nl/settings.png) | [Donker](docs/screenshots/nl/settings-dark.png) |
| Back-up en herstel | [Licht](docs/screenshots/nl/backups.png) | [Donker](docs/screenshots/nl/backups-dark.png) |
| PWA-installatie en meldingen | [Licht](docs/screenshots/nl/device.png) | [Donker](docs/screenshots/nl/device-dark.png) |
| Versie, databasegrootte en bibliotheekaantallen | [Licht](docs/screenshots/nl/about.png) | [Donker](docs/screenshots/nl/about-dark.png) |
| Taalmenu met alle zes talen | [Licht](docs/screenshots/nl/languages.png) | [Donker](docs/screenshots/nl/languages-dark.png) |
| Ingeklapt navigatiemenu | [Licht](docs/screenshots/nl/navigation.png) | [Donker](docs/screenshots/nl/navigation-dark.png) |
| Bibliotheek op tablet | [Licht](docs/screenshots/nl/tablet.png) | [Donker](docs/screenshots/nl/tablet-dark.png) |

</details>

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
   setupcode in en kies een passkey, wachtwoord met authenticator-MFA of OpenID Connect. De OIDC-provider kun je
   in dezelfde wizard instellen. Daarna kun je `HITRADAR_SETUP_CODE` weer weghalen.
   Zie [authenticatie](docs/authentication.md) voor providerinstellingen en het apart bewaren van de versleutelingssleutel.
6. Installeer de app via de installatieoptie van je browser, of op iPhone/iPad via **Deel → Zet op beginscherm**.

Controleren of alles draait: `GET /healthz` geeft `{"status":"ok"}` en `GET /api/version` toont de versie.
Stoppen doe je met `docker compose stop app`; bijwerken met `sh scripts/update.sh`, dat eerst een back-up maakt.

Web Push, updates en terugdraaien, back-ups en lokale ontwikkeling staan in de
[beheerhandleiding](docs/operations.md) (Engels).

## Back-up en herstel

De eigenaar kan via **Instellingen → Back-up en herstel** ZIP-back-ups maken, downloaden, uploaden en herstellen.
Hitlijstgegevens en lokale afbeeldingen staan in `DATA_PATH/backup/hitradar-<UTC-datum>.zip`.
Upload via de bestandskiezer of drag-and-drop; Download, Herstel en Verwijderen staan naast elke back-up,
met de oorspronkelijke aanmaakdatum als DD-MM-YYYY - HH:MM. Verwijderen vraagt bevestiging.
De voortgang staat alleen in dit blok; na navigeren loopt de actie onzichtbaar door.
Bij terugkeer verschijnt de actuele voortgang weer. Herstel maakt eerst een veiligheidsback-up.
Accounts, passkeys, wachtwoorden, aanmeldinstellingen en sessies blijven ongewijzigd; opnieuw aanmelden is niet nodig.
Maak na deze update een nieuwe databack-up: oude ZIP-back-ups met accounts worden niet meer geaccepteerd.
Zie [de operationele handleiding](docs/operations.md#browser-zip-backups) voor limieten en herstelvoorwaarden.

## Lokaal ontwikkelen

Met Python 3.15 en [uv](https://docs.astral.sh/uv/):

```sh
uv sync --locked
uv run --locked hypercorn --bind 127.0.0.1:7272 --workers 0 app:app
```

Open `http://localhost:7272` en stop met Ctrl+C. Zet `HITRADAR_SETUP_CODE` in je shell om de eerste eigenaar met
een passkey, wachtwoord met MFA of OpenID Connect aan te maken. Activeer de git-hooks met `python scripts/setup_hooks.py`.
Nieuwe functies gaan via een pull request naar `beta`.

De [databasebenchmark](docs/performance.md) beschrijft de prestaties bij twee miljoen noteringen,
de meetmethode en de gevolgen van de eerste upgrade voor opstarttijd, geheugen en schijfruimte.

## Steun het project

Vind je HitRadar handig? Een ⭐ op GitHub helpt, net als een kop koffie via
[Buy me a coffee](https://buymeacoffee.com/flux76) of [Ko-fi](https://ko-fi.com/flux76).
