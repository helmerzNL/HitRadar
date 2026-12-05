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
    if (!appearances.length) return;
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

    if (track.appearances?.length) {
      const history = node("section", "artist-track-history");
      history.setAttribute("aria-label", track.title + " · " + copy.chartJourney);
      const heading = node("div", "track-history__head");
      const label = node("label", "", copy.chart);
      const select = node("select");
      select.id = "artist-history-" + track.track_id;
      label.htmlFor = select.id;
      label.append(select);
      heading.append(node("h4", "", copy.chartJourney), label);
      const plot = node("div");
      history.append(heading, node("p", "muted", copy.chartJourneyHelp), plot);
      window.HitRadarChartHistory(select, plot, track.appearances, copy, select.id, 360);
      card.append(history);

      const wrap = node("div", "table-wrap");
      wrap.tabIndex = 0;
      wrap.setAttribute("role", "region");
      wrap.setAttribute("aria-label", track.title + " · " + copy.allAppearances);
      const table = node("table", "artist-places");
      table.append(node("caption", "", copy.allAppearances + " · " + track.title));
      const head = table.createTHead().insertRow();
      const dated = track.appearances.some((place) => place.chart_date);
      for (const label of [copy.chart, copy.year, copy.week, ...(dated ? [copy.chartDate] : []), copy.position]) {
        const cell = node("th", "", label);
        cell.scope = "col";
        head.append(cell);
      }
      const body = table.createTBody();
      body.id = "artist-places-" + track.track_id;
      const controls = node("div", "artist-places-controls");
      const count = node("p", "muted");
      count.setAttribute("role", "status");
      const more = node("button", "secondary", copy.more);
      more.type = "button";
      more.setAttribute("aria-label", copy.more + " · " + track.title);
      more.setAttribute("aria-controls", body.id);
      more.hidden = track.appearances.length <= 10;
      let shown = 0;
      function showMore() {
        for (const place of track.appearances.slice(shown, shown + 10)) {
          const row = body.insertRow();
          row.append(
            node("td", "", place.chart),
            node("td", "", String(place.year)),
            node("td", "", place.week ? String(place.week) : "–"),
            ...(dated ? [node("td", "", place.chart_date || "–")] : []),
            node("td", "artist-places__position", "#" + place.position),
          );
        }
        shown = body.rows.length;
        count.textContent = copy.entriesShown.replace("{shown}", String(shown)).replace("{total}", String(track.appearances.length));
        more.disabled = shown === track.appearances.length;
      }
      more.addEventListener("click", showMore);
      showMore();
      controls.append(count, more);
      wrap.append(table);
      card.append(wrap, controls);
    }

    const links = node("div", "artist-track__links");
    const term = encodeURIComponent(track.artist + " " + track.title);
    links.append(
      externalLink("https://open.spotify.com/search/" + term, "Spotify"),
      externalLink("https://music.youtube.com/search?q=" + term, "YouTube Music"),
      externalLink("https://music.apple.com/search?term=" + term, "Apple Music"),
    );
    card.append(links);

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
  json("/api/artists/tracks" + query)
    .then((tracks) => {
      renderSummary(tracks);
      el("artist-tracks").replaceChildren(...(tracks.length
        ? tracks.map((track) => renderTrack(track, observer))
        : [node("p", "muted", copy.empty)]));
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
