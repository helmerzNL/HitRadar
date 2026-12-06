"use strict";

(() => {
  const el = (id) => document.getElementById(id);
  const copy = el("chart-copy").dataset;
  const page = el("track-page");
  const id = page.dataset.id;
  const audio = el("track-audio");
  const play = el("track-play");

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

  function table(headers, rows) {
    const element = node("table", "artist-places");
    const head = element.createTHead().insertRow();
    for (const label of headers) {
      const cell = node("th", "", label);
      cell.scope = "col";
      head.append(cell);
    }
    const body = element.createTBody();
    for (const values of rows) {
      const row = body.insertRow();
      values.forEach((value, index) => row.append(node("td", index === values.length - 1 ? "artist-places__position" : "", String(value))));
    }
    return element;
  }

  const years = (first, last) => (first === last ? String(first) : first + "–" + last);

  function summary(stats) {
    const wrap = node("div", "artist-stats");
    for (const [label, value] of [
      [copy.statEditions, stats.editions],
      [copy.statCharts, stats.charts.length],
      [copy.best, stats.best ? "#" + stats.best : "–"],
      [copy.firstAppearance, stats.first_year ?? "–"],
    ]) {
      const stat = node("div", "artist-stat");
      stat.append(node("strong", "", String(value)), node("small", "muted", label));
      wrap.append(stat);
    }
    el("track-summary").replaceChildren(wrap);
  }

  function history(appearances) {
    if (!appearances.length) return;
    window.HitRadarChartHistory(el("track-history-chart"), el("track-history-plot"), appearances, copy, "track-history");
    el("track-history").hidden = false;
  }

  json("/api/tracks/" + id + "/stats")
    .then((stats) => {
      summary(stats);
      history(stats.appearances);
      el("track-charts").replaceChildren(
        table(
          [copy.chart, copy.statEditions, copy.best, copy.average, copy.year],
          stats.charts.map((row) => [row.chart, row.editions, "#" + row.best, row.average, years(row.first_year, row.last_year)]),
        ),
      );
      const dated = stats.appearances.some((row) => row.chart_date);
      el("track-appearances").replaceChildren(
        table(
          [copy.chart, copy.year, copy.week, ...(dated ? [copy.chartDate] : []), copy.position],
          stats.appearances.map((row) => [
            row.chart, row.year, row.week || "–",
            ...(dated ? [row.chart_date || "–"] : []),
            "#" + row.position,
          ]),
        ),
      );
    })
    .catch(() => {
      el("track-charts").replaceChildren(node("p", "muted", copy.failure));
      el("track-appearances").replaceChildren(node("p", "muted", copy.failure));
    });

  json("/api/tracks/" + id + "/listen")
    .then((listen) => {
      if (listen.cover) {
        const picture = node("img", "cover__image");
        picture.src = listen.cover;
        picture.alt = "";
        picture.referrerPolicy = "no-referrer";
        picture.addEventListener("error", () => picture.remove(), { once: true });
        el("track-cover").prepend(picture);
      }
      const links = el("track-links");
      for (const [label, url] of [["Spotify", listen.spotify], ["YouTube Music", listen.youtube_music], ["Apple Music", listen.apple_music]]) {
        if (!url) continue;
        const link = node("a", "", label);
        link.href = url;
        link.target = "_blank";
        link.rel = "noopener noreferrer";
        links.append(link);
      }
      if (!listen.preview) {
        page.classList.add("is-empty");
        play.title = copy.noPreview;
        el("track-preview-status").textContent = copy.noPreview;
        return;
      }
      play.disabled = false;
      el("track-preview-status").textContent = copy.nowPlaying;
      play.addEventListener("click", () => {
        if (!audio.paused) return audio.pause();
        if (!audio.src) audio.src = listen.preview;
        audio.play().catch((error) => {
          console.warn("Track preview could not play", error);
          el("track-preview-status").textContent = copy.noPreview;
        });
      });
    })
    .catch(() => {
      page.classList.add("is-empty");
      el("track-preview-status").textContent = copy.noPreview;
    });

  function playback(playing) {
    page.classList.toggle("is-playing", playing);
    play.setAttribute("aria-pressed", String(playing));
    play.setAttribute("aria-label", playing ? copy.stop : copy.play);
  }
  audio.addEventListener("play", () => playback(true));
  for (const event of ["pause", "ended"]) audio.addEventListener(event, () => playback(false));
  audio.addEventListener("error", () => {
    playback(false);
    el("track-preview-status").textContent = copy.noPreview;
  });
  audio.addEventListener("timeupdate", () => {
    if (audio.duration) el("track-progress").style.setProperty("--progress", (audio.currentTime / audio.duration) * 100 + "%");
  });
})();
