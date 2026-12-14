"use strict";

(() => {
  const el = (id) => document.getElementById(`statistics-${id}`);
  const copy = el("copy").dataset;
  const text = (name) => copy[name.replace(/_([a-z])/g, (_, letter) => letter.toUpperCase())] || name;
  const filterText = (name) => text(["artist", "genre"].includes(name) ? `${name}_filter` : name);
  const format = new Intl.NumberFormat(document.documentElement.lang, { maximumFractionDigits: 4 });
  const kinds = ["charts", "years", "positions", "artist", "genre"];
  const dragType = "application/x-hitradar-statistics";
  let sources = [], charts = new Map(), filters = [], saved = [], loadedId = "", busy = false, ready = false;
  function node(tag, content, parent) {
    const child = document.createElement(tag);
    if (content !== undefined) child.textContent = content;
    parent?.append(child);
    return child;
  }
  async function api(path, method = "GET", value) {
    const response = await fetch(`/api/statistics/${path}`, {
      method, headers: { "Content-Type": "application/json" },
      ...(value === undefined ? {} : { body: JSON.stringify(value) }),
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || "failed");
    return result;
  }
  function errorText(error) {
    const code = ({ source: "source_error", name: "definition" })[error.message] || error.message;
    return copy[code.replace(/_([a-z])/g, (_, letter) => letter.toUpperCase())] || text("failed");
  }
  function definition() {
    return { version: 1, metric: el("metric").value, filters: structuredClone(filters),
      limit: Number(el("limit").value), presentation: el("presentation").value };
  }
  function describe(block) {
    let value;
    if (block.type === "charts") value = block.ids.map((id) => charts.get(id) || text("source_error")).join(" / ");
    else if (["years", "positions"].includes(block.type)) value = `${block.min} – ${block.max}`;
    else value = block.value;
    return `${filterText(block.type)}: ${value}`;
  }
  function summary(target, blocks) {
    target.replaceChildren();
    if (!blocks.length) node("li", text("all_data"), target);
    else for (const block of blocks) node("li", describe(block), target);
  }
  function changed() {
    el("result").hidden = true;
    el("status").textContent = "";
    summary(el("filter-summary"), filters);
  }
  function selectionChanged() {
    const item = saved.find((entry) => entry.id === el("saved-list").value);
    el("load").disabled = busy || !ready || !item;
    el("delete").disabled = busy || !item;
    if (item) summary(el("saved-filters"), item.definition.filters);
    else el("saved-filters").replaceChildren();
  }
  function lock(value) {
    busy = value;
    el("form").setAttribute("aria-busy", String(value));
    document.querySelectorAll(".statistics input, .statistics select, .statistics button").forEach((control) => {
      control.disabled = value || !ready;
    });
    if (!value) {
      el("update").disabled = !ready || !loadedId;
      document.querySelectorAll("[data-filter]").forEach((button) => {
        button.disabled = !ready || filters.some((block) => block.type === button.dataset.filter);
      });
      document.querySelectorAll("[data-move]").forEach((button) => {
        const index = Number(button.dataset.index), offset = Number(button.dataset.move);
        button.disabled = !ready || index + offset < 0 || index + offset >= filters.length;
      });
      selectionChanged();
    }
  }
  function metricChanged() { el("metric-help").textContent = text(`${el("metric").value}_help`); }
  function input(label, parent, type, value, update, minimum, maximum) {
    const wrapper = node("label", text(label), parent);
    const control = node("input", undefined, wrapper);
    control.type = type; control.value = value; control.required = true;
    if (type === "number") { control.min = minimum; control.max = maximum; }
    else control.maxLength = 100;
    control.addEventListener("input", () => {
      update(type === "number" ? Number(control.value) : control.value);
      changed();
    });
    return control;
  }
  function move(index, target) {
    if (busy || !ready || index === target || target < 0 || target >= filters.length) return;
    filters.splice(target, 0, filters.splice(index, 1)[0]);
    renderBlocks(); changed();
    el("blocks").children[target].querySelector("button")?.focus();
  }
  function renderBlocks() {
    el("blocks").replaceChildren();
    el("no-filters").hidden = filters.length > 0;
    filters.forEach((block, index) => {
      const card = node("section", undefined, el("blocks"));
      card.className = "statistics-block";
      const title = node("h3", `${index + 1} · ${filterText(block.type)}`, card);
      title.id = `statistics-block-title-${index}`;
      card.setAttribute("aria-labelledby", title.id);
      const actions = node("div", undefined, card); actions.className = "statistics-actions";
      const handle = node("button", filterText(block.type), actions);
      handle.type = "button"; handle.draggable = true;
      handle.setAttribute("aria-describedby", "statistics-drag-help");
      handle.addEventListener("dragstart", (event) => {
        if (busy || !ready) { event.preventDefault(); return; }
        event.dataTransfer.setData(dragType, `move:${index}`);
        event.dataTransfer.effectAllowed = "move";
      });
      for (const offset of [-1, 1]) {
        const button = node("button", text(offset < 0 ? "move_up" : "move_down"), actions);
        button.type = "button"; button.dataset.move = offset; button.dataset.index = index;
        button.addEventListener("click", () => move(index, index + offset));
      }
      const remove = node("button", text("remove"), actions); remove.type = "button";
      remove.addEventListener("click", () => {
        if (busy) return;
        filters.splice(index, 1); renderBlocks(); changed();
        document.querySelector(`[data-filter="${block.type}"]`).focus();
      });
      if (block.type === "charts") {
        const label = node("label", text("charts"), card);
        const select = node("select", undefined, label);
        select.multiple = true; select.required = true;
        for (const [id, name] of charts) {
          const option = node("option", name, select); option.value = id; option.selected = block.ids.includes(id);
        }
        node("p", text("chart_help"), card);
        select.addEventListener("change", () => {
          block.ids = [...select.selectedOptions].map((option) => option.value); changed();
        });
      } else if (["years", "positions"].includes(block.type)) {
        const controls = node("div", undefined, card); controls.className = "statistics-controls";
        const [minimum, maximum] = block.type === "years" ? [1900, 9999] : [1, 10000];
        for (const side of ["min", "max"]) input(
          side === "min" ? "minimum" : "maximum", controls, "number", block[side],
          (value) => { block[side] = value; }, minimum, maximum,
        );
      } else input(`${block.type}_filter`, card, "text", block.value, (value) => { block.value = value; });
      card.addEventListener("drop", (event) => {
        const data = event.dataTransfer.getData(dragType);
        if (!/^move:\d+$/.test(data)) return;
        event.preventDefault(); event.stopPropagation();
        const from = Number(data.split(":")[1]);
        if (from < filters.length) move(from, index);
      });
    });
    lock(false);
  }
  function add(kind) {
    if (busy || !ready || !kinds.includes(kind) || filters.some((block) => block.type === kind)) return;
    const block = { type: kind };
    if (kind === "charts") block.ids = [charts.keys().next().value];
    else if (kind === "years") {
      block.min = Math.min(...sources.map((source) => Math.floor(source.first / 100)));
      block.max = Math.max(...sources.map((source) => Math.floor(source.last / 100)));
    } else if (kind === "positions") { block.min = 1; block.max = 100; }
    else block.value = "";
    filters.push(block); renderBlocks(); changed();
    el("blocks").lastElementChild.querySelector("input, select")?.focus();
  }
  document.querySelectorAll("[data-filter]").forEach((button) => {
    button.addEventListener("click", () => add(button.dataset.filter));
    button.addEventListener("dragstart", (event) => {
      if (busy || !ready || button.disabled) { event.preventDefault(); return; }
      event.dataTransfer.setData(dragType, `add:${button.dataset.filter}`);
      event.dataTransfer.effectAllowed = "copy";
    });
  });
  el("drop").addEventListener("dragover", (event) => {
    if (!busy && ready && [...event.dataTransfer.types].includes(dragType)) event.preventDefault();
  });
  el("drop").addEventListener("drop", (event) => {
    event.preventDefault();
    const [action, value] = event.dataTransfer.getData(dragType).split(":");
    if (action === "add") add(value);
    else if (action === "move" && /^\d+$/.test(value) && Number(value) < filters.length) {
      move(Number(value), filters.length - 1);
    }
  });
  function valid() {
    if (!el("form").reportValidity()) return false;
    if (filters.some((block) => ["years", "positions"].includes(block.type) && block.min > block.max)) {
      el("status").textContent = text("range"); return false;
    }
    if (filters.some((block) => ["artist", "genre"].includes(block.type) && !block.value.trim())) {
      el("status").textContent = text("definition"); return false;
    }
    if (filters.some((block) => block.type === "charts" && block.ids.length > 100)) {
      el("status").textContent = text("definition"); return false;
    }
    return true;
  }
  function render(result) {
    el("result").hidden = false;
    el("result-summary").textContent = text(result.definition.metric) + " · " +
      ["total", "tracks", "artists", "editions", "charts", "annual_editions", "weekly_editions"]
        .map((field) => `${text(field === "artists" ? "distinct_artists" : field)}: ${format.format(result[field])}`).join(" · ");
    summary(el("result-filters"), result.definition.filters);
    el("coverage").textContent = `${text("coverage")}: ${format.format(result.known_genres)} / ${format.format(result.total)}`;
    el("truncated").textContent = `${text("displayed")}: ${result.rows.length} / ${result.groups}`;
    el("empty").hidden = !result.empty;
    el("table").replaceChildren(); el("graph").replaceChildren();
    if (!result.empty) {
      const metric = result.definition.metric;
      const genre = metric === "genres";
      const columns = genre ? ["genre", "count", "share_pct"] : {
        artist_tracks: ["artist", "tracks", "count", "best", "charts", "chart_names", "share_pct"],
        artist_peak: ["artist", "best", "count", "tracks", "charts", "chart_names", "share_pct"],
        top_tracks: ["label", "count", "best", "editions", "charts", "chart_names", "share_pct"],
        by_year: ["label", "count", "artists", "tracks", "editions", "charts", "best", "share_pct"],
        by_chart: ["label", "count", "artists", "tracks", "editions", "best", "share_pct"],
      }[metric] || ["artist", "count", "tracks", "editions", "charts", "chart_names", "share_pct"];
      const heading = (column) => column === "label" ? text(`col_${metric}`)
        : column === "artists" ? text("distinct_artists") : text(column);
      const table = node("table", undefined, el("table"));
      node("caption", text(result.definition.metric), table);
      const head = node("tr", undefined, node("thead", undefined, table));
      for (const column of columns) node("th", heading(column), head).scope = "col";
      const body = node("tbody", undefined, table);
      for (const row of result.rows) {
        const tr = node("tr", undefined, body);
        for (const column of columns) {
          const value = row[column];
          node("td", value === null ? text("unknown") :
            Array.isArray(value) ? value.join(" / ") : typeof value === "number" ? format.format(value) : value, tr);
        }
      }
      if (result.definition.presentation === "both") {
        const field = genre ? "share_pct" : { cross_charts: "charts", artist_tracks: "tracks" }[metric] || "count";
        const maximum = genre ? 100 : Math.max(1, ...result.rows.map((row) => row[field]));
        for (const row of result.rows) {
          const bar = node("div", undefined, el("graph"));
          node("span", `${row.label || row.artist || row.genre || text("unknown")} · ${text(field)}: ${format.format(row[field])}`, bar)
            .className = "statistics-bar-label";
          const track = node("div", undefined, bar); track.className = "statistics-bar-track"; track.setAttribute("aria-hidden", "true");
          const fill = node("div", undefined, track); fill.className = "statistics-bar-fill";
          fill.style.width = `${100 * row[field] / maximum}%`;
        }
      }
    }
    el("result-title").focus({ preventScroll: true });
    el("result").scrollIntoView({ block: "start", behavior: "auto" });
  }
  el("metric").addEventListener("change", () => { metricChanged(); changed(); });
  for (const name of ["limit", "presentation"]) el(name).addEventListener("change", changed);
  el("limit").addEventListener("input", changed);
  el("form").addEventListener("submit", async (event) => {
    event.preventDefault();
    if (busy || !ready || !valid()) return;
    const d = definition();
    changed(); lock(true); el("status").textContent = text("loading");
    try { render(await api("run", "POST", d)); el("status").textContent = ""; }
    catch (error) { el("status").textContent = errorText(error); }
    finally { lock(false); }
  });
  async function refreshSaved(selected = "") {
    saved = await api("saved");
    el("saved-list").replaceChildren();
    node("option", text("choose"), el("saved-list")).value = "";
    for (const item of saved) node("option", item.name, el("saved-list")).value = item.id;
    el("saved-list").value = selected;
    selectionChanged();
  }
  el("saved-list").addEventListener("change", selectionChanged);
  el("load").addEventListener("click", () => {
    if (busy || !ready) return;
    const item = saved.find((entry) => entry.id === el("saved-list").value);
    if (!item) return;
    if (item.definition.filters.some((block) => block.type === "charts" && block.ids.some((id) => !charts.has(id)))) {
      el("save-status").textContent = text("source_error"); return;
    }
    loadedId = item.id; filters = structuredClone(item.definition.filters);
    el("name").value = item.name; el("metric").value = item.definition.metric;
    el("limit").value = item.definition.limit; el("presentation").value = item.definition.presentation;
    metricChanged(); renderBlocks(); changed();
    el("save-status").textContent = text("loaded");
    el("metric").focus();
  });
  async function save(update) {
    if (busy || !ready || !valid() || !el("name").reportValidity() || (update && !loadedId)) return;
    const value = { name: el("name").value, definition: definition() };
    lock(true); el("save-status").textContent = text("loading");
    try {
      loadedId = await api(update ? `saved/${loadedId}` : "saved", update ? "PUT" : "POST", value);
      await refreshSaved(loadedId);
      el("save-status").textContent = text("saved_ok");
    } catch (error) { el("save-status").textContent = errorText(error); }
    finally { lock(false); }
  }
  el("save-form").addEventListener("submit", (event) => { event.preventDefault(); save(false); });
  el("update").addEventListener("click", () => save(true));
  el("delete").addEventListener("click", async () => {
    const id = el("saved-list").value;
    if (busy || !id || !window.confirm(text("confirm_delete"))) return;
    lock(true); el("save-status").textContent = text("loading");
    try {
      await api(`saved/${id}`, "DELETE");
      if (loadedId === id) loadedId = "";
      await refreshSaved(); el("save-status").textContent = text("deleted");
    } catch (error) { el("save-status").textContent = errorText(error); }
    finally { lock(false); }
  });
  metricChanged(); summary(el("filter-summary"), filters);
  Promise.all([api("sources"), refreshSaved()]).then(([items]) => {
    sources = items; charts = new Map(items.map((item) => [item.id, item.name]));
    ready = charts.size > 0;
    lock(false); el("status").textContent = ready ? "" : text("no_sources");
  }).catch((error) => { lock(false); el("status").textContent = errorText(error); });
})();
