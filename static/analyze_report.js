"use strict";

// Automatic chart report: a graphical dashboard, a shareable poster and plain-data exports.
// Everything is drawn locally as SVG from the bounded server result; no libraries, no external requests.
(() => {
  const NS = "http://www.w3.org/2000/svg";
  const FONT = "system-ui, -apple-system, 'Segoe UI', Roboto, 'Helvetica Neue', Arial, sans-serif";
  const LIGHT = {
    ink: "#261a1e", muted: "#6b5f64", grid: "#e3dbdd", surface: "#ffffff", panel: "#f3eeed",
    accent: "#b11f4b", rise: "#1f6fb2", fall: "#c75b12", steady: "#8a8a93", onAccent: "#ffffff",
  };
  const DARK = {
    ink: "#ececee", muted: "#a5a5ad", grid: "#3a3a3e", surface: "#1c1c1e", panel: "#262628",
    accent: "#ff8fab", rise: "#6cb6ff", fall: "#ffa766", steady: "#9a9aa3", onAccent: "#2a0611",
  };

  function currentTheme() {
    const root = document.documentElement;
    const base = root.dataset.theme === "dark" ? DARK : LIGHT;
    const primary = getComputedStyle(root).getPropertyValue("--primary").trim();
    return { ...base, accent: /^#[0-9a-f]{3,8}$/i.test(primary) ? primary : base.accent };
  }

  const fmt = (template, values) => String(template).replace(/\{(\w+)\}/g, (_, name) => values[name] ?? "");
  const clip = (value, max) => (value.length > max ? `${value.slice(0, max - 1)}…` : value);
  const number = (value) => new Intl.NumberFormat(document.documentElement.lang || undefined).format(value);
  const signed = (value) => (value > 0 ? `+${value}` : String(value));
  const name = (row) => `${row.artist} — ${row.title}`;

  function svgNode(tag, attributes, parent, content) {
    const element = document.createElementNS(NS, tag);
    for (const [key, value] of Object.entries(attributes)) element.setAttribute(key, String(value));
    if (content !== undefined) element.textContent = content;
    parent?.append(element);
    return element;
  }
  function htmlNode(tag, content, parent, className) {
    const element = document.createElement(tag);
    if (content !== undefined) element.textContent = content;
    if (className) element.className = className;
    parent?.append(element);
    return element;
  }
  function chartRoot(width, height, label) {
    const root = document.createElementNS(NS, "svg");
    for (const [key, value] of Object.entries({
      xmlns: NS, viewBox: `0 0 ${width} ${height}`, width, height, role: "img", "aria-label": label,
      "font-family": FONT, "font-size": 13,
    })) root.setAttribute(key, String(value));
    return { root, width, height };
  }
  function words(root, theme, x, y, value, extra = {}) {
    return svgNode("text", { x, y, fill: theme.ink, ...extra }, root, value);
  }
  function emptyChart(label, message, theme) {
    const chart = chartRoot(600, 70, label);
    words(chart.root, theme, 300, 40, message, { "text-anchor": "middle", fill: theme.muted });
    return chart;
  }

  // ---- charts: each returns { root, width, height } and uses only the theme it is given -------------

  function distributionChart(report, t, theme, definition) {
    const label = t("rep_c_distribution");
    const d = report.distribution;
    if (!d.total) return emptyChart(label, t("rep_need_two"), theme);
    const rows = [
      ["▲", fmt(t("rep_big_rise"), { n: d.big }), d.big_rise, theme.rise],
      ["▲", t("rep_small_rise"), d.small_rise, theme.rise],
      ["▬", fmt(t("rep_steady"), { n: definition.threshold }), d.steady, theme.steady],
      ["▼", t("rep_small_fall"), d.small_fall, theme.fall],
      ["▼", fmt(t("rep_big_fall"), { n: d.big }), d.big_fall, theme.fall],
    ];
    const chart = chartRoot(600, 16 + rows.length * 40, label);
    const max = Math.max(1, ...rows.map((row) => row[2]));
    rows.forEach(([mark, text, count, color], index) => {
      const y = 12 + index * 40;
      words(chart.root, theme, 0, y + 19, `${mark} ${text}`);
      const width = Math.max(count ? 3 : 0, (count / max) * 250);
      svgNode("rect", { x: 200, y, width, height: 26, rx: 3, fill: color }, chart.root);
      words(chart.root, theme, 208 + width, y + 18, `${number(count)} · ${Math.round((100 * count) / d.total)}%`);
    });
    return chart;
  }

  function moversChart(report, t, theme) {
    const label = t("rep_c_movers");
    const rows = [...report.risers.slice(0, 6), ...report.fallers.slice(0, 6)];
    if (!rows.length) return emptyChart(label, t("rep_need_two"), theme);
    const chart = chartRoot(600, 30 + rows.length * 30, label);
    const zero = 345, scale = 105, max = Math.max(...rows.map((row) => Math.abs(row.change)));
    svgNode("rect", { x: 0, y: 5, width: 11, height: 11, fill: theme.rise }, chart.root);
    words(chart.root, theme, 17, 15, `▲ ${t("rep_legend_rise")}`, { fill: theme.muted });
    svgNode("rect", { x: 130, y: 5, width: 11, height: 11, fill: theme.fall }, chart.root);
    words(chart.root, theme, 147, 15, `▼ ${t("rep_legend_fall")}`, { fill: theme.muted });
    svgNode("line", { x1: zero, x2: zero, y1: 24, y2: chart.height, stroke: theme.grid }, chart.root);
    rows.forEach((row, index) => {
      const y = 28 + index * 30, width = (Math.abs(row.change) / max) * scale;
      words(chart.root, theme, 0, y + 15, clip(name(row), 34));
      svgNode("rect", {
        x: row.change > 0 ? zero : zero - width, y, width, height: 20, rx: 2,
        fill: row.change > 0 ? theme.rise : theme.fall,
      }, chart.root);
      words(chart.root, theme, 600, y + 15, `${signed(row.change)} · ${row.before}→${row.after}`, { "text-anchor": "end" });
    });
    return chart;
  }

  function steadinessChart(report, t, theme, definition) {
    const label = t("rep_c_steadiness");
    const points = report.steadiness;
    if (!points.length) return emptyChart(label, t("rep_need_two"), theme);
    const chart = chartRoot(600, 250, label), left = 44, right = 580, top = 20, bottom = 195;
    const x = (index) => (points.length === 1 ? (left + right) / 2 : left + (index * (right - left)) / (points.length - 1));
    const y = (value) => bottom - (value * (bottom - top)) / 100;
    for (const value of [0, 50, 100]) {
      svgNode("line", { x1: left, x2: right, y1: y(value), y2: y(value), stroke: theme.grid }, chart.root);
      words(chart.root, theme, left - 6, y(value) + 4, `${value}%`, { "text-anchor": "end", fill: theme.muted });
    }
    const values = points.map((point) => point.steady_pct).filter((value) => value !== null);
    if (values.length) {
      const average = values.reduce((sum, value) => sum + value, 0) / values.length;
      svgNode("line", {
        x1: left, x2: right, y1: y(average), y2: y(average), stroke: theme.accent, "stroke-dasharray": "5 4",
      }, chart.root);
      words(chart.root, theme, right, y(average) - 5, `Ø ${Math.round(average)}%`, { "text-anchor": "end", fill: theme.accent });
    }
    let previous = null;
    points.forEach((point, index) => {
      if (point.steady_pct === null) { previous = null; return; }
      const here = { x: x(index), y: y(point.steady_pct) };
      if (previous) svgNode("line", { x1: previous.x, y1: previous.y, x2: here.x, y2: here.y, stroke: theme.accent, "stroke-width": 2.5 }, chart.root);
      if (points.length <= 40) {
        const dot = svgNode("circle", { cx: here.x, cy: here.y, r: 4, fill: theme.accent }, chart.root);
        svgNode("title", {}, dot, `${point.from} → ${point.to}: ${point.steady_pct}%`);
      }
      previous = here;
    });
    words(chart.root, theme, left, bottom + 22, points[0].to, { fill: theme.muted });
    if (points.length > 1) words(chart.root, theme, right, bottom + 22, points.at(-1).to, { "text-anchor": "end", fill: theme.muted });
    words(chart.root, theme, left, bottom + 42, fmt(t("rep_c_steadiness_note"), { n: definition.threshold }), { fill: theme.muted, "font-size": 12 });
    return chart;
  }

  function churnChart(report, t, theme) {
    const label = t("rep_c_churn");
    const rows = report.churn;
    if (!rows.length) return emptyChart(label, t("rep_need_two"), theme);
    const chart = chartRoot(600, 250, label), left = 44, right = 580, middle = 120;
    const max = Math.max(1, ...rows.map((row) => Math.max(row.new, row.left)));
    const slot = (right - left) / rows.length, width = Math.max(2, Math.min(18, slot * 0.7));
    const high = (value) => (value / max) * 85;
    svgNode("rect", { x: 0, y: 4, width: 11, height: 11, fill: theme.accent }, chart.root);
    words(chart.root, theme, 17, 14, t("rep_legend_new"), { fill: theme.muted });
    svgNode("rect", { x: 130, y: 4, width: 11, height: 11, fill: theme.steady }, chart.root);
    words(chart.root, theme, 147, 14, t("rep_legend_left"), { fill: theme.muted });
    svgNode("line", { x1: left, x2: right, y1: middle, y2: middle, stroke: theme.grid }, chart.root);
    words(chart.root, theme, left - 6, middle - 78, `+${max}`, { "text-anchor": "end", fill: theme.muted });
    words(chart.root, theme, left - 6, middle + 92, `−${max}`, { "text-anchor": "end", fill: theme.muted });
    rows.forEach((row, index) => {
      const x = left + index * slot + (slot - width) / 2;
      const up = svgNode("rect", { x, y: middle - high(row.new), width, height: high(row.new), fill: theme.accent }, chart.root);
      svgNode("title", {}, up, `${row.edition}: +${row.new} / −${row.left}`);
      const down = svgNode("rect", { x, y: middle, width, height: high(row.left), fill: theme.steady }, chart.root);
      svgNode("title", {}, down, `${row.edition}: +${row.new} / −${row.left}`);
    });
    words(chart.root, theme, left, 232, rows[0].edition, { fill: theme.muted });
    if (rows.length > 1) words(chart.root, theme, right, 232, rows.at(-1).edition, { "text-anchor": "end", fill: theme.muted });
    return chart;
  }

  function longevityChart(report, t, theme) {
    const label = t("rep_c_longevity");
    const rows = report.longevity;
    if (!rows.length || rows.every((row) => !row.tracks)) return emptyChart(label, t("rep_need_two"), theme);
    const chart = chartRoot(600, 230, label), left = 44, right = 580, bottom = 180, top = 22;
    const max = Math.max(1, ...rows.map((row) => row.tracks));
    const slot = (right - left) / rows.length, width = Math.max(2, Math.min(34, slot * 0.8));
    svgNode("line", { x1: left, x2: right, y1: bottom, y2: bottom, stroke: theme.grid }, chart.root);
    words(chart.root, theme, left - 6, top + 4, number(max), { "text-anchor": "end", fill: theme.muted });
    words(chart.root, theme, left - 6, bottom + 4, "0", { "text-anchor": "end", fill: theme.muted });
    rows.forEach((row, index) => {
      const x = left + index * slot + (slot - width) / 2, height = (row.tracks / max) * (bottom - top);
      const bar = svgNode("rect", { x, y: bottom - height, width, height, fill: theme.accent }, chart.root);
      svgNode("title", {}, bar, `${row.editions} ${t("rep_kpi_editions")}: ${number(row.tracks)}`);
      if (rows.length <= 12 && row.tracks) words(chart.root, theme, x + width / 2, bottom - height - 4, number(row.tracks), { "text-anchor": "middle", "font-size": 11 });
      if (rows.length <= 12 || [0, rows.length - 1, Math.floor((rows.length - 1) / 2)].includes(index)) {
        words(chart.root, theme, x + width / 2, bottom + 18, row.editions, { "text-anchor": "middle", fill: theme.muted });
      }
    });
    words(chart.root, theme, left, bottom + 42, t("rep_c_longevity_note"), { fill: theme.muted, "font-size": 12 });
    return chart;
  }

  function artistsChart(report, t, theme) {
    const label = t("rep_c_artists");
    const rows = report.artists.slice(0, 12), count = report.labels.length;
    if (!rows.length) return emptyChart(label, t("rep_need_two"), theme);
    const chart = chartRoot(600, 12 + rows.length * 26, label);
    const left = 200, area = 320, cell = Math.min(22, area / count);
    const max = Math.max(1, ...rows.flatMap((row) => row.presence));
    rows.forEach((row, index) => {
      const y = 6 + index * 26;
      words(chart.root, theme, 0, y + 16, clip(row.artist, 28));
      row.presence.forEach((value, edition) => {
        const box = svgNode("rect", {
          x: left + edition * cell, y, width: Math.max(1, cell - 1), height: 20, rx: 2,
          fill: value ? theme.accent : theme.panel, "fill-opacity": value ? 0.25 + 0.75 * (value / max) : 1,
        }, chart.root);
        svgNode("title", {}, box, `${row.artist} · ${report.labels[edition]}: ${value}`);
      });
      words(chart.root, theme, 600, y + 16, `${row.editions}/${count}`, { "text-anchor": "end", fill: theme.muted });
    });
    return chart;
  }

  const CHARTS = [
    ["rep_c_distribution", "rep_c_distribution_note", distributionChart],
    ["rep_c_movers", "rep_c_movers_note", moversChart],
    ["rep_c_steadiness", null, steadinessChart],
    ["rep_c_churn", "rep_c_churn_note", churnChart],
    ["rep_c_artists", "rep_c_artists_note", artistsChart],
    ["rep_c_longevity", null, longevityChart],
  ];

  // ---- text findings ----------------------------------------------------------------------------

  function headlines(result, t) {
    const report = result.report, o = report.overview, d = report.distribution, lines = [];
    const threshold = result.definition.threshold;
    lines.push(fmt(t("rep_h_overview"), { tracks: number(o.tracks), artists: number(o.artists), editions: o.editions }));
    const riser = report.risers[0], faller = report.fallers[0];
    if (riser) lines.push(fmt(t("rep_h_riser"), { ...riser, change: riser.change }));
    if (faller) lines.push(fmt(t("rep_h_faller"), { ...faller, change: Math.abs(faller.change) }));
    if (d.total) {
      lines.push(fmt(t("rep_h_moves"), {
        big: number(d.big_rise + d.big_fall), total: number(d.total), n: d.big, threshold,
        steady: number(d.steady), pct: Math.round((100 * d.steady) / d.total),
      }));
    }
    const artist = report.artists[0];
    if (artist && o.editions > 1) lines.push(fmt(t("rep_h_artist"), { ...artist, n: o.editions }));
    if (report.artists_always.total) lines.push(fmt(t("rep_h_always"), { count: report.artists_always.total }));
    if (o.ever_present) lines.push(fmt(t("rep_h_ever"), { count: o.ever_present }));
    if (report.steady_tracks.total) lines.push(fmt(t("rep_h_steady"), { count: report.steady_tracks.total, threshold }));
    const shares = report.churn.filter((row) => row.size).map((row) => (100 * row.new) / row.size);
    if (shares.length) lines.push(fmt(t("rep_h_churn"), { pct: Math.round(shares.reduce((a, b) => a + b, 0) / shares.length) }));
    const one = report.number_ones[0];
    if (one) lines.push(fmt(t("rep_h_number_one"), one));
    const debut = report.debuts[0];
    if (debut) lines.push(fmt(t("rep_h_debut"), debut));
    if (report.artist_peak && report.artist_peak.count > 1) lines.push(fmt(t("rep_h_peak"), report.artist_peak));
    return lines;
  }

  function kpis(result, t) {
    const o = result.report.overview;
    return [
      [number(o.editions), t("rep_kpi_editions")],
      [number(o.tracks), t("rep_kpi_tracks")],
      [number(o.artists), t("rep_kpi_artists")],
      [number(o.average_size), t("rep_kpi_size")],
      [number(o.ever_present), t("rep_kpi_ever")],
    ];
  }

  function periodLabel(result, t) {
    const labels = result.report.labels;
    return fmt(t("rep_subtitle"), {
      chart: result.chart, from: labels[0], to: labels.at(-1), editions: labels.length,
    });
  }

  // ---- details tables ---------------------------------------------------------------------------

  const TABLES = [
    ["risers", "rep_t_risers", ["artist", "title", "from", "to", "before", "after", "change"]],
    ["fallers", "rep_t_fallers", ["artist", "title", "from", "to", "before", "after", "change"]],
    ["net_risers", "rep_t_net_risers", ["artist", "title", "before", "after", "change"]],
    ["net_fallers", "rep_t_net_fallers", ["artist", "title", "before", "after", "change"]],
    ["steady", "rep_t_steady", ["artist", "title", "pairs", "average_rank"]],
    ["artists", "rep_t_artists", ["artist", "editions", "share_pct", "tracks"]],
    ["longest_runs", "rep_t_runs", ["artist", "title", "run", "editions", "average_rank"]],
    ["debuts", "rep_t_debuts", ["artist", "title", "edition", "position"]],
    ["number_ones", "rep_t_number_ones", ["artist", "title", "editions"]],
    ["volatile", "rep_t_volatile", ["artist", "title", "pairs", "average_change", "best", "worst"]],
  ];
  const HEADERS = {
    artist: "artist", title: "title", from: "from", to: "to", before: "before", after: "after", change: "change",
    edition: "edition", position: "position", editions: "rep_kpi_editions", tracks: "rep_kpi_tracks",
    pairs: "rep_col_pairs", run: "rep_col_run", average_rank: "rep_col_avg_rank", best: "rep_col_best",
    worst: "rep_col_worst", average_change: "rep_col_avg_change", share_pct: "rep_col_share",
  };
  function tableRows(report, key) {
    return key === "steady" ? report.steady_tracks.rows : report[key];
  }

  function detailsTable(report, key, title, columns, t, parent) {
    const rows = tableRows(report, key);
    if (!rows.length) return;
    const details = htmlNode("details", undefined, parent);
    htmlNode("summary", `${t(title)} (${rows.length})`, details);
    const wrap = htmlNode("div", undefined, details, "table-wrap");
    const table = htmlNode("table", undefined, wrap);
    htmlNode("caption", t(title), table);
    const head = htmlNode("tr", undefined, htmlNode("thead", undefined, table));
    for (const column of columns) htmlNode("th", t(HEADERS[column]), head).scope = "col";
    const body = htmlNode("tbody", undefined, table);
    for (const row of rows) {
      const tr = htmlNode("tr", undefined, body);
      for (const column of columns) {
        htmlNode("td", column === "change" ? signed(row[column]) : String(row[column] ?? ""), tr);
      }
    }
  }

  // ---- on-screen dashboard ----------------------------------------------------------------------

  function renderDashboard(result, t, container, charts, theme) {
    const report = result.report;
    container.replaceChildren();
    container.hidden = false;
    htmlNode("h3", t("rep_title"), container);
    htmlNode("p", periodLabel(result, t), container, "rep-period");
    const tiles = htmlNode("div", undefined, container, "rep-kpis");
    for (const [value, label] of kpis(result, t)) {
      const tile = htmlNode("div", undefined, tiles, "rep-kpi");
      htmlNode("strong", value, tile);
      htmlNode("span", label, tile);
    }
    htmlNode("h3", t("rep_headlines"), container);
    const list = htmlNode("ul", undefined, container, "rep-headlines");
    for (const line of headlines(result, t)) htmlNode("li", line, list);
    if (charts) {
      const grid = htmlNode("div", undefined, container, "rep-grid");
      for (const [title, note, draw] of CHARTS) {
        const card = htmlNode("section", undefined, grid, "rep-card");
        htmlNode("h4", t(title), card);
        if (note) htmlNode("p", fmt(t(note), { n: result.definition.threshold }), card, "rep-note");
        const holder = htmlNode("div", undefined, card, "rep-chart");
        const chart = draw(report, t, theme, result.definition);
        chart.root.removeAttribute("width");
        chart.root.removeAttribute("height");
        chart.root.setAttribute("tabindex", "0");
        holder.append(chart.root);
      }
    }
    htmlNode("h3", t("rep_details"), container);
    const details = htmlNode("div", undefined, container, "rep-details");
    for (const [key, title, columns] of TABLES) detailsTable(report, key, title, columns, t, details);
    htmlNode("p", t("rep_footer"), container, "rep-note");
  }

  // ---- shareable poster (always light, fixed fonts, one self-contained SVG) ----------------------

  function wrapLines(value, max) {
    const lines = [];
    let line = "";
    for (const word of value.split(/\s+/)) {
      if (line && `${line} ${word}`.length > max) { lines.push(line); line = word; } else line = line ? `${line} ${word}` : word;
    }
    if (line) lines.push(line);
    return lines;
  }

  function poster(result, t) {
    const theme = LIGHT, report = result.report, width = 1200, margin = 40, inner = width - margin * 2;
    const cards = CHARTS.map(([title, note, draw]) => ({ title, note, chart: draw(report, t, theme, result.definition) }));
    const lines = headlines(result, t).slice(0, 9).flatMap((line) => wrapLines(line, 112).map((part, index) => (index ? `   ${part}` : `• ${part}`)));
    const columnWidth = (inner - 20) / 2, scale = (columnWidth - 30) / 600;
    let y = 0;
    const root = document.createElementNS(NS, "svg");
    svgNode("rect", { x: 0, y: 0, width, height: 5000, fill: theme.surface }, root);
    svgNode("rect", { x: 0, y: 0, width, height: 120, fill: theme.accent }, root);
    svgNode("text", { x: margin, y: 52, fill: theme.onAccent, "font-size": 34, "font-weight": 700 }, root, `${t("rep_title")} · ${result.chart}`);
    svgNode("text", { x: margin, y: 88, fill: theme.onAccent, "font-size": 18, opacity: 0.92 }, root, periodLabel(result, t));
    svgNode("text", { x: width - margin, y: 52, fill: theme.onAccent, "font-size": 20, "font-weight": 700, "text-anchor": "end" }, root, "HitRadar");
    y = 150;
    const tileWidth = (inner - 4 * 16) / 5;
    kpis(result, t).forEach(([value, label], index) => {
      const x = margin + index * (tileWidth + 16);
      svgNode("rect", { x, y, width: tileWidth, height: 92, rx: 10, fill: theme.panel }, root);
      svgNode("text", { x: x + 16, y: y + 42, fill: theme.accent, "font-size": 32, "font-weight": 700 }, root, value);
      svgNode("text", { x: x + 16, y: y + 70, fill: theme.muted, "font-size": 13 }, root, clip(label, 30));
    });
    y += 92 + 40;
    svgNode("text", { x: margin, y, fill: theme.ink, "font-size": 22, "font-weight": 700 }, root, t("rep_headlines"));
    y += 12;
    for (const line of lines) {
      y += 25;
      svgNode("text", { x: margin, y, fill: theme.ink, "font-size": 16, "xml:space": "preserve" }, root, line);
    }
    y += 34;
    for (let row = 0; row < cards.length; row += 2) {
      const pair = cards.slice(row, row + 2);
      const height = Math.max(...pair.map((card) => card.chart.height * scale)) + 74;
      pair.forEach((card, column) => {
        const x = margin + column * (columnWidth + 20);
        svgNode("rect", { x, y, width: columnWidth, height, rx: 12, fill: theme.surface, stroke: theme.grid }, root);
        svgNode("text", { x: x + 15, y: y + 28, fill: theme.ink, "font-size": 17, "font-weight": 700 }, root, t(card.title));
        if (card.note) svgNode("text", { x: x + 15, y: y + 48, fill: theme.muted, "font-size": 12 }, root, clip(fmt(t(card.note), { n: result.definition.threshold }), 90));
        const nested = card.chart.root.cloneNode(true);
        nested.setAttribute("x", x + 15);
        nested.setAttribute("y", y + 60);
        nested.setAttribute("width", card.chart.width * scale);
        nested.setAttribute("height", card.chart.height * scale);
        root.append(nested);
      });
      y += height + 20;
    }
    svgNode("text", { x: margin, y: y + 14, fill: theme.muted, "font-size": 12 }, root, t("rep_footer"));
    y += 40;
    for (const [key, value] of Object.entries({
      xmlns: NS, viewBox: `0 0 ${width} ${y}`, width, height: y, "font-family": FONT, role: "img", "aria-label": t("rep_title"),
    })) root.setAttribute(key, String(value));
    root.firstElementChild.setAttribute("height", y);
    return root;
  }

  // ---- plain-data exports -------------------------------------------------------------------------

  function summaryText(result, t) {
    return [`${t("rep_title")} · ${periodLabel(result, t)}`, "", ...headlines(result, t).map((line) => `• ${line}`)].join("\n");
  }

  function csvText(result, t) {
    const report = result.report;
    const cell = (value) => {
      let text = value === null || value === undefined ? "" : String(value);
      // Spreadsheet formula injection: imported artist and title text must never start a formula.
      if (typeof value === "string" && /^[=+\-@\t\r]/.test(text)) text = `'${text}`;
      return /[",\n\r]/.test(text) ? `"${text.replaceAll('"', '""')}"` : text;
    };
    const rows = [["section", "artist", "title", "from", "to", "before", "after", "value"]];
    for (const [key, title] of TABLES) {
      for (const row of tableRows(report, key)) {
        const value = { artists: row.editions, longest_runs: row.run, debuts: row.position, number_ones: row.editions,
          steady: row.pairs, volatile: row.average_change }[key] ?? row.change;
        rows.push([t(title), row.artist, row.title ?? "", row.from ?? row.edition ?? "", row.to ?? "", row.before ?? "", row.after ?? "", value]);
      }
    }
    for (const row of report.churn) rows.push([t("rep_c_churn"), "", "", row.edition, "", row.left, row.new, row.size]);
    for (const row of report.steadiness) rows.push([t("rep_c_steadiness"), "", "", row.from, row.to, row.retained, row.same + row.near_same, row.steady_pct]);
    for (const row of report.longevity) rows.push([t("rep_c_longevity"), "", "", "", "", "", row.editions, row.tracks]);
    return `﻿${rows.map((row) => row.map(cell).join(",")).join("\r\n")}\r\n`;
  }

  async function pngBlob(svgElement) {
    const xml = new XMLSerializer().serializeToString(svgElement);
    const image = new Image();
    image.decoding = "sync";
    const loaded = new Promise((resolve, reject) => { image.onload = resolve; image.onerror = reject; });
    image.src = `data:image/svg+xml;charset=utf-8,${encodeURIComponent(xml)}`;
    await loaded;
    const scale = 2, width = Number(svgElement.getAttribute("width")), height = Number(svgElement.getAttribute("height"));
    const canvas = document.createElement("canvas");
    canvas.width = width * scale;
    canvas.height = height * scale;
    const context = canvas.getContext("2d");
    context.scale(scale, scale);
    context.drawImage(image, 0, 0, width, height);
    return new Promise((resolve, reject) => canvas.toBlob((blob) => (blob ? resolve(blob) : reject(new Error("png"))), "image/png"));
  }

  // Neutral description of the whole report for the PDF writer (charts are drawn in the light theme).
  function pdfDoc(result, t) {
    const report = result.report;
    const blocks = CHARTS.map(([title, note, draw]) => ({
      type: "chart", title: t(title), note: note ? fmt(t(note), { n: result.definition.threshold }) : "",
      svg: draw(report, t, LIGHT, result.definition).root,
    }));
    blocks.push({ type: "heading", title: t("rep_details") });
    for (const [key, title, columns] of TABLES) {
      const rows = tableRows(report, key);
      if (!rows.length) continue;
      blocks.push({
        type: "table", title: t(title), columns: columns.map((column) => t(HEADERS[column])),
        rows: rows.map((row) => columns.map((column) => (column === "change" ? signed(row[column]) : String(row[column] ?? "")))),
      });
    }
    return {
      title: `${t("rep_title")} · ${result.chart}`, subtitle: periodLabel(result, t), brand: "HitRadar",
      kpis: kpis(result, t), findingsTitle: t("rep_headlines"), findings: headlines(result, t), notes: [],
      blocks, footer: t("rep_footer"), pageLabel: t("rep_pdf_page"), truncated: t("rep_pdf_truncated"),
    };
  }

  function render(result, t, container, charts = true) {
    renderDashboard(result, t, container, charts, currentTheme());
    return {
      // Printing is always on white paper, so the charts are drawn light for it and restored afterwards.
      redraw: (light) => renderDashboard(result, t, container, charts, light ? LIGHT : currentTheme()),
      poster: () => poster(result, t),
      png: () => pngBlob(poster(result, t)),
      svg: () => new Blob([new XMLSerializer().serializeToString(poster(result, t))], { type: "image/svg+xml" }),
      doc: () => pdfDoc(result, t),
      text: () => summaryText(result, t),
      csv: () => new Blob([csvText(result, t)], { type: "text/csv;charset=utf-8" }),
      json: () => new Blob([JSON.stringify({ definition: result.definition, chart: result.chart, report: result.report }, null, 2)], { type: "application/json" }),
    };
  }

  window.AnalysisReport = { render, fmt };
})();
