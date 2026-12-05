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
  const imports = new Map();
  const saveAll = el("chart-save-all");
  const sourceForm = el("chart-source-form");
  let sourceReady = false;

  function updateSourceRange(changed) {
    if (!sourceReady || sourceForm.dataset.busy) return;
    const fields = sourceForm.elements;
    const from = Number(fields.year_from.value);
    let adjusted = false;
    if (from > Number(fields.year_to.value)) {
      fields.year_to.value = fields.year_from.value;
      adjusted = true;
    }
    for (const option of fields.year_to.options) option.disabled = Number(option.value) < from;
    if (fields.source.value === "top40") {
      const start = Number(fields.week_from.value);
      const end = Number(fields.week_to.value);
      if (Number.isInteger(start) && Number.isInteger(end) && start >= 1 && start <= 53 && end >= 1 && end <= 53 && start > end) {
        if (changed === fields.week_to) fields.week_from.value = end;
        else fields.week_to.value = start;
        adjusted = true;
      }
    }
    if (changed) {
      el("chart-source-status").textContent = "";
      el("chart-range-notice").textContent = adjusted ? copy.sourceRangeAdjusted : "";
    }
    const valid = sourceForm.checkValidity();
    const weeks = fields.source.value === "top40" ? Number(fields.week_to.value) - Number(fields.week_from.value) + 1 : 1;
    const total = (Number(fields.year_to.value) - from + 1) * weeks;
    const full = valid && total + queue.children.length > 60;
    el("chart-range-summary").textContent = !valid ? copy.sourceRangeError : message(copy.sourceSelection, total) + (full ? " " + copy.sourceBatchFull : "");
    sourceForm.querySelector("button[type=submit]").disabled = !valid || full;
  }

  function updateSaveAll() {
    if (saveAll) saveAll.hidden = !Array.from(imports.keys()).some((form) => !form.querySelector(".chart-save").hidden);
  }

  function showPreview(target, rows) {
    const table = document.createElement("table");
    const head = table.createTHead().insertRow();
    for (const name of ["position", "artist", "title", "chart", "year", "week"]) {
      const cell = document.createElement("th");
      cell.scope = "col";
      cell.textContent = copy[name];
      head.append(cell);
    }
    const body = table.createTBody();
    for (const row of rows) {
      const tr = body.insertRow();
      for (const name of ["position", "artist", "title", "chart", "year", "week"]) {
        tr.insertCell().textContent = name === "week" && !row[name] ? "—" : row[name];
      }
    }
    target.replaceChildren(table);
  }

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

  function addFiles(files, source = null, placeholder = null) {
    el("chart-queue-status").textContent = "";
    for (const file of files) {
      if (!placeholder && (queue.children.length >= 60 || (!source && queue.querySelectorAll(".chart-file:not([data-source])").length >= 20))) {
        el("chart-queue-status").textContent = source ? copy.sourceBatchFull : copy.queueFull;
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
      if (source) {
        form.dataset.source = "true";
        for (const name of ["chart", "year", "week"]) {
          form.elements[name].value = source[name] || "";
          form.elements[name].readOnly = true;
        }
        const link = document.createElement("a");
        link.textContent = copy.source;
        link.href = source.url;
        link.target = "_blank";
        link.rel = "noopener noreferrer";
        heading.append(" · ", link);
        showPreview(preview, source.rows.map((row) => ({ ...row, chart: source.chart, year: source.year, week: source.week })));
        result.textContent = message(copy.count, source.count);
        save.hidden = false;
      }
      form.addEventListener("input", () => {
        save.hidden = true;
        preview.replaceChildren();
        result.textContent = "";
        updateSaveAll();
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
            showPreview(preview, data.rows);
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
          updateSaveAll();
        }
      }
      imports.set(form, send);
      form.addEventListener("submit", (event) => { event.preventDefault(); send("preview"); });
      save.addEventListener("click", () => send("save"));
      form.querySelector(".chart-remove").addEventListener("click", () => {
        imports.delete(form);
        form.remove();
        updateSaveAll();
        updateSourceRange();
      });
      if (placeholder) placeholder.replaceWith(form);
      else queue.append(form);
      updateSaveAll();
      updateSourceRange();
    }
  }

  saveAll?.addEventListener("click", async () => {
    saveAll.disabled = true;
    try {
      const ready = Array.from(imports).filter(([form]) => !form.querySelector(".chart-save").hidden);
      for (const [form, send] of ready) {
        if (form.isConnected && !form.querySelector(".chart-save").hidden) await send("save");
      }
    } finally {
      saveAll.disabled = false;
      updateSaveAll();
    }
  });

  async function loadSource() {
    if (!sourceForm) return;
    sourceReady = false;
    el("chart-range-summary").textContent = "";
    el("chart-range-notice").textContent = "";
    const result = el("chart-source-status");
    const controls = Array.from(sourceForm.querySelectorAll("input, select, button"));
    controls.forEach((input) => { input.disabled = true; });
    result.textContent = copy.loading;
    try {
      const source = sourceForm.elements.source.value;
      const data = await json(`/api/charts/sources/${source}`);
      for (const name of ["year_from", "year_to"]) {
        const select = sourceForm.elements[name];
        select.replaceChildren(...data.years.map((year) => new Option(year, year)));
        select.value = data.years.at(-1);
      }
      sourceForm.elements.week_from.value = data.latest_week || 1;
      sourceForm.elements.week_to.value = data.latest_week || 1;
      result.textContent = "";
      controls.forEach((input) => { input.disabled = false; });
      for (const label of sourceForm.querySelectorAll(".source-week")) {
        label.hidden = source !== "top40";
        label.querySelector("input").disabled = source !== "top40";
      }
      el("chart-week-help").hidden = source !== "top40";
      sourceReady = true;
      updateSourceRange();
    } catch (error) {
      result.textContent = error.message;
      sourceForm.elements.source.disabled = false;
    }
  }

  sourceForm?.elements.source.addEventListener("change", loadSource);
  sourceForm?.addEventListener("input", (event) => {
    if (event.target.name !== "source") updateSourceRange(event.target);
  });
  sourceForm?.addEventListener("submit", async (event) => {
    event.preventDefault();
    const fields = new FormData(sourceForm);
    const source = fields.get("source");
    const from = Number(fields.get("year_from"));
    const to = Number(fields.get("year_to"));
    const weekFrom = source === "top40" ? Number(fields.get("week_from")) : 0;
    const weekTo = source === "top40" ? Number(fields.get("week_to")) : 0;
    const result = el("chart-source-status");
    if (from > to || weekFrom > weekTo) {
      result.textContent = copy.sourceRangeError;
      return;
    }
    const total = (to - from + 1) * (weekTo - weekFrom + 1);
    if (total + queue.children.length > 60) {
      result.textContent = copy.sourceBatchFull;
      return;
    }
    const controls = Array.from(sourceForm.querySelectorAll("input, select, button")).filter((input) => !input.disabled);
    controls.forEach((input) => { input.disabled = true; });
    sourceForm.dataset.busy = "true";
    el("chart-files").disabled = true;
    let done = 0;
    let failed = 0;
    try {
      for (let year = from; year <= to; year++) {
        for (let week = weekFrom; week <= weekTo; week++) {
          result.textContent = message(copy.sourceProgress, ++done) + " / " + total;
          const pending = document.createElement("div");
          pending.className = "chart-file";
          pending.dataset.source = "true";
          const heading = document.createElement("h3");
          heading.textContent = (source === "top40" ? "Top 40" : "Top 2000") + " · " + year + (week ? " · " + copy.week + " " + week : "");
          const status = document.createElement("p");
          status.setAttribute("role", "status");
          status.textContent = copy.loading;
          pending.append(heading, status);
          queue.append(pending);
          try {
            const data = await json(`/api/charts/sources/${source}`, {
              method: "POST",
              body: new URLSearchParams({ year, week }),
            });
            const file = new File([data.content], `${data.chart}-${year}${week ? "-" + week : ""}.csv`, { type: "text/csv" });
            addFiles([file], data, pending);
          } catch (error) {
            failed++;
            status.textContent = error.message;
            const remove = document.createElement("button");
            remove.type = "button";
            remove.className = "secondary";
            remove.textContent = copy.remove;
            remove.addEventListener("click", () => { pending.remove(); updateSourceRange(); });
            pending.append(remove);
          }
        }
      }
      result.textContent = message(copy.sourceDone, total - failed) + (failed ? " " + message(copy.sourceFailed, failed) : "");
    } finally {
      controls.forEach((input) => { input.disabled = false; });
      delete sourceForm.dataset.busy;
      el("chart-files").disabled = false;
      updateSourceRange();
    }
  });

  const picker = el("chart-files");
  picker?.addEventListener("change", () => { addFiles(picker.files); picker.value = ""; });
  const drop = el("chart-drop");
  for (const name of ["dragover", "dragleave", "drop"]) {
    drop?.addEventListener(name, (event) => {
      event.preventDefault();
      if (sourceForm?.dataset.busy) return;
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
  loadSource();
})();
