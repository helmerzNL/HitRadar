"use strict";

(() => {
  const el = (id) => document.getElementById(id);
  const copy = el("chart-copy").dataset;
  const queue = el("chart-queue");
  const search = el("chart-search-form");
  const chart = el("chart-filter");
  const entries = el("chart-entries");
  const status = el("chart-library-status");
  const more = el("chart-next");
  let cursor = null;
  let revision = 0;
  let editions = [];
  let timer;

  const message = (template, n) => template.replace("{n}", String(n));
  async function json(url, options) {
    const response = await fetch(url, { cache: "no-store", ...options });
    if (response.status === 401) location.reload();
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
      const code = response.status === 413 ? "size" : data.error === "edition" ? "edition_error" : data.error;
      const label = code?.replace(/_([a-z])/g, (_, c) => c.toUpperCase());
      throw new Error(copy[label] ? message(copy[label], data.row) : copy.failure);
    }
    return data;
  }

  function showRows(target, rows, append = false) {
    if (!append) target.replaceChildren();
    if (!rows.length) return;
    let tbody = target.querySelector("tbody");
    if (!tbody) {
      const table = document.createElement("table");
      const header = table.createTHead().insertRow();
      for (const [label, numeric] of [[copy.position, true], [copy.title], [copy.artist], [copy.chart], [copy.year, true], [copy.week, true]]) {
        const cell = document.createElement("th");
        cell.scope = "col";
        cell.textContent = label;
        if (numeric) cell.className = "num";
        header.append(cell);
      }
      tbody = table.createTBody();
      target.append(table);
    }
    for (const row of rows) {
      const tr = tbody.insertRow();
      const position = tr.insertCell();
      position.className = "num";
      const badge = document.createElement("span");
      badge.className = "pos";
      badge.textContent = row.position;
      position.append(badge);
      tr.insertCell().textContent = row.title;
      tr.cells[1].className = "track-title";
      const artistCell = tr.insertCell();
      const artistButton = document.createElement("button");
      artistButton.type = "button";
      artistButton.className = "artist-link";
      artistButton.textContent = row.artist;
      artistButton.title = copy.artistOpen;
      artistButton.addEventListener("click", () => openArtist(row.artist));
      artistCell.append(artistButton);
      tr.insertCell().textContent = row.chart;
      for (const value of [row.year, row.week || "—"]) {
        const cell = tr.insertCell();
        cell.className = "num";
        cell.textContent = value;
      }
    }
  }

  async function loadRows(append = false) {
    const current = ++revision;
    status.textContent = "";
    more.hidden = true;
    if (!append) entries.replaceChildren();
    if (!search.checkValidity()) return;
    try {
      const params = new URLSearchParams(new FormData(search));
      params.set("direction", params.has("descending") ? "desc" : "asc");
      params.delete("descending");
      params.set("offset", append ? cursor : 0);
      for (const [from, to] of [["year_from", "year_to"], ["week_from", "week_to"]]) {
        if (params.get(from) && params.get(to) && Number(params.get(from)) > Number(params.get(to))) {
          status.textContent = copy.editionError;
          return;
        }
      }
      const data = await json(`/api/charts/library?${params}`);
      if (current !== revision) return;
      cursor = data.next;
      showRows(entries, data.rows, append);
      if (!append && !data.rows.length) status.textContent = copy.noResults;
      more.hidden = cursor === null;
    } catch (error) {
      if (current === revision) status.textContent = error.message;
    }
  }

  function updateWeekFilter() {
    const show = editions.some((row) => row.week && (!chart.value || row.chart_id === chart.value));
    for (const label of search.querySelectorAll(".week-filter")) {
      label.hidden = !show;
      const input = label.querySelector("input");
      input.disabled = !show;
      if (!show) input.value = "";
    }
  }

  async function loadSummary() {
    const data = await json("/api/charts/summary");
    const stats = el("chart-stats");
    stats.replaceChildren(
      ...[[copy.statCharts, data.charts.length], [copy.statEditions, data.editions],
        [copy.statTracks, data.tracks], [copy.statEntries, data.entries]].map(([label, value]) => {
        const item = document.createElement("div");
        const number = document.createElement("strong");
        number.textContent = value.toLocaleString();
        const text = document.createElement("span");
        text.textContent = label;
        item.append(number, text);
        return item;
      }),
    );
    const details = el("chart-contents");
    details.hidden = !data.charts.length;
    const table = document.createElement("table");
    const head = table.createTHead().insertRow();
    for (const [label, numeric] of [[copy.chart], [copy.year, true], [copy.statEditions, true], [copy.statEntries, true]]) {
      const cell = document.createElement("th");
      cell.scope = "col";
      cell.textContent = label;
      if (numeric) cell.className = "num";
      head.append(cell);
    }
    const body = table.createTBody();
    for (const row of data.charts) {
      const tr = body.insertRow();
      const years = row.first_year === row.last_year ? row.first_year : row.first_year + "–" + row.last_year;
      tr.insertCell().textContent = row.name;
      for (const value of [years ?? "—", row.editions, row.entries]) {
        const cell = tr.insertCell();
        cell.className = "num";
        cell.textContent = typeof value === "number" ? value.toLocaleString() : value;
      }
    }
    el("chart-contents-table").replaceChildren(table);
  }

  async function loadEditions() {
    loadSummary().catch(() => {});
    const selected = chart.value;
    editions = await json("/api/charts");
    const options = new Map(editions.map((row) => [row.chart_id, row.name]));
    chart.replaceChildren(chart.options[0], ...Array.from(options, ([id, name]) => new Option(name, id)));
    if (options.has(selected)) chart.value = selected;
    el("chart-names")?.replaceChildren(...Array.from(options.values(), (name) => new Option(name)));
    updateWeekFilter();
    await loadRows();
  }

  function addFiles(files) {
    el("chart-queue-status").textContent = "";
    for (const file of files) {
      if (queue.children.length >= 20) {
        el("chart-queue-status").textContent = copy.queueFull;
        break;
      }
      const form = el("chart-file-template").content.firstElementChild.cloneNode(true);
      const heading = form.querySelector("h3");
      const result = form.querySelector(".chart-result");
      const preview = form.querySelector(".chart-preview");
      const save = form.querySelector(".chart-save");
      const editor = Array.from(form.querySelectorAll("input, button"));
      heading.textContent = file.name;
      form.elements.year.value = new Date().getFullYear();
      form.addEventListener("input", () => {
        save.hidden = true;
        preview.replaceChildren();
        result.textContent = "";
      });
      async function send(action) {
        const formData = new FormData(form);
        formData.set("file", file);
        editor.forEach((input) => { input.disabled = true; });
        save.hidden = true;
        result.textContent = "";
        try {
          const data = await json(`/api/charts/import/${action}`, { method: "POST", body: formData });
          if (action === "preview") {
            showRows(preview, data.rows);
            result.textContent = message(copy.count, data.count);
            save.hidden = false;
          } else {
            preview.replaceChildren();
            result.textContent = message(copy.saved, data.count);
            await loadEditions().catch((error) => { status.textContent = error.message; });
          }
        } catch (error) {
          preview.replaceChildren();
          result.textContent = error.message;
        } finally {
          editor.forEach((input) => { input.disabled = false; });
        }
      }
      form.addEventListener("submit", (event) => { event.preventDefault(); send("preview"); });
      save.addEventListener("click", () => send("save"));
      form.querySelector(".chart-remove").addEventListener("click", () => form.remove());
      queue.append(form);
    }
  }

  const artistDialog = el("artist-dialog");
  const audio = el("artist-audio");
  let artistRevision = 0;
  let activePlay = null;
  audio.addEventListener("play", () => { if (activePlay) activePlay.textContent = copy.stop; });
  for (const event of ["pause", "ended"]) {
    audio.addEventListener(event, () => { if (activePlay) activePlay.textContent = copy.play; });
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

  function renderArtistInfo(target, info) {
    target.replaceChildren();
    if (info.status !== "ok") {
      const key = { missing: "artistMissing", disabled: "artistDisabled" }[info.status] || "artistUnavailable";
      target.append(node("p", "muted", copy[key]));
      return;
    }
    const facts = node("dl", "facts");
    const active = [info.begin, info.end || (info.begin && !info.ended ? "…" : "")].filter(Boolean).join(" – ");
    for (const [label, value] of [
      [copy.artistType, [info.type, info.disambiguation].filter(Boolean).join(" · ")],
      [copy.artistCountry, info.country],
      [copy.artistActive, active],
      [copy.artistGenres, info.genres.join(", ")],
    ]) {
      if (!value) continue;
      facts.append(node("dt", "", label), node("dd", "", value));
    }
    target.append(facts);
    if (info.links.length) {
      const links = node("p", "links");
      links.append(node("strong", "", copy.artistLinks + ": "));
      for (const link of info.links) {
        links.append(externalLink(link.url, new URL(link.url).hostname.replace(/^www\./, "")), " ");
      }
      target.append(links);
    }
    const source = node("p", "muted");
    source.append(externalLink(info.url, copy.artistSource));
    target.append(source);
  }

  function renderTrack(track) {
    const li = node("li", "artist-track");
    const text = node("div", "artist-track__text");
    text.append(node("strong", "", track.title));
    const years = track.first_year === track.last_year ? track.first_year : track.first_year + "–" + track.last_year;
    text.append(node("small", "muted", message(copy.artistEntries, track.entries) + (track.entries ? " · " + years : "")));
    if (track.appearances?.length) {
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
      text.append(table);
    }
    const actions = node("div", "artist-track__actions");
    const play = node("button", "secondary", copy.play);
    play.type = "button";
    const links = node("span", "artist-track__links");
    let listen = null;
    play.addEventListener("click", async () => {
      if (!audio.paused && audio.dataset.track === track.track_id) {
        audio.pause();
        return;
      }
      play.disabled = true;
      try {
        listen = listen || (await json("/api/tracks/" + track.track_id + "/listen"));
        if (!listen.preview) {
          play.textContent = copy.noPreview;
          return;
        }
        audio.src = listen.preview;
        audio.dataset.track = track.track_id;
        if (activePlay && activePlay !== play) activePlay.textContent = copy.play;
        activePlay = play;
        await audio.play();
      } catch {
        play.textContent = copy.noPreview;
      } finally {
        play.disabled = false;
      }
    });
    const term = encodeURIComponent(track.artist + " " + track.title);
    links.append(
      externalLink("https://open.spotify.com/search/" + term, "Spotify"),
      externalLink("https://music.youtube.com/search?q=" + term, "YouTube Music"),
      externalLink("https://music.apple.com/search?term=" + term, "Apple Music"),
    );
    actions.append(play, links);
    li.append(text, actions);
    return li;
  }

  async function openArtist(name) {
    const current = ++artistRevision;
    el("artist-title").textContent = name;
    const info = el("artist-info");
    const list = el("artist-tracks");
    const summary = el("artist-summary");
    info.replaceChildren(node("p", "muted", copy.loading));
    list.replaceChildren();
    summary.replaceChildren();
    audio.pause();
    activePlay = null;
    audio.removeAttribute("src");
    delete audio.dataset.track;
    artistDialog.showModal();
    const query = "?name=" + encodeURIComponent(name);
    json("/api/artists/tracks" + query)
      .then((tracks) => {
        if (current !== artistRevision) return;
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
        list.replaceChildren(...tracks.map(renderTrack));
        summary.replaceChildren(stats);
      })
      .catch(() => {});
    json("/api/artists/info" + query)
      .then((data) => { if (current === artistRevision) renderArtistInfo(info, data); })
      .catch(() => { if (current === artistRevision) renderArtistInfo(info, { status: "unavailable" }); });
  }
  artistDialog.addEventListener("close", () => { ++artistRevision; audio.pause(); });

  const picker = el("chart-files");
  picker?.addEventListener("change", () => { addFiles(picker.files); picker.value = ""; });
  const drop = el("chart-drop");
  for (const name of ["dragover", "dragleave", "drop"]) {
    drop?.addEventListener(name, (event) => {
      event.preventDefault();
      drop.classList.toggle("is-over", name === "dragover");
      if (name === "drop") addFiles(event.dataTransfer.files);
    });
  }
  search.addEventListener("input", (event) => {
    if (event.target === chart) updateWeekFilter();
    ++revision;
    clearTimeout(timer);
    more.hidden = true;
    timer = setTimeout(loadRows, 180);
  });
  search.addEventListener("submit", (event) => {
    event.preventDefault();
    clearTimeout(timer);
    loadRows();
  });
  more.addEventListener("click", () => loadRows(true));
  loadEditions().catch((error) => { status.textContent = error.message; });
})();
