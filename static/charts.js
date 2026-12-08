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
  let initialFilters = true;
  let timer;
  let libraryRequest;
  const imports = new Map();
  const uploadFiles = new Map();
  const jobReviews = new Map();
  const jobOffsets = new Map();
  const jobSections = new Map();
  let remoteJob = null;
  let staging = false;
  let recovering = false;
  let jobsSignature = "";
  const saveAll = el("chart-save-all");
  const autoAll = el("chart-auto-all");
  const sourceForm = el("chart-source-form");
  let sourceReady = false;
  let sourceCatalog = null;
  let sourceSubmitting = false;
  let batchBusy = false;
  let stopRequested = false;
  let batch;
  const queuedCount = () => queue.querySelectorAll(".chart-file:not([data-state=saved])").length;

  function markCompleted(form) {
    form.dataset.state = "saved";
    const completed = el("chart-completed-list");
    completed.append(form);
    el("chart-completed").hidden = false;
    el("chart-completed-title").textContent = message(copy.batchSaved, completed.children.length);
  }

  function batchSummary() {
    return [[copy.batchSaved, batch.saved], [copy.batchSkipped, batch.skipped || 0], [copy.batchReview, batch.review],
      [copy.batchFailed, batch.failed], [copy.batchEntries, batch.entries]]
      .map(([text, n]) => message(text, n)).join(" · ");
  }

  function startBatch(total) {
    batchBusy = true;
    stopRequested = false;
    batch = { total, done: 0, saved: 0, review: 0, failed: 0, entries: 0 };
    const progress = el("chart-progress");
    progress.hidden = false;
    progress.setAttribute("aria-busy", "true");
    el("chart-progress-bar").max = total;
    el("chart-progress-bar").value = 0;
    el("chart-progress-count").textContent = `0 / ${total}`;
    el("chart-progress-summary").textContent = batchSummary();
    el("chart-progress-current").textContent = "";
    el("chart-batch-stop").hidden = false;
    el("chart-batch-stop").disabled = false;
    for (const input of el("chart-import").querySelectorAll("input, select, button")) {
      if (input.id !== "chart-batch-stop" && !input.hasAttribute("data-job-page")) input.disabled = true;
    }
    progress.scrollIntoView({ block: "start" });
  }

  function batchResult(data) {
    batch.done++;
    batch[data.state === "saved" ? "saved" : data.state === "review" ? "review" : "failed"]++;
    if (data.state === "saved") batch.entries += data.count;
    el("chart-progress-bar").value = batch.done;
    el("chart-progress-count").textContent = `${batch.done} / ${batch.total}`;
    el("chart-progress-summary").textContent = batchSummary();
  }

  async function finishBatch() {
    el("chart-progress").setAttribute("aria-busy", "false");
    el("chart-batch-stop").hidden = true;
    el("chart-progress-current").textContent = stopRequested && batch.done < batch.total ? copy.batchStopped : copy.batchDone;
    batchBusy = false;
    for (const input of el("chart-import").querySelectorAll("input, select, button")) {
      if (!input.hasAttribute("data-job-page")) input.disabled = false;
    }
    configureSourceFields();
    if (!sourceReady) {
      sourceForm.querySelectorAll("input, select, button").forEach((input) => { input.disabled = true; });
      sourceForm.elements.source.disabled = false;
    }
    delete sourceForm.dataset.busy;
    updateSaveAll();
    updateSourceRange();
    await loadEditions().catch((error) => { el("chart-queue-status").textContent = error.message; });
  }

  el("chart-batch-stop")?.addEventListener("click", async () => {
    if (remoteJob) {
      try {
        await json(`/api/charts/jobs/${remoteJob}/stop`, { method: "POST" });
      } catch (error) {
        el("chart-queue-status").textContent = error.message;
        return;
      }
    }
    stopRequested = true;
    el("chart-batch-stop").disabled = true;
    el("chart-progress-current").textContent = copy.batchStopping;
  });

  function updateSourceRange(changed) {
    if (!sourceReady || batchBusy) return;
    const fields = sourceForm.elements;
    if (fields.source.value === "billboard") {
      let adjusted = false;
      if (fields.date_from.value && fields.date_to.value && fields.date_from.value > fields.date_to.value) {
        if (changed === fields.date_to) fields.date_from.value = fields.date_to.value;
        else fields.date_to.value = fields.date_from.value;
        adjusted = true;
      }
      if (changed) {
        el("chart-source-status").textContent = "";
        el("chart-range-notice").textContent = adjusted ? copy.sourceRangeAdjusted : "";
      }
      const valid = sourceForm.checkValidity();
      const total = sourceCatalog.dates.filter((date) => date >= fields.date_from.value && date <= fields.date_to.value).length;
      el("chart-range-summary").textContent = !valid || !total ? copy.sourceDateError : message(copy.sourceSelection, total);
      sourceForm.querySelector("button[type=submit]").disabled = !valid || !total || sourceSubmitting;
      return;
    }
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
    const total = sourceCatalog.years.filter((year) => year >= from && year <= Number(fields.year_to.value))
      .reduce((n, year) => n + (fields.source.value === "top40" ?
        Math.max(0, Math.min(Number(fields.week_to.value), year === sourceCatalog.years.at(-1) ? sourceCatalog.latest_week : 53) -
          Number(fields.week_from.value) + 1) : 1), 0);
    el("chart-range-summary").textContent = !valid || !total ? copy.sourceRangeError : message(copy.sourceSelection, total);
    sourceForm.querySelector("button[type=submit]").disabled = !valid || !total || sourceSubmitting;
  }

  function updateSaveAll() {
    if (saveAll) saveAll.hidden = !Array.from(imports.keys()).some((form) => !form.querySelector(".chart-save").hidden);
    if (autoAll) autoAll.hidden = !Array.from(uploadFiles.keys()).some((form) => imports.has(form));
  }

  function showPreview(target, rows) {
    const table = document.createElement("table");
    const head = table.createTHead().insertRow();
    const columns = ["position", "artist", "title", "chart", "year", "week"];
    if (rows.some((row) => row.chart_date)) columns.push("chartDate");
    for (const name of columns) {
      const cell = document.createElement("th");
      cell.scope = "col";
      cell.textContent = copy[name];
      head.append(cell);
    }
    const body = table.createTBody();
    for (const row of rows) {
      const tr = body.insertRow();
      for (const name of columns) {
        tr.insertCell().textContent = name === "chartDate" ? row.chart_date || "—" :
          name === "week" && !row[name] ? "—" : row[name];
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
      artistCell.title = row.artist;
      for (const [index, artist] of row.artists.entries()) {
        if (index) artistCell.append(document.createTextNode(" / "));
        const artistButton = document.createElement("a");
        artistButton.className = "artist-link";
        artistButton.href = "/artist?name=" + encodeURIComponent(artist);
        artistButton.textContent = artist;
        artistButton.title = copy.artistOpen;
        artistCell.append(artistButton);
      }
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

  // The list keeps its search and filters in the address (and in this tab's session), so "Back" from a track or
  // artist page brings you to the same list instead of an empty one.
  function rememberList(params) {
    const state = new URLSearchParams();
    for (const name of ["q", "chart", "year_from", "year_to", "week_from", "week_to"]) {
      if (params.get(name)) state.set(name, params.get(name));
    }
    if (params.get("sort") && params.get("sort") !== "year") state.set("sort", params.get("sort"));
    if (params.get("direction") === "asc") state.set("direction", "asc");
    const language = new URLSearchParams(location.search).get("lang");
    if (language) state.set("lang", language);
    const address = location.pathname + (state.size ? `?${state}` : "");
    history.replaceState(history.state, "", address);
    try {
      sessionStorage.setItem("hitradar.list", address);
    } catch {
      // Storage can be unavailable; the address alone still works.
    }
  }

  async function loadRows(append = false) {
    const current = ++revision;
    libraryRequest?.abort();
    const controller = new AbortController();
    libraryRequest = controller;
    status.textContent = "";
    more.hidden = true;
    if (!search.checkValidity()) {
      entries.setAttribute("aria-busy", "false");
      return;
    }
    entries.setAttribute("aria-busy", "true");
    try {
      const params = new URLSearchParams(new FormData(search));
      params.set("direction", params.has("descending") ? "desc" : "asc");
      params.delete("descending");
      params.set("offset", append ? cursor : 0);
      if (!append) rememberList(params);
      for (const [from, to] of [["year_from", "year_to"], ["week_from", "week_to"]]) {
        if (params.get(from) && params.get(to) && Number(params.get(from)) > Number(params.get(to))) {
          status.textContent = copy.editionError;
          return;
        }
      }
      let data;
      try {
        data = await json(`/api/charts/library?${params}`, { signal: controller.signal });
      } catch (error) {
        // Returning from a track or artist page can hit the list while the connection is still waking up;
        // one quiet retry keeps the list from staying empty with a failure message.
        if (error.name === "AbortError" || error.message !== copy.failure) throw error;
        await new Promise((resolve) => setTimeout(resolve, 700));
        if (current !== revision) return;
        data = await json(`/api/charts/library?${params}`, { signal: controller.signal });
      }
      if (current !== revision) return;
      cursor = data.next;
      showRows(entries, data.rows, append);
      if (!append && !data.rows.length) status.textContent = copy.noResults;
      more.hidden = cursor === null;
    } catch (error) {
      if (current === revision && error.name !== "AbortError") status.textContent = error.message;
    } finally {
      if (current === revision) entries.setAttribute("aria-busy", "false");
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
      const requested = selected || new URLSearchParams(location.search).get("chart");
      if (options.has(requested)) chart.value = requested;
    }
    if (search && initialFilters) {
      const requested = new URLSearchParams(location.search);
      for (const [name, minimum, maximum] of [
        ["year_from", 1900, 9999], ["year_to", 1900, 9999],
        ["week_from", 1, 53], ["week_to", 1, 53],
      ]) {
        const value = requested.get(name);
        if (/^\d{1,4}$/.test(value || "") && Number(value) >= minimum && Number(value) <= maximum) {
          search.elements[name].value = value;
        }
      }
      const text = search.elements.q;
      if (text && requested.get("q")) text.value = requested.get("q").slice(0, 100);
      const sort = requested.get("sort");
      if (sort && search.elements.sort && Array.from(search.elements.sort.options).some((o) => o.value === sort)) {
        search.elements.sort.value = sort;
      }
      if (search.elements.descending) search.elements.descending.checked = requested.get("direction") !== "asc";
      initialFilters = false;
    }
    el("chart-names")?.replaceChildren(
      ...Array.from(new Set(editions.map((row) => row.import_name)), (name) => new Option(name)),
    );
    updateWeekFilter();
    if (search) await loadRows();
  }

  function addFiles(files, source = null, placeholder = null) {
    el("chart-queue-status").textContent = "";
    for (const file of files) {
      if (!placeholder && queuedCount() >= 60) {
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
      const filename = file.name.match(/^(.+?)[-_](\d{4})(?:[-_](?:week[-_]?)?(\d{1,2}))?\.(csv|xlsx?|pdf)$/i);
      form.elements.chart.value = filename ? filename[1].replace(/[_-]/g, " ") : el("chart-default-name").value;
      form.elements.year.value = filename ? filename[2] : el("chart-default-year").value;
      form.elements.week.value = filename?.[3] || "";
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
        if (source.reason) {
          const label = source.reason.replace(/_([a-z])/g, (_, c) => c.toUpperCase());
          result.textContent = copy[label] + " " + result.textContent;
        }
      }
      form.addEventListener("input", () => {
        save.hidden = true;
        preview.replaceChildren();
        result.textContent = "";
        delete form.dataset.state;
        updateSaveAll();
      });
      async function send(action) {
        const inputs = Array.from(form.querySelectorAll("input"));
        inputs.forEach((input) => { input.disabled = false; });
        const valid = form.checkValidity();
        inputs.forEach((input) => { input.disabled = batchBusy; });
        if (!valid) {
          result.textContent = copy.reviewMetadata;
          form.dataset.state = "review";
          return { state: "review" };
        }
        const formData = new FormData();
        for (const name of ["chart", "year", "week"]) formData.set(name, form.elements[name].value);
        formData.set("file", file);
        editor.forEach((input) => { input.disabled = true; });
        save.hidden = true;
        result.textContent = "";
        try {
          const data = await json(`/api/charts/import/${action}`, { method: "POST", body: formData });
          if (action === "preview" || data.state === "review") {
            showPreview(preview, data.rows);
            const label = data.reason?.replace(/_([a-z])/g, (_, c) => c.toUpperCase());
            result.textContent = (label ? copy[label] + " " : "") + message(copy.count, data.count);
            save.hidden = false;
            form.dataset.state = "review";
          } else {
            preview.replaceChildren();
            result.textContent = message(copy.saved, data.count);
            markCompleted(form);
            imports.delete(form);
            uploadFiles.delete(form);
            if (!batchBusy) await loadEditions().catch((error) => { el("chart-queue-status").textContent = error.message; });
          }
          return { ...data, state: form.dataset.state };
        } catch (error) {
          preview.replaceChildren();
          result.textContent = error.message;
          form.dataset.state = "failed";
          return { state: "failed" };
        } finally {
          editor.forEach((input) => { input.disabled = batchBusy; });
          updateSaveAll();
        }
      }
      imports.set(form, send);
      uploadFiles.set(form, file);
      async function runOne(action) {
        if (batchBusy) return;
        startBatch(1);
        el("chart-progress-current").textContent = heading.textContent;
        try {
          batchResult(await send(action));
        } finally {
          await finishBatch();
        }
      }
      form.addEventListener("submit", (event) => { event.preventDefault(); runOne("preview"); });
      save.addEventListener("click", () => runOne("save"));
      form.querySelector(".chart-remove").addEventListener("click", () => {
        if (batchBusy) return;
        imports.delete(form);
        uploadFiles.delete(form);
        form.remove();
        const completed = el("chart-completed-list");
        el("chart-completed").hidden = !completed.children.length;
        el("chart-completed-title").textContent = message(copy.batchSaved, completed.children.length);
        updateSaveAll();
        updateSourceRange();
      });
      if (placeholder) placeholder.replaceWith(form);
      else queue.append(form);
      if (batchBusy) editor.forEach((input) => { input.disabled = true; });
      updateSaveAll();
      updateSourceRange();
    }
  }

  async function runUploads(action) {
    if (batchBusy) return;
    if (action === "auto") {
      const ready = Array.from(uploadFiles).filter(([form]) => imports.has(form));
      if (!ready.length) return;
      startBatch(ready.length);
      staging = true;
      el("chart-batch-stop").hidden = true;
      let identifier;
      let staged = 0;
      try {
        identifier = (await json("/api/charts/jobs", {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ kind: "upload" }),
        })).id;
        for (const [form, file] of ready) {
          el("chart-progress-current").textContent = message(copy.batchStaging, staged) + ` / ${ready.length}`;
          const data = new FormData();
          for (const name of ["chart", "year", "week"]) data.set(name, form.elements[name].value);
          data.set("file", file);
          await json(`/api/charts/jobs/${identifier}/files`, { method: "POST", body: data });
          staged++;
          el("chart-progress-bar").value = staged;
          el("chart-progress-count").textContent = `${staged} / ${ready.length}`;
          imports.delete(form);
          uploadFiles.delete(form);
          form.remove();
        }
        await json(`/api/charts/jobs/${identifier}/start`, { method: "POST" });
      } catch (error) {
        el("chart-queue-status").textContent = error.message + " " + message(copy.batchStaging, staged);
      } finally {
        staging = false;
        await finishBatch();
        await recoverJobs();
      }
      return;
    }
    const ready = Array.from(imports).filter(([form]) => action === "auto" || !form.querySelector(".chart-save").hidden);
    if (!ready.length) return;
    startBatch(ready.length);
    try {
      for (const [form, send] of ready) {
        if (stopRequested) break;
        el("chart-progress-current").textContent = form.querySelector("h3").textContent;
        batchResult(await send(action));
      }
    } finally {
      await finishBatch();
    }
  }
  saveAll?.addEventListener("click", () => runUploads("save"));
  autoAll?.addEventListener("click", () => runUploads("auto"));
  for (const [id, name] of [["chart-default-name", "chart"], ["chart-default-year", "year"]]) {
    el(id)?.addEventListener("change", (event) => {
      for (const form of imports.keys()) {
        if (!form.dataset.source && !form.elements[name].value) {
          form.elements[name].value = event.target.value;
          form.dispatchEvent(new Event("input"));
        }
      }
    });
  }

  function configureSourceFields() {
    const source = sourceForm.elements.source.value;
    for (const [selector, enabled] of [
      [".source-year", source !== "billboard"], [".source-date", source === "billboard"], [".source-week", source === "top40"],
    ]) {
      for (const label of sourceForm.querySelectorAll(selector)) {
        label.hidden = !enabled;
        label.querySelector("input, select").disabled = !enabled;
      }
    }
    el("chart-range-help").hidden = source === "billboard";
    el("chart-billboard-help").hidden = source !== "billboard";
    el("chart-all-weeks").hidden = source === "top2000";
    el("chart-all-weeks").textContent = source === "billboard" ? copy.sourceAllDates : copy.sourceAllWeeks;
    el("chart-week-help").hidden = source !== "top40";
  }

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
      sourceCatalog = data;
      if (source === "billboard") {
        for (const name of ["date_from", "date_to"]) {
          const input = sourceForm.elements[name];
          input.min = data.dates[0];
          input.max = data.dates.at(-1);
          input.value = data.dates.at(-1);
        }
      } else {
        for (const name of ["year_from", "year_to"]) {
          const select = sourceForm.elements[name];
          select.replaceChildren(...data.years.map((year) => new Option(year, year)));
          select.value = data.years.at(-1);
        }
      }
      sourceForm.elements.week_from.value = data.latest_week || 1;
      sourceForm.elements.week_to.value = data.latest_week || 1;
      result.textContent = "";
      controls.forEach((input) => { input.disabled = false; });
      configureSourceFields();
      sourceReady = true;
      updateSourceRange();
    } catch (error) {
      result.textContent = error.message;
      sourceForm.elements.source.disabled = false;
    }
  }

  sourceForm?.elements.source.addEventListener("change", loadSource);
  el("chart-all-weeks")?.addEventListener("click", () => {
    if (sourceForm.elements.source.value === "billboard") {
      sourceForm.elements.date_from.value = sourceCatalog.dates[0];
      sourceForm.elements.date_to.value = sourceCatalog.dates.at(-1);
      updateSourceRange(sourceForm.elements.date_to);
      return;
    }
    sourceForm.elements.week_from.value = 1;
    sourceForm.elements.week_to.value = 53;
    updateSourceRange(sourceForm.elements.week_to);
  });
  sourceForm?.addEventListener("input", (event) => {
    if (event.target.name !== "source") updateSourceRange(event.target);
  });
  sourceForm?.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (batchBusy || sourceSubmitting || !sourceReady || !sourceForm.checkValidity()) return;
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
    try {
      sourceSubmitting = true;
      sourceForm.querySelector("button[type=submit]").disabled = true;
      await json("/api/charts/jobs", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          kind: "source", source, year_from: from, year_to: to,
          date_from: fields.get("date_from"), date_to: fields.get("date_to"),
          week_from: weekFrom, week_to: weekTo, preview_only: fields.has("preview_only"),
        }),
      });
      await recoverJobs();
    } catch (error) {
      result.textContent = error.message;
    } finally {
      sourceSubmitting = false;
      updateSourceRange();
    }
  });

  function recoveredReview(job, item, target) {
    let form = jobReviews.get(item.id);
    if (form) {
      target.append(form);
      return;
    }
    form = el("chart-file-template").content.firstElementChild.cloneNode(true);
    form.dataset.state = "review";
    form.querySelector("h3").textContent = item.filename;
    if (item.url) {
      const link = document.createElement("a");
      link.href = item.url;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      link.textContent = copy.source;
      form.querySelector("h3").append(" · ", link);
    }
    for (const name of ["chart", "year", "week"]) {
      form.elements[name].value = item.fields[name] || "";
      form.elements[name].readOnly = Boolean(item.fields.source);
    }
    if (item.fields.chart_date) {
      form.querySelector(".chart-date").hidden = false;
      form.elements.chart_date.value = item.fields.chart_date;
    }
    const result = form.querySelector(".chart-result");
    const preview = form.querySelector(".chart-preview");
    const save = form.querySelector(".chart-save");
    save.hidden = false;
    form.querySelector(".chart-remove").hidden = true;
    const label = item.reason?.replace(/_([a-z])/g, (_, c) => c.toUpperCase());
    result.textContent = (copy[label] || "") + " " + message(copy.count, item.count);
    showPreview(preview, item.rows);
    async function send(action) {
      const inputs = Array.from(form.querySelectorAll("input"));
      inputs.forEach((input) => { input.disabled = false; });
      const valid = form.checkValidity();
      inputs.forEach((input) => { input.disabled = batchBusy; });
      if (!valid) {
        result.textContent = copy.reviewMetadata;
        return { state: "review" };
      }
      const data = new URLSearchParams();
      for (const name of ["chart", "year", "week"]) data.set(name, form.elements[name].value);
      try {
        const response = await json(`/api/charts/jobs/${job.id}/items/${item.id}/${action}`, {
          method: "POST", body: data,
        });
        if (response.state === "saved") {
          imports.delete(form);
          jobReviews.delete(item.id);
          form.remove();
          await loadEditions();
        } else {
          showPreview(preview, response.rows);
          result.textContent = message(copy.count, response.count);
        }
        updateSaveAll();
        return response;
      } catch (error) {
        result.textContent = error.message;
        return { state: "failed" };
      }
    }
    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      if (!batchBusy) await send("preview");
    });
    save.addEventListener("click", async () => {
      if (!batchBusy) await send("save");
    });
    imports.set(form, send);
    jobReviews.set(item.id, form);
    target.append(form);
  }

  async function recoverJobs() {
    if (!el("chart-jobs") || staging || recovering) return;
    recovering = true;
    try {
      const jobs = await json("/api/charts/jobs");
      await Promise.all(jobs.map(async (job, index) => {
        const offset = jobOffsets.get(job.id) || 0;
        if (offset) jobs[index] = await json(`/api/charts/jobs/${job.id}?offset=${offset}`);
      }));
      const signature = JSON.stringify(jobs);
      if (signature === jobsSignature) return;
      jobsSignature = signature;
      const active = jobs.find((job) => ["queued", "running", "stopping"].includes(job.state));
      const reviewIds = new Set(jobs.flatMap((job) => job.items.filter((item) => item.state === "review").map((item) => item.id)));
      for (const [id, form] of jobReviews) {
        if (!reviewIds.has(id)) {
          imports.delete(form);
          jobReviews.delete(id);
          form.remove();
        }
      }
      const sections = [];
      const retained = new Set(jobs.map((job) => job.id));
      for (const id of jobSections.keys()) {
        if (!retained.has(id)) {
          jobSections.delete(id);
          jobOffsets.delete(id);
        }
      }
      for (const job of jobs) {
        const summaryText = [
          message(copy.batchSaved, job.saved), message(copy.batchSkipped, job.skipped),
          message(copy.batchReview, job.review), message(copy.batchFailed, job.failed),
          message(copy.batchEntries, job.entries),
        ].join(" · ");
        const titleText = `${copy.bulkImport} · ${job.total}`;
        const renderSignature = JSON.stringify([job.state, job.total, job.offset, job.next, job.items]);
        const previous = jobSections.get(job.id);
        if (previous?.signature === renderSignature) {
          previous.section.querySelector("[data-job-summary]").textContent = job.state === "completed" ?
            titleText + " · " + summaryText : summaryText;
          sections.push(previous.section);
          continue;
        }
        const section = document.createElement(job.state === "completed" ? "details" : "section");
        section.className = "chart-file";
        if (job.state === "completed") section.open = job.review > 0;
        const title = document.createElement(job.state === "completed" ? "summary" : "h3");
        title.textContent = titleText;
        const summary = document.createElement("p");
        summary.textContent = summaryText;
        if (job.state === "completed") {
          title.dataset.jobSummary = "";
          title.textContent += " · " + summary.textContent;
          section.append(title);
        } else {
          summary.dataset.jobSummary = "";
          section.append(title, summary);
        }
        if (["staging", "paused"].includes(job.state)) {
          const notice = document.createElement("p");
          notice.textContent = job.state === "staging" ?
            message(copy.batchStaging, job.total) + " " + copy.batchStagingHelp : copy.batchStopped;
          section.append(notice);
        }
        for (const [action, text] of [["start", copy.batchResume], ["delete", copy.batchDismiss]]) {
          if (!["staging", "paused", "completed"].includes(job.state) || (action === "start" && job.state === "completed")) continue;
          const button = document.createElement("button");
          button.type = "button";
          button.className = "secondary";
          button.textContent = text;
          button.disabled = batchBusy;
          button.addEventListener("click", async () => {
            button.disabled = true;
            try {
              await json(`/api/charts/jobs/${job.id}/${action}`, { method: "POST" });
              await recoverJobs();
            } catch (error) {
              el("chart-queue-status").textContent = error.message;
              button.disabled = false;
            }
          });
          section.append(button);
        }
        for (const item of job.items) {
          if (item.state === "review") recoveredReview(job, item, section);
          else if (["saved", "skipped", "failed"].includes(item.state)) {
            const row = document.createElement("p");
            const label = item.error?.replace(/_([a-z])/g, (_, c) => c.toUpperCase());
            row.textContent = item.filename + " · " + (item.state === "failed" ? copy[label] || copy.failure :
              message(item.state === "skipped" ? copy.batchSkipped : copy.saved, item.state === "skipped" ? 1 : item.count));
            section.append(row);
          }
        }
        const pages = document.createElement("div");
        pages.className = "actions";
        const pageCount = document.createElement("span");
        pageCount.textContent = `${job.total ? job.offset + 1 : 0}–${Math.min(job.offset + job.items.length, job.total)} / ${job.total}`;
        for (const [offset, text] of [[Math.max(0, job.offset - 20), copy.batchPrevious], [job.next, copy.batchNext]]) {
          const button = document.createElement("button");
          button.type = "button";
          button.className = "secondary";
          button.dataset.jobPage = "";
          button.textContent = text;
          button.disabled = offset === null || offset === job.offset;
          button.addEventListener("click", async () => {
            button.disabled = true;
            jobOffsets.set(job.id, offset);
            await recoverJobs();
          });
          pages.append(button);
        }
        if (job.total > job.items.length) {
          pages.append(pageCount);
          section.append(pages);
        }
        jobSections.set(job.id, { signature: renderSignature, section });
        sections.push(section);
      }
      const focused = document.activeElement;
      const target = el("chart-jobs");
      if (target.children.length !== sections.length || sections.some((section, index) => target.children[index] !== section)) {
        target.replaceChildren(...sections);
      }
      if (focused && el("chart-jobs").contains(focused)) focused.focus({ preventScroll: true });
      if (active) {
        if (!remoteJob) startBatch(active.total);
        remoteJob = active.id;
        batch = active;
        el("chart-progress-bar").max = Math.max(active.total, 1);
        el("chart-progress-bar").value = active.done;
        el("chart-progress-count").textContent = `${active.done} / ${active.total}`;
        el("chart-progress-summary").textContent = batchSummary();
        el("chart-progress-current").textContent = active.state === "stopping" ? copy.batchStopping :
          active.current || copy.batchBackground;
        el("chart-batch-stop").disabled = active.state === "stopping";
      } else if (remoteJob) {
        const previous = jobs.find((job) => job.id === remoteJob);
        if (previous) {
          batch = previous;
          el("chart-progress-bar").value = previous.done;
          el("chart-progress-count").textContent = `${previous.done} / ${previous.total}`;
          el("chart-progress-summary").textContent = batchSummary();
          stopRequested = previous.state === "paused";
        }
        remoteJob = null;
        await finishBatch();
      }
      if (active) el("chart-jobs").querySelectorAll(".fields input, .chart-save, button[type=submit]").forEach((input) => { input.disabled = true; });
      updateSaveAll();
    } catch (error) {
      el("chart-queue-status").textContent = error.message;
    } finally {
      recovering = false;
    }
  }

  const picker = el("chart-files");
  picker?.addEventListener("change", () => { if (!batchBusy) addFiles(picker.files); picker.value = ""; });
  const drop = el("chart-drop");
  for (const name of ["dragover", "dragleave", "drop"]) {
    drop?.addEventListener(name, (event) => {
      event.preventDefault();
      if (batchBusy) return;
      drop.classList.toggle("is-over", name === "dragover");
      if (name === "drop") addFiles(event.dataTransfer.files);
    });
  }
  search?.addEventListener("input", (event) => {
    if (event.target === chart) updateWeekFilter();
    ++revision;
    libraryRequest?.abort();
    clearTimeout(timer);
    more.hidden = true;
    if (event.target.name === "q") timer = setTimeout(loadRows, 40);
    else loadRows();
  });
  search?.addEventListener("submit", (event) => {
    event.preventDefault();
    clearTimeout(timer);
    loadRows();
  });
  more?.addEventListener("click", () => loadRows(true));
  loadEditions().catch((error) => { if (status) status.textContent = error.message; });
  Promise.all([loadSource(), recoverJobs()]).then(() => {
    if (remoteJob) sourceForm?.querySelectorAll("input, select, button").forEach((input) => { input.disabled = true; });
  });
  if (el("chart-jobs")) setInterval(recoverJobs, 1500);
})();
