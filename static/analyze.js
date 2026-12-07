"use strict";

(() => {
  const el = (id) => document.getElementById(`analysis-${id}`);
  const strings = el("copy").dataset;
  const text = (name) => strings[name.replace(/_([a-z])/g, (_, letter) => letter.toUpperCase())] || name;
  const errorText = (error) => {
    const code = ({ source: "source_error", name: "definition" })[error.message] || error.message;
    return text(code) === code ? text("failed") : text(code);
  };
  let sources = [], saved = [], step = 0, loadedId = "", busy = false, ready = false;
  let chosen = new Map(), searchRevision = 0, report = null, view = null;
  const stages = [...document.querySelectorAll("[data-step]")];
  const panels = [...document.querySelectorAll("[data-panel]")];
  const status = (name) => { el("status").textContent = name ? text(name) : ""; };
  function node(tag, content, parent) {
    const element = document.createElement(tag);
    if (content !== undefined) element.textContent = content;
    parent?.append(element);
    return element;
  }
  async function api(path, method = "GET", value) {
    const response = await fetch(`/api/analyze/${path}`, {
      method, headers: { "Content-Type": "application/json" },
      ...(value === undefined ? {} : { body: JSON.stringify(value) }),
    });
    const result = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(result.error || "failed");
    return result;
  }
  function showStep(index, focus = true) {
    step = index;
    panels.forEach((panel, i) => { panel.hidden = i !== index; });
    stages.forEach((button, i) => {
      if (i === index) button.setAttribute("aria-current", "step");
      else button.removeAttribute("aria-current");
    });
    el("back").disabled = index === 0 || busy;
    el("next").hidden = index === 3;
    el("run").hidden = index !== 3;
    if (focus) panels[index].querySelector("select, input, button")?.focus();
  }
  function source() { return sources.find((s) => `${s.id}:${s.cadence}` === el("source").value); }
  function sourceChanged(reset = true) {
    const item = source();
    const weekly = item?.cadence === "weekly";
    document.querySelectorAll(".analysis-week").forEach((label) => { label.hidden = !weekly; });
    for (const side of ["start", "end"]) {
      el(`${side}-week`).required = weekly;
      el(`${side}-week`).disabled = !weekly;
      if (reset && item) {
        const bound = side === "start" ? item.first : item.last;
        el(`${side}-year`).value = Math.floor(bound / 100);
        el(`${side}-week`).value = bound % 100 || 1;
      }
    }
    if (reset) { chosen.clear(); renderChosen(); }
    searchRevision++;
    el("track-results").replaceChildren();
    el("track-status").textContent = "";
  }
  function calculationChanged() {
    const calculation = el("calculation").value;
    el("calculation-help").textContent = text(`${calculation}_help`) +
      (calculation === "report" ? ` ${text("rep_report_help")}` : "");
    el("track-controls").hidden = calculation !== "evolution";
    el("top-control").hidden = calculation === "evolution";
    el("threshold-control").hidden = !["stability", "report"].includes(calculation);
    el("limit-control").hidden = !["movement", "artists", "report"].includes(calculation);
    for (const [name, defaultValue] of [["top", 25], ["threshold", 2], ["limit", 10]]) {
      const control = el(name), inactive = el(`${name}-control`).hidden;
      // An invalid value from a previously visible setting must not trap focus in a hidden field.
      if (inactive && !control.checkValidity()) control.value = defaultValue;
      control.disabled = busy || inactive;
    }
  }
  function definition() {
    const item = source();
    if (!item) throw new Error("source");
    const bound = (side) => ({ year: Number(el(`${side}-year`).value),
      week: item.cadence === "weekly" ? Number(el(`${side}-week`).value) : 0 });
    return { version: 1, chart_id: item.id, cadence: item.cadence, start: bound("start"), end: bound("end"),
      calculation: el("calculation").value, top_n: Number(el("top").value),
      threshold: Number(el("threshold").value), limit: Number(el("limit").value),
      track_ids: el("calculation").value === "evolution" ? [...chosen.keys()] : [],
      presentation: el("presentation").value };
  }
  function validPanel(index) {
    for (const control of panels[index].querySelectorAll("input, select")) {
      if (control.closest(".analysis-quick")) continue;
      if (!control.checkValidity()) { showStep(index); control.reportValidity(); return false; }
    }
    if (index === 2 && el("calculation").value === "evolution" && !chosen.size) {
      showStep(2); status("tracks"); return false;
    }
    return true;
  }
  function valid() {
    for (let index = 0; index < 4; index++) if (!validPanel(index)) return false;
    return true;
  }
  function changed() { el("result").hidden = true; report = null; view = null; status(""); }
  function locking(value) {
    busy = value;
    el("form").setAttribute("aria-busy", String(value));
    // Freeze all controls while computing/saving; responses never describe a changed definition.
    document.querySelectorAll(".analysis input, .analysis select, .analysis button").forEach((control) => {
      if (!control.closest(".analysis-unavailable")) control.disabled = value;
    });
    if (!value) {
      el("source").disabled = !ready;
      el("next").disabled = !ready;
      el("run").disabled = !ready;
      el("save").disabled = !ready;
      el("update").disabled = !ready || !loadedId;
      el("back").disabled = step === 0;
      for (const side of ["start", "end"]) el(`${side}-week`).disabled = source()?.cadence !== "weekly";
      calculationChanged();
      savedSelection();
    }
  }
  for (const button of stages) button.addEventListener("click", () => showStep(Number(button.dataset.step)));
  el("back").addEventListener("click", () => showStep(step - 1));
  el("next").addEventListener("click", () => { if (validPanel(step)) showStep(step + 1); });
  el("source").addEventListener("change", () => sourceChanged());
  el("calculation").addEventListener("change", calculationChanged);
  el("form").addEventListener("input", changed);
  el("form").addEventListener("change", changed);
  function preset(calculation) {
    if (busy || !ready) return;
    el("calculation").value = calculation;
    el("top").value = calculation === "report" ? 100 : 25; el("threshold").value = 2; el("limit").value = 10;
    loadedId = ""; el("name").value = text(calculation); el("update").disabled = true;
    calculationChanged(); changed(); showStep(0);
    status("preset_ready");
  }
  document.querySelectorAll("[data-calculation]").forEach((button) => {
    button.addEventListener("click", () => preset(button.dataset.calculation));
    button.addEventListener("dragstart", (event) => {
      if (busy || !ready) return event.preventDefault();
      event.dataTransfer.setData("text/plain", button.dataset.calculation);
      event.dataTransfer.effectAllowed = "copy";
    });
  });
  el("drop").addEventListener("dragover", (event) => {
    if (!busy && ready) { event.preventDefault(); event.dataTransfer.dropEffect = "copy"; }
  });
  el("drop").addEventListener("drop", (event) => {
    event.preventDefault();
    const calculation = event.dataTransfer.getData("text/plain");
    if (["report", "stability", "evolution", "movement", "artists"].includes(calculation)) preset(calculation);
  });
  function renderChosen() {
    el("selected").replaceChildren();
    for (const [id, track] of chosen) {
      const button = node("button", `${track.artist} — ${track.title} · ${text("remove_track")}`, el("selected"));
      button.type = "button";
      button.addEventListener("click", () => {
        chosen.delete(id); renderChosen(); el("track-results").replaceChildren(); changed();
        el("track-query").focus();
      });
    }
  }
  el("track-search").addEventListener("click", async () => {
    const query = el("track-query").value.trim(), item = source(), revision = ++searchRevision;
    if (!query || !item) { el("track-status").textContent = text("query_required"); return; }
    el("track-search").disabled = true; el("track-status").textContent = text("loading");
    try {
      const tracks = await api(`tracks?chart_id=${item.id}&q=${encodeURIComponent(query)}`);
      if (revision !== searchRevision) return;
      el("track-results").replaceChildren();
      for (const track of tracks) {
        const button = node("button", `${track.artist} — ${track.title}`, el("track-results"));
        button.type = "button"; button.setAttribute("aria-pressed", String(chosen.has(track.id)));
        button.addEventListener("click", () => {
          if (chosen.has(track.id)) chosen.delete(track.id);
          else if (chosen.size < 10) chosen.set(track.id, track);
          else { el("track-status").textContent = text("tracks"); return; }
          button.setAttribute("aria-pressed", String(chosen.has(track.id))); renderChosen(); changed();
        });
      }
      el("track-status").textContent = text(tracks.length ? "search_limit" : "no_tracks");
    } catch (error) { if (revision === searchRevision) el("track-status").textContent = errorText(error); }
    finally { el("track-search").disabled = busy; }
  });
  // Native Enter in the search field searches instead of submitting a hidden wizard stage.
  el("track-query").addEventListener("keydown", (event) => {
    if (event.key === "Enter") { event.preventDefault(); el("track-search").click(); }
  });
  const columnSets = {
    stability: ["from", "to", "missing", "baseline", "unchanged", "near_same", "moved", "retained",
      "stability_pct", "entered_top", "left_top", "left_top_still_chart", "left_chart"],
    evolution: ["edition", "artist", "title", "position", "missing"],
    movement: ["from", "to", "missing", "artist", "title", "before", "after", "change"],
    artists: ["edition", "artist", "count", "total", "share_pct", "missing"],
  };
  function render(result) {
    el("result").hidden = false;
    el("result-summary").textContent = `${result.chart} · ${text(result.definition.calculation)} · ` +
      `${result.definition.start.year}${result.definition.cadence === "weekly" ? "-W" + result.definition.start.week : ""} → ` +
      `${result.definition.end.year}${result.definition.cadence === "weekly" ? "-W" + result.definition.end.week : ""} · ` +
      `${result.editions.length} ${text("editions")}`;
    el("gaps").replaceChildren();
    for (const gap of result.gaps) node("li", `${gap.from} → ${gap.to}: ${gap.missing} ${text("missing")}`, el("gaps"));
    for (const gap of result.boundary_gaps) node("li", `${text(gap.side)}: ${gap.missing} ${text("missing")}`, el("gaps"));
    el("empty").hidden = !result.empty;
    el("table").replaceChildren(); el("graph").replaceChildren(); el("graph-note").hidden = true;
    const isReport = result.definition.calculation === "report";
    el("export").hidden = result.empty;
    document.querySelectorAll("[data-report-only]").forEach((button) => { button.hidden = !isReport; });
    el("export-share").hidden = !isReport || typeof navigator.share !== "function";
    el("report").hidden = true; el("export-status").textContent = "";
    el("graph").hidden = el("table").hidden = isReport;
    report = null; view = result.empty ? null : { result, doc: () => plainDocument(result) };
    if (isReport && !result.empty) {
      report = window.AnalysisReport.render(result, reportText, el("report"), result.definition.presentation === "both");
      report.result = result; view.doc = report.doc;
    } else if (!result.empty) {
      const table = node("table", undefined, el("table"));
      node("caption", `${text("results")} · ${text(result.definition.calculation)}`, table);
      const head = node("tr", undefined, node("thead", undefined, table));
      const columns = columnSets[result.definition.calculation];
      for (const column of columns) node("th", text(column), head).scope = "col";
      const tbody = node("tbody", undefined, table);
      for (const row of result.rows) {
        const tr = node("tr", undefined, tbody);
        for (const column of columns) node("td", row[column] === null ? text("not_observed") : String(row[column]), tr);
      }
      if (result.definition.presentation === "both") graph(result);
    }
    el("result").scrollIntoView({ behavior: "auto", block: "start" });
    el("result-title").focus({ preventScroll: true });
  }
  const accents = { rose: "#b11f4b", blue: "#075985", amber: "#855000" };
  // PDF pages are always white paper, so they use the light variant of the chosen accent colour.
  const accentColor = () => accents[document.documentElement.dataset.accent] || accents.rose;
  // A copy of the on-screen graph with explicit light-theme colours (the page styles do not travel with it).
  function standaloneGraph(source) {
    const clone = source.cloneNode(true);
    for (const [name, value] of Object.entries({ xmlns: "http://www.w3.org/2000/svg", width: 800, height: 360,
      "font-family": "system-ui, -apple-system, 'Segoe UI', Roboto, Arial, sans-serif", "font-size": 12 })) {
      clone.setAttribute(name, String(value));
    }
    clone.querySelectorAll("text").forEach((item) => item.setAttribute("fill", "#261a1e"));
    clone.querySelectorAll(".analysis-grid").forEach((item) => item.setAttribute("stroke", "#e3dbdd"));
    clone.querySelectorAll("line.analysis-line").forEach((item) => { item.setAttribute("stroke", accentColor()); item.setAttribute("stroke-width", "2"); });
    clone.querySelectorAll(".analysis-dot").forEach((item) => item.setAttribute("fill", accentColor()));
    return clone;
  }
  // Document description for the PDF writer for the classic analyses (stability, evolution, movement, artists).
  function plainDocument(result) {
    const type = result.definition.calculation, columns = columnSets[type];
    const blocks = [];
    const drawn = el("graph").querySelector("svg");
    if (drawn && result.definition.presentation === "both") {
      blocks.push({ type: "chart", title: text(type), note: text("graph_details"), svg: standaloneGraph(drawn) });
    }
    blocks.push({
      type: "table", title: `${text("results")} · ${text(type)}`, columns: columns.map((column) => text(column)),
      rows: result.rows.map((row) => columns.map((column) => (row[column] === null ? text("not_observed") : String(row[column])))),
    });
    const gaps = [...result.gaps.map((gap) => `${gap.from} → ${gap.to}: ${gap.missing} ${text("missing")}`),
      ...result.boundary_gaps.map((gap) => `${text(gap.side)}: ${gap.missing} ${text("missing")}`)];
    return {
      title: `${result.chart} · ${text(type)}`, subtitle: el("result-summary").textContent, brand: "HitRadar",
      kpis: [], findings: [], notes: [text("observed"), ...gaps], blocks, footer: text("rep_footer"),
      pageLabel: text("rep_pdf_page"), truncated: text("rep_pdf_truncated"),
    };
  }
  // Report copy with {placeholders}: the report module fills them itself.
  const reportText = (key) => text(key);
  function svgNode(tag, attributes, parent, content) {
    const child = document.createElementNS("http://www.w3.org/2000/svg", tag);
    for (const [name, value] of Object.entries(attributes)) child.setAttribute(name, value);
    if (content !== undefined) child.textContent = content;
    parent.append(child); return child;
  }
  function graph(result) {
    const type = result.definition.calculation;
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("viewBox", "0 0 800 360"); svg.setAttribute("role", "img");
    svg.setAttribute("aria-label", `${text(type)}. ${text("graph_details")}`);
    el("graph").append(svg);
    svgNode("title", {}, svg, text(type));
    const left = 65, right = 775, top = 35, bottom = 280;
    if (type === "evolution" || type === "stability") {
      const labels = type === "evolution" ? result.editions.map((e) => e.label) : result.rows.map((r) => r.to);
      const max = type === "evolution" ? Math.max(2, ...result.rows.map((r) => r.position || 1)) : 100;
      const minimum = type === "evolution" ? 1 : 0;
      const x = (i) => labels.length === 1 ? (left + right) / 2 : left + i * (right - left) / (labels.length - 1);
      const y = (value) => type === "evolution" ? top + (value - 1) * (bottom - top) / (max - 1) : bottom - value * (bottom - top) / 100;
      for (const value of [minimum, Math.round((max + minimum) / 2), max]) {
        svgNode("line", { x1: left, x2: right, y1: y(value), y2: y(value), class: "analysis-grid" }, svg);
        svgNode("text", { x: left - 8, y: y(value) + 4, "text-anchor": "end" }, svg, value);
      }
      const ids = type === "evolution" ? result.series.map((s) => s.id) : ["stability"];
      ids.forEach((id, seriesIndex) => {
        const rows = type === "evolution" ? result.rows.filter((r) => r.track_id === id) : result.rows;
        let previous = null;
        rows.forEach((row, index) => {
          const value = type === "evolution" ? row.position : row.stability_pct;
          if (value === null) { previous = null; return; }
          const point = { x: x(index), y: y(value) };
          const dash = ["", "7 3", "2 3", "10 3 2 3"][seriesIndex % 4];
          if (previous && !row.missing) svgNode("line", {
            x1: previous.x, y1: previous.y, x2: point.x, y2: point.y,
            class: "analysis-line", "stroke-dasharray": dash,
          }, svg);
          const dot = svgNode("circle", { cx: point.x, cy: point.y, r: 3 + seriesIndex % 3, class: "analysis-dot" }, svg);
          svgNode("title", {}, dot, `${row.artist || text("stability")}${row.title ? " — " + row.title : ""}: ${labels[index]} · ${value}`);
          previous = point;
        });
      });
      for (const i of [...new Set([0, Math.floor((labels.length - 1) / 2), labels.length - 1])]) {
        svgNode("text", { x: x(i), y: bottom + 25, "text-anchor": "middle" }, svg, labels[i]);
      }
      svgNode("text", { x: left, y: 18 }, svg, text(type === "evolution" ? "rank_axis" : "stability_axis"));
      if (type === "evolution") {
        const legend = node("ul", undefined, el("graph"));
        result.series.forEach((track, index) => node("li", `${index + 1} · ${track.artist} — ${track.title}`, legend));
        // Direct numeric labels link each series to its textual legend without color dependence.
        ids.forEach((id, index) => {
          const first = result.rows.filter((row) => row.track_id === id).findIndex((row) => row.position !== null);
          if (first >= 0) {
            const row = result.rows.filter((r) => r.track_id === id)[first];
            svgNode("text", { x: x(first) + 5, y: y(row.position) - 5 }, svg, index + 1);
          }
        });
      }
    } else {
      const rows = result.rows.slice(0, 12);
      el("graph-note").hidden = result.rows.length <= 12;
      const max = Math.max(1, ...rows.map((r) => Math.abs(type === "movement" ? r.change : r.count)));
      const zero = type === "movement" ? 530 : 340;
      svgNode("line", { x1: zero, x2: zero, y1: top, y2: bottom + 15, class: "analysis-grid" }, svg);
      rows.forEach((row, index) => {
        const value = type === "movement" ? row.change : row.count, y = top + index * 20;
        const width = Math.abs(value) / max * (type === "movement" ? 180 : 360);
        const bar = svgNode("rect", { x: value < 0 ? zero - width : zero, y, width, height: 13, class: "analysis-dot" }, svg);
        const label = `${row.edition || row.to} · ${row.artist}${row.title ? " — " + row.title : ""}`;
        svgNode("title", {}, bar, `${label}: ${value}`);
        svgNode("text", { x: 8, y: y + 11 }, svg, label.length > 42 ? label.slice(0, 39) + "…" : label);
        svgNode("text", { x: 765, y: y + 11, "text-anchor": "end" }, svg, value > 0 && type === "movement" ? `+${value}` : value);
      });
      svgNode("text", { x: left, y: 18 }, svg, text(type === "movement" ? "movement_axis" : "count"));
    }
  }
  el("form").addEventListener("submit", async (event) => {
    event.preventDefault();
    if (busy || !ready || !valid()) return;
    changed(); locking(true); status("loading");
    try { render(await api("run", "POST", definition())); status(""); }
    catch (error) { el("status").textContent = errorText(error); }
    finally { locking(false); }
  });
  function savedSelection() {
    const selected = Boolean(el("saved-list").value);
    el("load").disabled = busy || !selected;
    el("delete").disabled = busy || !selected;
  }
  async function refreshSaved(selected = "") {
    saved = await api("saved"); el("saved-list").replaceChildren();
    const option = node("option", text("choose"), el("saved-list")); option.value = "";
    for (const item of saved) node("option", item.name, el("saved-list")).value = item.id;
    el("saved-list").value = selected; savedSelection();
  }
  el("saved-list").addEventListener("change", savedSelection);
  // Fills the builder from a definition; false when its chart source is not (or no longer) available.
  function applyDefinition(d, tracks = []) {
    if (!sources.some((s) => s.id === d.chart_id && s.cadence === d.cadence)) return false;
    el("source").value = `${d.chart_id}:${d.cadence}`; sourceChanged(false);
    for (const side of ["start", "end"]) {
      el(`${side}-year`).value = d[side].year; el(`${side}-week`).value = d[side].week || 1;
    }
    el("calculation").value = d.calculation; el("top").value = d.top_n;
    el("threshold").value = d.threshold; el("limit").value = d.limit; el("presentation").value = d.presentation;
    const metadata = new Map(tracks.map((track) => [track.id, track]));
    chosen = new Map(d.track_ids.map((id) => [id, metadata.get(id) || { artist: text("not_observed"), title: id.slice(0, 8) }]));
    renderChosen(); calculationChanged(); changed();
    return true;
  }
  el("load").addEventListener("click", () => {
    const item = saved.find((s) => s.id === el("saved-list").value);
    if (!item) return;
    if (!applyDefinition(item.definition, item.tracks)) {
      el("save-status").textContent = text("source_error"); return;
    }
    loadedId = item.id; el("name").value = item.name;
    showStep(0); el("update").disabled = false;
    el("save-status").textContent = text("loaded");
  });
  async function save(update) {
    if (busy || !ready || !valid() || !el("name").reportValidity()) return;
    const value = { name: el("name").value, definition: definition() };
    locking(true); el("save-status").textContent = text("loading");
    try {
      loadedId = await api(update ? `saved/${loadedId}` : "saved", update ? "PUT" : "POST", value);
      await refreshSaved(loadedId); el("save-status").textContent = text("saved_ok");
    } catch (error) { el("save-status").textContent = errorText(error); }
    finally { locking(false); }
  }
  el("save-form").addEventListener("submit", (event) => { event.preventDefault(); save(false); });
  el("update").addEventListener("click", () => save(true));
  el("delete").addEventListener("click", async () => {
    const id = el("saved-list").value;
    if (!id || !window.confirm(text("confirm_delete"))) return;
    locking(true);
    try {
      await api(`saved/${id}`, "DELETE");
      if (loadedId === id) loadedId = "";
      await refreshSaved(); el("save-status").textContent = text("deleted");
    } catch (error) { el("save-status").textContent = errorText(error); }
    finally { locking(false); }
  });
  el("last-apply").addEventListener("click", async () => {
    const item = source();
    if (busy || !ready || !item || !el("last-count").reportValidity()) return;
    locking(true); status("loading");
    try {
      const bounds = await api(`latest?chart_id=${item.id}&cadence=${item.cadence}&count=${el("last-count").value}`);
      for (const side of ["start", "end"]) {
        el(`${side}-year`).value = bounds[side].year; el(`${side}-week`).value = bounds[side].week || 1;
      }
      changed();
      el("status").textContent = reportMessage("rep_last_done", { n: bounds.editions });
    } catch (error) { el("status").textContent = errorText(error); }
    finally { locking(false); }
  });
  el("last-count").addEventListener("keydown", (event) => {
    if (event.key === "Enter") { event.preventDefault(); el("last-apply").click(); }
  });
  const reportMessage = (key, values) => window.AnalysisReport.fmt(text(key), values);

  // Export and share. Everything is produced in the browser from the result that is on screen.
  const exportStatus = (key) => { el("export-status").textContent = key ? text(key) : ""; };
  function download(blob, filename) {
    const url = URL.createObjectURL(blob), link = document.createElement("a");
    link.href = url; link.download = filename; document.body.append(link); link.click(); link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 2000);
  }
  function baseName() {
    const labels = view.result.editions.map((edition) => edition.label);
    const slug = view.result.chart.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "").slice(0, 40) || "chart";
    return `hitradar-${slug}-${labels[0]}-${labels.at(-1)}`;
  }
  async function exporting(action, done) {
    if (!view) return;
    exportStatus("");
    try { await action(); exportStatus(done); }
    catch (error) { if (error?.name !== "AbortError") exportStatus("rep_export_failed"); }
  }
  function shareLink() {
    const url = new URL(location.href);
    url.hash = `r=${btoa(JSON.stringify(report.result.definition)).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "")}`;
    return url.toString();
  }
  el("export-pdf").addEventListener("click", () => exporting(async () => {
    exportStatus("rep_pdf_busy");
    download(await window.AnalysisPdf.build(view.doc(), accentColor()), `${baseName()}.pdf`);
  }, "rep_pdf_ok"));
  el("export-png").addEventListener("click", () => exporting(async () => download(await report.png(), `${baseName()}.png`)));
  el("export-svg").addEventListener("click", () => exporting(() => download(report.svg(), `${baseName()}.svg`)));
  el("export-json").addEventListener("click", () => exporting(() => download(report.json(), `${baseName()}.json`)));
  el("export-csv").addEventListener("click", () => exporting(() => download(report.csv(), `${baseName()}.csv`)));
  el("export-print").addEventListener("click", () => exporting(() => window.print()));
  el("export-copy").addEventListener("click", () => exporting(() => navigator.clipboard.writeText(report.text()), "rep_copy_ok"));
  el("export-link").addEventListener("click", () => exporting(() => navigator.clipboard.writeText(shareLink()), "rep_link_ok"));
  el("export-share").addEventListener("click", () => exporting(async () => {
    const data = { title: report.result.chart, text: report.text(), url: shareLink() };
    const file = new File([await report.png()], `${baseName()}.png`, { type: "image/png" });
    if (navigator.canShare?.({ files: [file] })) data.files = [file];
    await navigator.share(data);
  }, "rep_share_ok"));
  window.addEventListener("beforeprint", () => report?.redraw(true));
  window.addEventListener("afterprint", () => report?.redraw(false));
  new MutationObserver(() => report?.redraw(false))
    .observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme", "data-accent"] });
  // A shared link carries only the definition; opening it signs in as usual and runs it on local data.
  function openSharedLink() {
    const match = /^#r=([A-Za-z0-9_-]+)$/.exec(location.hash);
    if (!match || !ready) return;
    try {
      const raw = atob(match[1].replace(/-/g, "+").replace(/_/g, "/"));
      const definition = JSON.parse(raw);
      if (!definition || typeof definition !== "object" || !definition.start || !definition.end
        || !Array.isArray(definition.track_ids) || !applyDefinition(definition)) throw new Error("link");
      showStep(3, false); el("form").requestSubmit();
    } catch (error) { el("status").textContent = text("rep_link_failed"); }
  }

  calculationChanged(); showStep(0, false);
  Promise.all([api("sources"), refreshSaved()]).then(([items]) => {
    sources = items; ready = sources.length > 0;
    for (const item of sources) {
      const cadence = item.calendar === "publisher" ? text("publisher") : text(item.cadence);
      node("option", `${item.name} · ${cadence} · ${item.editions} ${text("editions")}`, el("source")).value = `${item.id}:${item.cadence}`;
    }
    sourceChanged(); locking(false); status(ready ? "" : "no_sources");
    openSharedLink();
  }).catch((error) => { locking(false); el("status").textContent = errorText(error); });
})();
