"use strict";

(() => {
  const el = (id) => document.getElementById(id);
  const copy = el("chart-copy").dataset;
  const page = el("artist-page");
  const name = page.dataset.name;
  const audio = el("artist-audio");
  const message = (template, n) => template.replace("{n}", String(n));
  let active = null;

  async function json(url) {
    const response = await fetch(url, { cache: "no-store" });
    if (response.status === 401) location.reload();
    if (!response.ok) throw new Error(String(response.status));
    return response.json();
  }

  function node(tag, className, text) {
    const item = document.createElement(tag);
    if (className) item.className = className;
    if (text !== undefined) item.textContent = text;
    return item;
  }

  function externalLink(url, label) {
    const link = node("a", "", label);
    link.href = url;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    return link;
  }

  function image(url, className) {
    const picture = node("img", className);
    picture.src = url;
    picture.alt = "";
    picture.loading = "lazy";
    picture.referrerPolicy = "no-referrer";
    return picture;
  }

  function renderInfo(target, info) {
    target.replaceChildren();
    if (info.status !== "ok") {
      const key = { missing: "artistMissing", disabled: "artistDisabled" }[info.status] || "artistUnavailable";
      target.append(node("p", "muted", copy[key]));
      return;
    }
    const chips = node("div", "chips");
    for (const value of [info.type, info.country, ...info.genres.slice(0, 5)]) {
      if (value) chips.append(node("span", "chip", value));
    }
    const facts = node("dl", "facts");
    const activeYears = [info.begin, info.end || (info.begin && !info.ended ? "…" : "")].filter(Boolean).join(" – ");
    for (const [label, value] of [
      [copy.artistType, info.disambiguation],
      [copy.artistActive, activeYears],
    ]) {
      if (value) facts.append(node("dt", "", label), node("dd", "", value));
    }
    target.append(chips, facts);
    if (info.links.length) {
      const links = node("p", "links");
      for (const link of info.links) {
        links.append(externalLink(link.url, new URL(link.url).hostname.replace(/^www\./, "")), " ");
      }
      target.append(links);
    }
    const source = node("p", "muted");
    source.append(externalLink(info.url, copy.artistSource));
    target.append(source);
  }

  function renderSummary(tracks) {
    const entries = tracks.reduce((sum, track) => sum + track.entries, 0);
    const best = Math.min(...tracks.map((track) => track.best ?? Infinity));
    const charts = new Set(tracks.flatMap((track) => track.appearances.map((place) => place.chart)));
    const stats = node("div", "artist-stats");
    for (const [label, value] of [
      [copy.statTracks, tracks.length],
      [copy.statEntries, entries],
      [copy.best, Number.isFinite(best) ? "#" + best : "–"],
      [copy.statCharts, charts.size],
    ]) {
      const stat = node("div", "artist-stat");
      stat.append(node("strong", "", String(value)), node("small", "muted", label));
      stats.append(stat);
    }
    el("artist-summary").replaceChildren(stats);
    el("artist-award").hidden = !Number.isFinite(best);
    el("artist-best").textContent = Number.isFinite(best) ? "#" + best : "";
    const appearances = tracks.flatMap((track) => track.appearances.map((place) => ({ ...place, title: track.title })))
      .sort((a, b) => a.year - b.year || a.week - b.week || a.position - b.position);
    if (!appearances.length) {
      el("artist-timeline").hidden = true;
      return;
    }
    const peak = appearances.reduce((previous, place) => place.position < previous.position ? place : previous);
    const milestones = [
      [copy.firstAppearance, appearances[0]],
      [copy.best, peak],
      [copy.lastAppearance, appearances.at(-1)],
    ].map(([label, place]) => {
      const item = node("li");
      item.append(
        node("small", "", place.chart_date || String(place.year) + (place.week ? " · " + copy.week + " " + place.week : "")),
        node("strong", "", label),
        node("span", "", place.title + " · " + place.chart + " · #" + place.position),
      );
      return item;
    });
    el("artist-milestones").replaceChildren(...milestones);
    el("artist-timeline").hidden = false;
  }

  function setActive(card) {
    if (active && active !== card) {
      active.classList.remove("is-playing");
      active.querySelector(".progress").style.setProperty("--progress", "0%");
      updatePlayButton(active, false);
    }
    active = card;
  }

  function updatePlayButton(card, playing) {
    const button = card.querySelector(".play-button");
    button.setAttribute("aria-pressed", String(playing));
    button.setAttribute("aria-label", (playing ? copy.stop : copy.play) + ": " + card.dataset.title);
  }

  audio.addEventListener("play", () => {
    active?.classList.add("is-playing");
    if (active) updatePlayButton(active, true);
  });
  for (const event of ["pause", "ended"]) {
    audio.addEventListener(event, () => {
      active?.classList.remove("is-playing");
      if (active) updatePlayButton(active, false);
    });
  }
  audio.addEventListener("error", () => {
    if (!active) return;
    active.classList.remove("is-playing");
    updatePlayButton(active, false);
    active.querySelector(".player__label").textContent = copy.noPreview;
  });
  audio.addEventListener("timeupdate", () => {
    if (active && audio.duration) {
      active.querySelector(".progress").style.setProperty("--progress", (audio.currentTime / audio.duration) * 100 + "%");
    }
  });

  const queue = [];
  let running = false;
  async function drain() {
    if (running) return;
    running = true;
    while (queue.length) await queue.shift()();
    running = false;
  }

  function renderTrack(track, observer) {
    const card = node("article", "track-card");
    card.dataset.title = track.title;
    const player = node("div", "player");
    const cover = node("div", "cover");
    cover.append(node("span", "cover__fallback", "♪"));
    const play = node("button", "play-button");
    play.type = "button";
    play.disabled = true;
    play.setAttribute("aria-label", copy.play + ": " + track.title);
    play.setAttribute("aria-pressed", "false");
    cover.append(play);
    const meta = node("div", "player__meta");
    const years = track.first_year === track.last_year ? track.first_year : track.first_year + "–" + track.last_year;
    const title = node("h3");
    const link = node("a", "track-title-link", track.title);
    link.href = "/track?id=" + encodeURIComponent(track.track_id) + "&lang=" + encodeURIComponent(page.dataset.locale);
    title.append(link);
    meta.append(
      title,
      node("small", "muted", message(copy.artistEntries, track.entries) + (track.entries ? " · " + years : "")),
    );
    const progress = node("div", "progress");
    progress.setAttribute("aria-hidden", "true");
    progress.append(node("span"));
    const status = node("small", "player__label muted", copy.loading);
    status.setAttribute("role", "status");
    meta.append(progress, status);
    player.append(cover, meta);
    card.append(player);

    const buildHistory = (track) => {
      if (!track.appearances?.length) return null;
      const history = node("section", "artist-track-history");
      history.setAttribute("aria-label", track.title + " · " + copy.chartJourney);
      const heading = node("div", "track-history__head");
      const field = node("div", "artist-chart-field");
      const labelRow = node("div", "artist-chart-label");
      const label = node("label", "", copy.chart);
      const select = node("select");
      select.id = "artist-history-" + track.track_id;
      label.htmlFor = select.id;
      const help = node("span", "chart-help");
      const helpButton = node("button", "chart-help__button");
      helpButton.type = "button";
      helpButton.setAttribute("aria-label", copy.chartHelpLabel + ": " + track.title);
      const icon = node("span", "", "i");
      icon.setAttribute("aria-hidden", "true");
      helpButton.append(icon);
      const tooltip = node("span", "chart-help__text", copy.artistChartHelp);
      tooltip.id = select.id + "-help";
      tooltip.setAttribute("role", "tooltip");
      tooltip.hidden = true;
      helpButton.setAttribute("aria-describedby", tooltip.id);
      const showHelp = () => { tooltip.hidden = false; };
      const hideHelp = () => { tooltip.hidden = true; };
      help.addEventListener("mouseenter", showHelp);
      help.addEventListener("mouseleave", () => {
        if (document.activeElement !== helpButton) hideHelp();
      });
      helpButton.addEventListener("focus", showHelp);
      helpButton.addEventListener("blur", () => {
        if (!help.matches(":hover")) hideHelp();
      });
      helpButton.addEventListener("click", showHelp);
      help.addEventListener("keydown", (event) => {
        if (event.key !== "Escape") return;
        hideHelp();
        event.stopPropagation();
      });
      help.append(helpButton, tooltip);
      labelRow.append(label, help);
      field.append(labelRow, select);
      heading.append(node("h4", "", copy.chartJourney), field);
      const plot = node("div");
      history.append(heading, plot);
      window.HitRadarChartHistory(select, plot, track.appearances, {
        ...copy, chartJourneyDescription: copy.artistChartHelp,
      }, select.id, 360);
      return history;
    };

    const links = node("div", "artist-track__links");
    const term = encodeURIComponent(track.artist + " " + track.title);
    links.append(
      externalLink("https://open.spotify.com/search/" + term, "Spotify"),
      externalLink("https://music.youtube.com/search?q=" + term, "YouTube Music"),
      externalLink("https://music.apple.com/search?term=" + term, "Apple Music"),
    );
    card.append(links);
    const subtitle = meta.querySelector("small");
    let history = null;
    card.update = (current) => {
      const range = current.first_year === current.last_year ? current.first_year : current.first_year + "–" + current.last_year;
      subtitle.textContent = message(copy.artistEntries, current.entries) + (current.entries ? " · " + range : "");
      history?.remove();
      history = buildHistory(current);
      if (history) card.insertBefore(history, links);
    };
    card.update(track);

    let preview = null;
    play.addEventListener("click", async () => {
      if (!preview) return;
      if (active === card && !audio.paused) {
        audio.pause();
        return;
      }
      if (active !== card || audio.src !== preview) {
        setActive(card);
        audio.src = preview;
      }
      try {
        await audio.play();
      } catch (error) {
        console.warn("Track preview could not play", error);
        status.textContent = copy.noPreview;
      }
    });

    card.load = () => queue.push(async () => {
      try {
        const listen = await json("/api/tracks/" + track.track_id + "/listen");
        if (listen.cover) {
          const picture = image(listen.cover, "cover__image");
          picture.addEventListener("error", () => picture.remove(), { once: true });
          cover.prepend(picture);
        }
        if (listen.preview) {
          preview = listen.preview;
          play.disabled = false;
          status.textContent = copy.nowPlaying;
        } else {
          card.classList.add("is-empty");
          play.title = copy.noPreview;
          status.textContent = copy.noPreview;
        }
      } catch (error) {
        console.warn("Track preview lookup failed", error);
        card.classList.add("is-empty");
        play.title = copy.noPreview;
        status.textContent = copy.noPreview;
      }
    });
    observer.observe(card);
    return card;
  }

  const observer = new IntersectionObserver((items) => {
    for (const item of items) {
      if (!item.isIntersecting) continue;
      observer.unobserve(item.target);
      item.target.load();
    }
    drain();
  }, { rootMargin: "200px" });

  const query = "?name=" + encodeURIComponent(name);
  const cards = new Map();
  const form = el("artist-filter");
  const controls = { chart: el("artist-filter-chart"), from: el("artist-filter-from"), to: el("artist-filter-to") };
  let allTracks = [];

  function option(value, label) {
    const item = node("option", "", label);
    item.value = value;
    return item;
  }

  // The selection is applied on the appearances the server already returned, so changing it is instant.
  function select(tracks, { chart, from, to }) {
    const active = Boolean(chart || from || to);
    return tracks.map((track) => {
      const appearances = track.appearances.filter((place) =>
        (!chart || place.chart === chart) && (!from || place.year >= from) && (!to || place.year <= to));
      const years = appearances.map((place) => place.year);
      return {
        ...track,
        appearances,
        entries: appearances.length,
        first_year: Math.min(...years),
        last_year: Math.max(...years),
        best: appearances.length ? Math.min(...appearances.map((place) => place.position)) : null,
      };
    }).filter((track) => track.entries || !active)
      .sort((a, b) => b.entries - a.entries || a.title.localeCompare(b.title));
  }

  function renderOverview(tracks) {
    const charts = new Map();
    for (const track of tracks) {
      for (const place of track.appearances) {
        const row = charts.get(place.chart) || { chart: place.chart, tracks: new Set(), entries: 0, best: Infinity, first: Infinity, last: -Infinity };
        row.tracks.add(track.track_id);
        row.entries += 1;
        row.best = Math.min(row.best, place.position);
        row.first = Math.min(row.first, place.year);
        row.last = Math.max(row.last, place.year);
        charts.set(place.chart, row);
      }
    }
    const rows = [...charts.values()].sort((a, b) => b.entries - a.entries || a.chart.localeCompare(b.chart)).map((row) => {
      const line = node("tr");
      const first = node("th");
      first.scope = "row";
      const pick = node("button", "link-button", row.chart);
      pick.type = "button";
      pick.addEventListener("click", () => {
        controls.chart.value = row.chart;
        apply();
      });
      first.append(pick);
      line.append(
        first,
        node("td", "", String(row.tracks.size)),
        node("td", "", String(row.entries)),
        node("td", "artist-places__position", "#" + row.best),
        node("td", "", row.first === row.last ? String(row.first) : row.first + "–" + row.last),
      );
      return line;
    });
    el("artist-overview-rows").replaceChildren(...rows);
    el("artist-overview").hidden = !rows.length;
  }

  function apply() {
    const from = Number(controls.from.value) || 0;
    const to = Number(controls.to.value) || 0;
    if (from && to && from > to) {
      // Keep the range valid by moving whichever bound was not just changed.
      if (document.activeElement === controls.to) controls.from.value = String(to);
      else controls.to.value = String(from);
    }
    const choice = {
      chart: controls.chart.value,
      from: Number(controls.from.value) || 0,
      to: Number(controls.to.value) || 0,
    };
    const params = new URLSearchParams(location.search);
    for (const [key, value] of Object.entries(choice)) {
      if (value) params.set(key, String(value));
      else params.delete(key);
    }
    history.replaceState(history.state, "", location.pathname + "?" + params.toString() + location.hash);
    const shown = select(allTracks, choice);
    renderSummary(shown);
    renderOverview(shown);
    const ids = new Set(shown.map((track) => track.track_id));
    if (active && !ids.has(Number(active.dataset.id))) audio.pause();
    el("artist-tracks").replaceChildren(...(shown.length
      ? shown.map((track) => {
        const card = cards.get(track.track_id);
        card.update(track);
        return card;
      })
      : [node("p", "muted", copy.artistNoMatch)]));
  }

  function setupFilter() {
    const places = allTracks.flatMap((track) => track.appearances);
    if (!places.length) return;
    const params = new URLSearchParams(location.search);
    const charts = [...new Set(places.map((place) => place.chart))].sort((a, b) => a.localeCompare(b));
    const years = [...new Set(places.map((place) => place.year))].sort((a, b) => a - b);
    controls.chart.replaceChildren(option("", copy.artistAllCharts), ...charts.map((chart) => option(chart, chart)));
    for (const key of ["from", "to"]) {
      controls[key].replaceChildren(option("", "–"), ...years.map((year) => option(String(year), String(year))));
    }
    if (charts.includes(params.get("chart"))) controls.chart.value = params.get("chart");
    for (const key of ["from", "to"]) {
      if (years.includes(Number(params.get(key)))) controls[key].value = params.get(key);
    }
    form.hidden = false;
    form.addEventListener("change", apply);
    form.addEventListener("reset", () => setTimeout(apply));
  }

  json("/api/artists/tracks" + query)
    .then((tracks) => {
      allTracks = tracks;
      for (const track of tracks) cards.set(track.track_id, renderTrack(track, observer));
      for (const [id, card] of cards) card.dataset.id = String(id);
      setupFilter();
      apply();
      if (!tracks.length) el("artist-tracks").replaceChildren(node("p", "muted", copy.empty));
    })
    .catch(() => el("artist-tracks").replaceChildren(node("p", "muted", copy.failure)))
    .finally(() => el("artist-tracks").setAttribute("aria-busy", "false"));
  json("/api/artists/info" + query)
    .then((info) => renderInfo(el("artist-info"), info))
    .catch(() => renderInfo(el("artist-info"), { status: "unavailable" }));
  json("/api/artists/image" + query)
    .then((data) => {
      if (!data.image) return;
      const photo = el("artist-photo");
      const picture = image(data.image, "artist-photo__image");
      picture.loading = "eager";
      picture.addEventListener("load", () => {
        photo.hidden = false;
        el("artist-art").classList.add("has-photo");
      }, { once: true });
      picture.addEventListener("error", () => console.warn("Artist image could not load"), { once: true });
      photo.replaceChildren(picture);
    })
    .catch((error) => console.warn("Artist image lookup failed", error));
})();
