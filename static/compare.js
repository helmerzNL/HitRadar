"use strict";

(() => {
  const SVG = "http://www.w3.org/2000/svg";
  const el = (id) => document.getElementById(id);
  const copy = el("compare-copy").dataset;
  const slotsBox = el("compare-slots");
  const board = el("compare-board");
  const status = el("compare-status");
  const startInput = el("compare-start");
  const limitSelect = el("compare-limit");
  const MAX = 30;
  const ZOOM_MIN = 0.1;
  const ZOOM_MAX = 2.5;
  let zoom = 1;
  let editions = [];
  let slots = [{ chart: "", edition: "" }, { chart: "", edition: "" }];
  let current = null;
  let pinned = null;
  let request = 0;
  let fitted = false;
  const searches = new Map();
  let pendingFocus = null;
  const DEFAULTS = { big_up: "#1a7f37", small_up: "#7bc47f", big_down: "#c62828", small_down: "#f0a35e", threshold: 10 };
  const STORAGE = "hitradar.compareColours";
  let settings = { ...DEFAULTS };
  try {
    const saved = JSON.parse(localStorage.getItem(STORAGE) || "{}");
    for (const name of Object.keys(DEFAULTS)) {
      const ok = name === "threshold" ? Number.isInteger(saved[name]) && saved[name] >= 1 && saved[name] <= 200
        : /^#[0-9a-f]{6}$/i.test(saved[name]);
      if (ok) settings[name] = saved[name];
    }
  } catch (error) {
    console.warn("Could not read line colours", error);
  }

  function applySettings() {
    for (const name of ["big_up", "small_up", "big_down", "small_down"]) {
      board.style.setProperty(`--compare-${name.replace("_", "-")}`, settings[name]);
      document.querySelector(`[data-colour="${name}"]`).value = settings[name];
    }
    el("compare-threshold").value = settings.threshold;
  }

  function saveSettings() {
    try {
      localStorage.setItem(STORAGE, JSON.stringify(settings));
    } catch (error) {
      console.warn("Could not store line colours", error);
    }
  }

  const text = (template, values) => template.replace(/\{(\w+)\}/g, (_, name) => values[name]);
  const make = (tag, className, content) => {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (content !== undefined) node.textContent = content;
    return node;
  };
  const label = (row) => row.chart_date || (row.week ? `${row.year} · ${copy.week} ${row.week}` : String(row.year));
  const byChart = (chart) => editions.filter((row) => row.chart_id === chart)
    .sort((a, b) => b.year - a.year || b.week - a.week || (b.chart_date || "").localeCompare(a.chart_date || ""));

  function option(value, content, selected) {
    const node = make("option", "", content);
    node.value = value;
    node.selected = selected;
    return node;
  }

  function renderSlots() {
    slotsBox.replaceChildren(...slots.map((slot, index) => {
      const group = make("fieldset", "compare-slot");
      group.append(make("legend", "", text(copy.compareSlot, { n: index + 1 })));
      const chart = make("select");
      chart.setAttribute("aria-label", `${copy.compareChart} · ${text(copy.compareSlot, { n: index + 1 })}`);
      const charts = [...new Map(editions.map((row) => [row.chart_id, row.name])).entries()]
        .sort((a, b) => a[1].localeCompare(b[1], copy.locale));
      chart.append(option("", copy.compareChoose, !slot.chart), ...charts.map(([id, name]) => option(id, name, id === slot.chart)));
      const edition = make("select");
      edition.setAttribute("aria-label", `${copy.compareEdition} · ${text(copy.compareSlot, { n: index + 1 })}`);
      edition.disabled = !slot.chart;
      edition.append(option("", copy.compareChoose, !slot.edition), ...(slot.chart ? byChart(slot.chart) : [])
        .map((row) => option(row.id, label(row), row.id === slot.edition)));
      chart.addEventListener("change", () => {
        const used = slots.filter((_, other) => other !== index).map((other) => other.edition);
        const next = byChart(chart.value).find((row) => !used.includes(row.id));
        slot.chart = chart.value;
        slot.edition = chart.value && next ? next.id : "";
        renderSlots();
        load(true);
      });
      edition.addEventListener("change", () => {
        slot.edition = edition.value;
        load(true);
      });
      group.append(make("label", "", copy.compareChart), chart, make("label", "", copy.compareEdition), edition);
      if (index >= 2) {
        const remove = make("button", "secondary compare-remove", "×");
        remove.type = "button";
        remove.setAttribute("aria-label", text(copy.compareRemove, { n: index + 1 }));
        remove.addEventListener("click", () => {
          slots.splice(index, 1);
          renderSlots();
          load(true);
        });
        group.append(remove);
      }
      return group;
    }));
    el("compare-add").hidden = slots.length >= MAX;
  }

  const chosen = () => slots.map((slot) => slot.edition).filter(Boolean);

  function sync(start, limit) {
    const url = new URL(window.location.href);
    url.search = "";
    const lang = new URLSearchParams(window.location.search).get("lang");
    if (lang) url.searchParams.set("lang", lang);
    for (const id of chosen()) url.searchParams.append("edition", id);
    if (start !== 1) url.searchParams.set("start", start);
    if (limit !== 50) url.searchParams.set("limit", limit);
    window.history.replaceState(null, "", url);
  }

  function setStatus(message, busy) {
    status.textContent = message;
    status.hidden = !message;
    board.setAttribute("aria-busy", String(Boolean(busy)));
  }

  function hideBoard(message) {
    board.hidden = true;
    el("compare-zoom").hidden = true;
    el("compare-export-status").hidden = true;
    el("compare-pager").hidden = true;
    current = null;
    setStatus(message);
  }

  async function load(resetStart) {
    const ids = chosen();
    if (resetStart) startInput.value = "1";
    const start = Math.max(1, Number.parseInt(startInput.value, 10) || 1);
    const limit = Number(limitSelect.value);
    sync(start, limit);
    const ticket = ++request;
    if (ids.length < 2) return hideBoard(copy.compareEmpty);
    if (new Set(ids).size !== ids.length) return hideBoard(copy.compareDuplicate);
    if (!pendingFocus) setStatus(copy.loading, true);
    // Keep the board's height while a new window loads so the page below does not jump up and down.
    if (!board.hidden) board.style.minHeight = `${board.offsetHeight}px`;
    try {
      const query = new URLSearchParams([...ids.map((id) => ["edition", id]), ["start", start], ["limit", limit]]);
      const response = await fetch(`/api/charts/compare?${query}`, { cache: "no-store" });
      if (!response.ok) throw new Error(String(response.status));
      const data = await response.json();
      if (ticket !== request) return;
      current = { ...data, start, limit };
      render();
      if (pendingFocus) {
        const target = pendingFocus;
        pendingFocus = null;
        showMatch(target.id);
      }
      if (data.editions.length > 3 && !fitted) {
        fitted = true;
        fit();
      }
      board.style.minHeight = "";
      setStatus("");
    } catch (error) {
      if (ticket !== request) return;
      board.style.minHeight = "";
      console.warn("Could not compare chart editions", error);
      hideBoard(copy.failure);
    }
  }

  function searchState(id) {
    if (!searches.has(id)) searches.set(id, { query: "", matches: [], index: -1, more: false, timer: 0, ticket: 0 });
    return searches.get(id);
  }

  function searchForm(column) {
    const state = searchState(column.id);
    const form = make("form", "compare-search");
    form.setAttribute("role", "search");
    form.dataset.edition = column.id;
    const input = make("input");
    input.type = "search";
    input.maxLength = 100;
    input.placeholder = copy.search;
    input.value = state.query;
    input.setAttribute("aria-label", `${copy.search} \u00b7 ${column.chart} ${label(column)}`);
    const up = make("button", "secondary compare-step", "\u25b2");
    const down = make("button", "secondary compare-step", "\u25bc");
    for (const [button, text_] of [[up, copy.compareMatchPrevious], [down, copy.compareMatchNext]]) {
      button.type = "button";
      button.setAttribute("aria-label", text_);
      button.title = text_;
    }
    const count = make("span", "compare-count");
    count.setAttribute("role", "status");
    form.append(input, up, down, count);
    input.addEventListener("input", () => {
      clearTimeout(state.timer);
      state.timer = setTimeout(() => search(column.id, input.value), 250);
    });
    form.addEventListener("submit", (event) => {
      event.preventDefault();
      clearTimeout(state.timer);
      if (input.value.trim() !== state.query) search(column.id, input.value);
      else step(column.id, 1);
    });
    input.addEventListener("keydown", (event) => {
      if (event.key === "ArrowDown" || event.key === "ArrowUp") {
        event.preventDefault();
        step(column.id, event.key === "ArrowDown" ? 1 : -1);
      }
    });
    up.addEventListener("click", () => step(column.id, -1));
    down.addEventListener("click", () => step(column.id, 1));
    renderSearch(column.id, form);
    return form;
  }

  function renderSearch(id, form) {
    const target = form || board.querySelector(`.compare-search[data-edition="${id}"]`);
    if (!target) return;
    const state = searchState(id);
    const [up, down] = target.querySelectorAll("button");
    up.disabled = down.disabled = state.matches.length < 2;
    const count = target.querySelector(".compare-count");
    if (!state.query) count.textContent = "";
    else if (!state.matches.length) count.textContent = copy.compareMatchNone;
    else {
      count.textContent = text(state.more ? copy.compareMatchMore : copy.compareMatchCount,
        { n: state.index + 1, total: state.matches.length });
    }
  }

  function markMatches() {
    if (!current) return;
    current.editions.forEach((column, index) => {
      const state = searches.get(column.id);
      const matches = new Set(state?.matches || []);
      const currentPosition = state?.matches[state.index];
      for (const row of board.querySelectorAll(`.compare-row[data-column="${index}"]`)) {
        const position = Number(row.dataset.position);
        row.classList.toggle("is-match", matches.has(position));
        row.classList.toggle("is-current", position === currentPosition);
      }
    });
  }

  async function search(id, value) {
    const state = searchState(id);
    const query = value.trim();
    const ticket = ++state.ticket;
    state.query = query;
    state.matches = [];
    state.index = -1;
    state.more = false;
    markMatches();
    renderSearch(id);
    if (!query) return;
    try {
      const response = await fetch(`/api/charts/compare/search?${new URLSearchParams({ edition: id, q: query })}`,
        { cache: "no-store" });
      if (!response.ok) throw new Error(String(response.status));
      const data = await response.json();
      if (ticket !== state.ticket) return;
      state.matches = data.positions;
      state.more = data.more;
      state.index = data.positions.length ? 0 : -1;
      renderSearch(id);
      showMatch(id);
    } catch (error) {
      if (ticket !== state.ticket) return;
      console.warn("Could not search the chart edition", error);
      renderSearch(id);
    }
  }

  function step(id, delta) {
    const state = searchState(id);
    if (state.matches.length < 2) return;
    state.index = (state.index + delta + state.matches.length) % state.matches.length;
    renderSearch(id);
    showMatch(id);
  }

  // Scrolls the column to the current match; a match outside the shown positions moves the window first.
  function showMatch(id) {
    const state = searchState(id);
    const position = state.matches[state.index];
    if (!current || position === undefined) return;
    const index = current.editions.findIndex((column) => column.id === id);
    if (index < 0) return;
    const { start, limit } = current;
    if (position < start || position >= start + limit) {
      pendingFocus = { id };
      startInput.value = String(Math.max(1, position - Math.floor(limit / 3)));
      load(false);
      return;
    }
    markMatches();
    const row = board.querySelector(`.compare-row[data-column="${index}"][data-position="${position}"]`);
    if (!row) return;
    pinned = row.dataset.track;
    highlight(pinned);
    // Move only the board, instantly: a smooth page scroll lagged behind quick taps on the arrows and made
    // the whole page sweep up and down.
    const box = board.getBoundingClientRect();
    const spot = row.getBoundingClientRect();
    board.scrollTop += spot.top - box.top - (board.clientHeight - spot.height) / 2;
    const view = row.getBoundingClientRect();
    if (view.top < 0 || view.bottom > window.innerHeight) {
      window.scrollBy(0, view.top - (window.innerHeight - view.height) / 2);
    }
  }

  function render() {
    const { editions: columns, positions, start, limit } = current;
    const end = start + limit - 1;
    board.hidden = false;
    el("compare-zoom").hidden = false;
    el("compare-export-status").hidden = false;
    const stage = make("div", "compare-stage");
    const grid = make("div", "compare-columns");
    grid.style.setProperty("--columns", columns.length);
    columns.forEach((column, index) => {
      const part = make("section", "compare-column");
      part.setAttribute("aria-label", `${column.chart} · ${label(column)}`);
      const head = make("header", "compare-head");
      head.append(make("strong", "", column.chart), make("span", "compare-edition", label(column)), searchForm(column));
      const list = make("ol", "compare-rows");
      list.setAttribute("role", "list");
      if (!column.rows.length) list.append(make("li", "compare-empty", copy.noResults));
      for (const row of column.rows) {
        const item = make("li", "compare-row");
        item.value = row.position;
        item.dataset.track = row.track_id;
        item.dataset.column = index;
        item.dataset.position = row.position;
        item.tabIndex = 0;
        item.title = `#${row.position} ${row.title} \u2013 ${row.artists.join(", ")}`;
        const where = positions[row.track_id] || {};
        const next = columns[index + 1] && where[columns[index + 1].id];
        const before = columns[index - 1] && where[columns[index - 1].id];
        item.append(make("span", "compare-position", row.position));
        const info = make("span", "compare-info");
        const link = make("a", "artist-link compare-title", row.title);
        link.href = `/track?id=${row.track_id}&lang=${copy.locale}`;
        link.title = row.title;
        info.append(link, make("span", "compare-artists", row.artists.join(" · ")));
        item.append(info);
        const chips = make("span", "compare-chips");
        if (index > 0 && !before) {
          const fresh = make("span", "compare-chip compare-chip--new", copy.compareNew);
          fresh.title = copy.compareNewLabel;
          chips.append(fresh);
        }
        if (columns[index + 1]) {
          const chip = make("span", next ? "compare-chip" : "compare-chip compare-chip--gone",
            next ? "→ #" + next : "→ ✕");
          chip.title = next ? text(copy.compareTo, { n: next }) : copy.compareGone;
          chips.append(chip);
        }
        item.append(chips);
        item.setAttribute("aria-label", [
          `#${row.position} ${row.title} – ${row.artists.join(", ")}`,
          index > 0 && !before ? copy.compareNewLabel : "",
          columns[index + 1] ? (next ? text(copy.compareTo, { n: next }) : copy.compareGone) : "",
        ].filter(Boolean).join(". "));
        item.addEventListener("mouseenter", () => highlight(row.track_id));
        item.addEventListener("mouseleave", () => highlight(pinned));
        item.addEventListener("focusin", () => highlight(row.track_id));
        item.addEventListener("focusout", () => highlight(pinned));
        item.addEventListener("click", (event) => {
          if (event.target.closest("a")) return;
          pinned = pinned === row.track_id ? null : row.track_id;
          highlight(pinned);
        });
        item.addEventListener("keydown", (event) => {
          if (event.target === item && (event.key === "Enter" || event.key === " ")) {
            event.preventDefault();
            item.click();
          }
        });
        list.append(item);
      }
      part.append(head, list);
      grid.append(part);
    });
    const lines = document.createElementNS(SVG, "svg");
    lines.setAttribute("class", "compare-lines");
    lines.setAttribute("aria-hidden", "true");
    stage.append(grid, lines);
    board.replaceChildren(stage, make("p", "compare-caption", copy.compareLines));
    el("compare-pager").hidden = false;
    el("compare-range").textContent = text(copy.compareRange, { from: start, to: end });
    el("compare-previous").disabled = start <= 1;
    el("compare-next").disabled = columns.every((column) => column.entries <= end);
    draw();
    markMatches();
  }

  function draw() {
    if (!current) return;
    const stage = board.querySelector(".compare-stage");
    const lines = stage.querySelector(".compare-lines");
    const box = stage.getBoundingClientRect();
    lines.setAttribute("width", box.width);
    lines.setAttribute("height", box.height);
    lines.setAttribute("viewBox", `0 0 ${box.width} ${box.height}`);
    const { editions: columns, positions, start } = current;
    const gap = Number.parseFloat(getComputedStyle(stage.querySelector(".compare-columns")).columnGap) || 72;
    const k = Math.min(1, gap / 72);
    const rows = columns.map((_, index) => new Map([...stage.querySelectorAll(`.compare-row[data-column="${index}"]`)]
      .map((row) => [row.dataset.track, row])));
    const anchor = (row, side) => {
      const rect = row.getBoundingClientRect();
      return { x: (side === "right" ? rect.right : rect.left) - box.left, y: rect.top + rect.height / 2 - box.top };
    };
    const path = (track, d, className) => {
      const node = document.createElementNS(SVG, "path");
      node.setAttribute("d", d);
      node.setAttribute("class", className);
      node.dataset.track = track;
      lines.append(node);
    };
    lines.replaceChildren();
    for (let index = 0; index < columns.length - 1; index += 1) {
      const left = columns[index];
      const right = columns[index + 1];
      for (const [track, row] of rows[index]) {
        const target = rows[index + 1].get(track);
        const from = anchor(row, "right");
        if (target) {
          const to = anchor(target, "left");
          const bend = (to.x - from.x) / 2;
          const moved = Number(row.dataset.position) - Number(target.dataset.position);
          const size = Math.abs(moved) >= settings.threshold ? "big" : "small";
          const direction = moved === 0 ? "same" : `${moved > 0 ? "up" : "down"}-${size}`;
          path(track, `M${from.x} ${from.y}C${from.x + bend} ${from.y} ${to.x - bend} ${to.y} ${to.x} ${to.y}`,
            `compare-line compare-line--${direction}`);
        } else if (positions[track]?.[right.id]) {
          const sign = positions[track][right.id] < start ? -1 : 1;
          const stub = from.x + 28 * k;
          path(track, `M${from.x} ${from.y}C${stub} ${from.y} ${stub} ${from.y + sign * 34 * k} ${stub + 8 * k} ${from.y + sign * 44 * k}`,
            "compare-line compare-line--stub");
        }
      }
      for (const [track, row] of rows[index + 1]) {
        if (rows[index].has(track) || !positions[track]?.[left.id]) continue;
        const sign = positions[track][left.id] < start ? -1 : 1;
        const to = anchor(row, "left");
        const stub = to.x - 28 * k;
        path(track, `M${stub - 8 * k} ${to.y + sign * 44 * k}C${stub} ${to.y + sign * 34 * k} ${stub} ${to.y} ${to.x} ${to.y}`,
          "compare-line compare-line--stub");
      }
    }
    highlight(pinned);
  }

  function setZoom(value, anchorX) {
    const next = Math.min(ZOOM_MAX, Math.max(ZOOM_MIN, value));
    if (Math.abs(next - zoom) < 0.001) return;
    const ratio = next / zoom;
    const x = anchorX ?? board.clientWidth / 2;
    const left = board.scrollLeft;
    zoom = next;
    board.style.setProperty("--zoom", String(zoom));
    board.classList.toggle("is-compact", zoom < 0.7);
    board.classList.toggle("is-dense", zoom < 0.45);
    el("compare-zoom-level").textContent = `${Math.round(zoom * 100)}%`;
    el("compare-zoom-out").disabled = zoom <= ZOOM_MIN + 0.001;
    el("compare-zoom-in").disabled = zoom >= ZOOM_MAX - 0.001;
    board.scrollLeft = (left + x) * ratio - x;
    draw();
  }

  function fit() {
    if (!current) return;
    const count = current.editions.length;
    const natural = (count * 15 + (count - 1) * 4) * 16;
    setZoom(Math.min(1, board.clientWidth / natural));
    board.scrollLeft = 0;
  }

  function highlight(track) {
    board.classList.toggle("has-highlight", Boolean(track));
    for (const node of board.querySelectorAll("[data-track]")) {
      node.classList.toggle("is-active", Boolean(track) && node.dataset.track === track);
    }
  }

  async function initialize() {
    try {
      const response = await fetch("/api/charts", { cache: "no-store" });
      if (!response.ok) throw new Error(String(response.status));
      editions = await response.json();
    } catch (error) {
      console.warn("Could not load chart editions", error);
      setStatus(copy.failure);
      return;
    }
    const params = new URLSearchParams(window.location.search);
    const wanted = params.getAll("edition").filter((id) => editions.some((row) => row.id === id)).slice(0, MAX);
    if (wanted.length) {
      slots = wanted.map((id) => ({ chart: editions.find((row) => row.id === id).chart_id, edition: id }));
      while (slots.length < 2) slots.push({ chart: "", edition: "" });
    }
    const start = Number.parseInt(params.get("start"), 10);
    if (start >= 1) startInput.value = String(start);
    const limit = params.get("limit");
    if ([...limitSelect.options].some((item) => item.value === limit)) limitSelect.value = limit;
    renderSlots();
    load(false);
  }

  applySettings();
  for (const input of document.querySelectorAll("[data-colour]")) {
    input.addEventListener("input", () => {
      settings[input.dataset.colour] = input.value;
      applySettings();
      saveSettings();
    });
  }
  el("compare-threshold").addEventListener("change", (event) => {
    const value = Number.parseInt(event.target.value, 10);
    settings.threshold = value >= 1 && value <= 200 ? value : DEFAULTS.threshold;
    applySettings();
    saveSettings();
    draw();
  });
  el("compare-colours-reset").addEventListener("click", () => {
    settings = { ...DEFAULTS };
    applySettings();
    try {
      localStorage.removeItem(STORAGE);
    } catch (error) {
      console.warn("Could not reset line colours", error);
    }
  });
  el("compare-add").addEventListener("click", () => {
    if (slots.length >= MAX) return;
    const last = slots[slots.length - 1];
    const used = slots.map((slot) => slot.edition);
    const next = last.chart && byChart(last.chart).find((row) => !used.includes(row.id));
    slots.push(next ? { chart: last.chart, edition: next.id } : { chart: "", edition: "" });
    renderSlots();
    if (next) load(true);
  });
  el("compare-form").addEventListener("submit", (event) => event.preventDefault());
  startInput.addEventListener("change", () => load(false));
  limitSelect.addEventListener("change", () => load(false));
  el("compare-previous").addEventListener("click", () => {
    startInput.value = String(Math.max(1, current.start - current.limit));
    load(false);
  });
  el("compare-next").addEventListener("click", () => {
    startInput.value = String(current.start + current.limit);
    load(false);
  });
  function slug(value) {
    return value.toLowerCase().normalize("NFKD").replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "").slice(0, 40) || "chart";
  }

  function exportModel() {
    const { editions: columns, positions, start, limit } = current;
    return {
      title: copy.compareBoard,
      subtitle: columns.map((column) => `${column.chart} \u00b7 ${label(column)}`).join("  |  "),
      brand: "HitRadar",
      columns: columns.map((column) => ({
        id: column.id,
        chart: column.chart,
        label: label(column),
        rows: column.rows.map((row) => ({ ...row, artist: row.artists.join(", ") })),
      })),
      positions,
      start,
      limit,
      colours: settings,
      threshold: settings.threshold,
      legend: [["up-big", copy.compareBigUp], ["up-small", copy.compareSmallUp], ["same", copy.compareUnchanged],
        ["down-small", copy.compareSmallDown], ["down-big", copy.compareBigDown]],
      range: text(copy.compareRange, { from: start, to: start + limit - 1 }),
    };
  }

  function save(blob, filename) {
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = filename;
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 2000);
  }

  async function exporting(kind) {
    if (!current) return;
    const report = el("compare-export-status");
    const buttons = [el("compare-export-svg"), el("compare-export-pdf")];
    report.textContent = copy.compareExportBusy;
    for (const button of buttons) button.disabled = true;
    try {
      const model = exportModel();
      const { sheet, text: markup } = window.CompareExport.svg(model, measure);
      const base = `hitradar-${slug(current.editions[0].chart)}-${current.editions.length}-${current.start}`;
      let name;
      if (kind === "svg") {
        name = `${base}.svg`;
        save(new Blob([markup], { type: "image/svg+xml" }), name);
      } else {
        name = `${base}.pdf`;
        const image = await window.CompareExport.jpeg(markup, sheet);
        save(window.CompareExport.pdf(image, sheet, model.title), name);
      }
      report.textContent = text(copy.compareExportDone, { name, paper: sheet.name });
    } catch (error) {
      console.warn("Could not export the comparison", error);
      report.textContent = copy.compareExportFailed;
    } finally {
      for (const button of buttons) button.disabled = false;
    }
  }

  const measurer = document.createElement("canvas").getContext("2d");
  const measure = (value, size, weight) => {
    measurer.font = `${weight} ${size}px system-ui, -apple-system, 'Segoe UI', Roboto, Arial, sans-serif`;
    return measurer.measureText(value).width;
  };
  el("compare-export-svg").addEventListener("click", () => exporting("svg"));
  el("compare-export-pdf").addEventListener("click", () => exporting("pdf"));
  el("compare-zoom-in").addEventListener("click", () => setZoom(zoom * 1.25));
  el("compare-zoom-out").addEventListener("click", () => setZoom(zoom / 1.25));
  el("compare-zoom-fit").addEventListener("click", fit);
  board.addEventListener("keydown", (event) => {
    if (event.target !== board || event.ctrlKey || event.metaKey) return;
    if (event.key === "+" || event.key === "=") setZoom(zoom * 1.25);
    else if (event.key === "-") setZoom(zoom / 1.25);
    else if (event.key === "0") setZoom(1);
    else return;
    event.preventDefault();
  });
  board.addEventListener("wheel", (event) => {
    if (!event.ctrlKey) return;
    event.preventDefault();
    setZoom(zoom * Math.exp(-Math.max(-50, Math.min(50, event.deltaY)) * 0.01), event.clientX - board.getBoundingClientRect().left);
  }, { passive: false });
  const touches = new Map();
  let pinch = null;
  const spread = () => {
    const [a, b] = [...touches.values()];
    return Math.hypot(a.x - b.x, a.y - b.y);
  };
  board.addEventListener("pointerdown", (event) => {
    if (event.pointerType !== "touch") return;
    touches.set(event.pointerId, { x: event.clientX, y: event.clientY });
    if (touches.size === 2) pinch = { distance: spread(), zoom };
  });
  board.addEventListener("pointermove", (event) => {
    if (!touches.has(event.pointerId)) return;
    touches.set(event.pointerId, { x: event.clientX, y: event.clientY });
    if (touches.size === 2 && pinch?.distance) {
      const [a, b] = [...touches.values()];
      setZoom(pinch.zoom * spread() / pinch.distance, (a.x + b.x) / 2 - board.getBoundingClientRect().left);
    }
  });
  for (const type of ["pointerup", "pointercancel"]) {
    board.addEventListener(type, (event) => {
      touches.delete(event.pointerId);
      if (touches.size < 2) pinch = null;
    });
  }
  let frame = 0;
  new ResizeObserver(() => {
    cancelAnimationFrame(frame);
    frame = requestAnimationFrame(draw);
  }).observe(board);
  initialize();
})();
