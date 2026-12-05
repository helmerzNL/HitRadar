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
    const stats = node("div", "artist-stats");
    for (const [label, value] of [
      [copy.statTracks, tracks.length],
      [copy.statEntries, entries],
      [copy.best, Number.isFinite(best) ? "#" + best : "–"],
    ]) {
      const stat = node("div", "artist-stat");
      stat.append(node("strong", "", String(value)), node("small", "muted", label));
      stats.append(stat);
    }
    el("artist-summary").replaceChildren(stats);
  }

  function setActive(card) {
    if (active && active !== card) {
      active.classList.remove("is-playing");
      active.querySelector(".progress").style.setProperty("--progress", "0%");
    }
    active = card;
  }

  audio.addEventListener("play", () => active?.classList.add("is-playing"));
  for (const event of ["pause", "ended"]) {
    audio.addEventListener(event, () => active?.classList.remove("is-playing"));
  }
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
    const player = node("div", "player");
    const cover = node("div", "cover");
    cover.append(node("span", "cover__fallback", "♪"));
    const play = node("button", "play-button");
    play.type = "button";
    play.disabled = true;
    play.setAttribute("aria-label", copy.play + ": " + track.title);
    cover.append(play);
    const meta = node("div", "player__meta");
    const years = track.first_year === track.last_year ? track.first_year : track.first_year + "–" + track.last_year;
    meta.append(
      node("h3", "", track.title),
      node("small", "muted", message(copy.artistEntries, track.entries) + (track.entries ? " · " + years : "")),
    );
    const progress = node("div", "progress");
    progress.append(node("span"));
    meta.append(progress, node("small", "player__label muted", copy.nowPlaying));
    player.append(cover, meta);
    card.append(player);

    if (track.appearances?.length) {
      const wrap = node("div", "table-wrap");
      const table = node("table", "artist-places");
      const head = node("tr");
      for (const label of [copy.chart, copy.year, copy.week, copy.position]) head.append(node("th", "", label));
      table.append(head);
      for (const place of track.appearances) {
        const row = node("tr");
        row.append(
          node("td", "", place.chart),
          node("td", "", String(place.year)),
          node("td", "", place.week ? String(place.week) : "–"),
          node("td", "artist-places__position", "#" + place.position),
        );
        table.append(row);
      }
      wrap.append(table);
      card.append(wrap);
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
      } catch {
        card.classList.add("is-empty");
      }
    });

    card.load = () => queue.push(async () => {
      try {
        const listen = await json("/api/tracks/" + track.track_id + "/listen");
        if (listen.cover) {
          cover.querySelector(".cover__fallback")?.remove();
          cover.prepend(image(listen.cover, "cover__image"));
        }
        if (listen.preview) {
          preview = listen.preview;
          play.disabled = false;
        } else {
          card.classList.add("is-empty");
          play.title = copy.noPreview;
        }
      } catch {
        card.classList.add("is-empty");
        play.title = copy.noPreview;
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
      el("artist-tracks").replaceChildren(...tracks.map((track) => renderTrack(track, observer)));
    })
    .catch(() => el("artist-tracks").replaceChildren(node("p", "muted", copy.artistUnavailable)));
  json("/api/artists/info" + query)
    .then((info) => renderInfo(el("artist-info"), info))
    .catch(() => renderInfo(el("artist-info"), { status: "unavailable" }));
  json("/api/artists/image" + query)
    .then((data) => {
      if (!data.image) return;
      const photo = el("artist-photo");
      photo.replaceChildren(image(data.image, "artist-photo__image"));
    })
    .catch(() => {});
})();
