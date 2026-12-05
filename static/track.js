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
    for (const label of headers) head.append(node("th", "", label));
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
    ]) {
      const stat = node("div", "artist-stat");
      stat.append(node("strong", "", String(value)), node("small", "muted", label));
      wrap.append(stat);
    }
    el("track-summary").replaceChildren(wrap);
  }

  json("/api/tracks/" + id + "/stats")
    .then((stats) => {
      summary(stats);
      el("track-charts").replaceChildren(
        table(
          [copy.chart, copy.statEditions, copy.best, copy.average, copy.year],
          stats.charts.map((row) => [row.chart, row.editions, "#" + row.best, row.average, years(row.first_year, row.last_year)]),
        ),
      );
      el("track-appearances").replaceChildren(
        table(
          [copy.chart, copy.year, copy.week, copy.position],
          stats.appearances.map((row) => [row.chart, row.year, row.week || "–", "#" + row.position]),
        ),
      );
    })
    .catch(() => el("track-charts").replaceChildren(node("p", "muted", copy.artistUnavailable)));

  json("/api/tracks/" + id + "/listen")
    .then((listen) => {
      if (listen.cover) {
        const picture = node("img", "cover__image");
        picture.src = listen.cover;
        picture.alt = "";
        picture.referrerPolicy = "no-referrer";
        el("track-cover").prepend(picture);
        el("track-cover").querySelector(".cover__fallback")?.remove();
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
        return;
      }
      play.disabled = false;
      play.addEventListener("click", () => {
        if (!audio.paused) return audio.pause();
        if (!audio.src) audio.src = listen.preview;
        audio.play().catch(() => page.classList.add("is-empty"));
      });
    })
    .catch(() => page.classList.add("is-empty"));

  audio.addEventListener("play", () => page.classList.add("is-playing"));
  for (const event of ["pause", "ended"]) audio.addEventListener(event, () => page.classList.remove("is-playing"));
  audio.addEventListener("timeupdate", () => {
    if (audio.duration) el("track-progress").style.setProperty("--progress", (audio.currentTime / audio.duration) * 100 + "%");
  });
})();
