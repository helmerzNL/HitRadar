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
      for (const [label, numeric] of [[copy.title], [copy.artist], [copy.chart], [copy.statEditions, true], [copy.best, true], [copy.year, true]]) {
        const cell = document.createElement("th");
        cell.scope = "col";
        cell.textContent = label;
        if (numeric) cell.className = "num";
        header.append(cell);
      }
      tbody = table.createTBody();
      target.append(table);
    }
    for (const entry of rows) {
      // Import previews carry one chart entry instead of library aggregates.
      const row = entry.charts ? entry : {
        ...entry,
        charts: [entry.chart],
        editions: 1,
        best: entry.position,
        first_year: entry.year,
        last_year: entry.year,
      };
      const tr = tbody.insertRow();
      const title = tr.insertCell();
      title.className = "track-title";
      const trackLink = document.createElement(row.track_id ? "a" : "span");
      trackLink.className = "artist-link";
      if (row.track_id) trackLink.href = "/track?id=" + row.track_id;
      trackLink.textContent = row.title;
      title.append(trackLink);
      const artistCell = tr.insertCell();
      const artistButton = document.createElement("a");
      artistButton.className = "artist-link";
      artistButton.href = "/artist?name=" + encodeURIComponent(row.artist);
      artistButton.textContent = row.artist;
      artistButton.title = copy.artistOpen;
      artistCell.append(artistButton);
      tr.insertCell().textContent = row.charts.join(", ");
      const editionsCell = tr.insertCell();
      editionsCell.className = "num";
      editionsCell.textContent = row.editions;
      const best = tr.insertCell();
      best.className = "num";
      const badge = document.createElement("span");
      badge.className = "pos";
      badge.textContent = row.best;
      best.append(badge);
      const years = tr.insertCell();
      years.className = "num";
      years.textContent = row.first_year === row.last_year ? row.first_year : row.first_year + "–" + row.last_year;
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
    if (!search) return;
    const show = editions.some((row) => row.week && (!chart.value || row.chart_id === chart.value));
    for (const label of search.querySelectorAll(".week-filter")) {
      label.hidden = !show;
      const input = label.querySelector("input");
      input.disabled = !show;
      if (!show) input.value = "";
    }
  }

  async function loadSummary() {
    if (!el("chart-stats")) return;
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
    const selected = chart?.value;
    editions = await json("/api/charts");
    const options = new Map(editions.map((row) => [row.chart_id, row.name]));
    if (chart) {
      chart.replaceChildren(chart.options[0], ...Array.from(options, ([id, name]) => new Option(name, id)));
      if (options.has(selected)) chart.value = selected;
    }
    el("chart-names")?.replaceChildren(...Array.from(options.values(), (name) => new Option(name)));
    updateWeekFilter();
    if (search) await loadRows();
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
            await loadEditions().catch((error) => { result.textContent = error.message; });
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
  search?.addEventListener("input", (event) => {
    if (event.target === chart) updateWeekFilter();
    ++revision;
    clearTimeout(timer);
    more.hidden = true;
    timer = setTimeout(loadRows, 180);
  });
  search?.addEventListener("submit", (event) => {
    event.preventDefault();
    clearTimeout(timer);
    loadRows();
  });
  more?.addEventListener("click", () => loadRows(true));
  loadEditions().catch((error) => { if (status) status.textContent = error.message; });
})();
