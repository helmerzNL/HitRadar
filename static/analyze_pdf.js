"use strict";

// Colour PDF export for analyses. A neutral document description (title, key figures, findings, charts,
// tables) is laid out on A4 pages as SVG, rasterised in the browser and wrapped in a minimal PDF file.
// No libraries and no requests: everything stays on the device.
(() => {
  const NS = "http://www.w3.org/2000/svg";
  const FONT = "system-ui, -apple-system, 'Segoe UI', Roboto, 'Helvetica Neue', Arial, sans-serif";
  const PAGE = { width: 794, height: 1123, margin: 40, footer: 40 }; // A4 at 96 dpi
  const INK = { ink: "#261a1e", muted: "#6b5f64", grid: "#e3dbdd", panel: "#f3eeed", band: "#fbebf0", surface: "#ffffff" };
  const SCALE = 2;
  const MAX_TABLE_ROWS = 200;

  const clip = (value, max) => (value.length > max ? `${value.slice(0, Math.max(1, max - 1))}…` : value);
  const fmt = (template, values) => String(template).replace(/\{(\w+)\}/g, (_, key) => values[key] ?? "");

  function node(tag, attributes, parent, content) {
    const element = document.createElementNS(NS, tag);
    for (const [key, value] of Object.entries(attributes)) element.setAttribute(key, String(value));
    if (content !== undefined) element.textContent = content;
    parent?.append(element);
    return element;
  }
  function wrap(value, max) {
    const lines = [];
    let line = "";
    for (const word of String(value).split(/\s+/)) {
      if (line && `${line} ${word}`.length > max) { lines.push(line); line = word; } else line = line ? `${line} ${word}` : word;
    }
    if (line) lines.push(line);
    return lines;
  }

  // ---- layout: a vertical flow that starts a new page whenever the next block does not fit -----------

  function layout(doc, accent) {
    const pages = [];
    const contentWidth = PAGE.width - PAGE.margin * 2;
    const limit = PAGE.height - PAGE.margin - PAGE.footer;
    let page, y;

    function newPage() {
      const root = node("svg", {
        xmlns: NS, viewBox: `0 0 ${PAGE.width} ${PAGE.height}`, width: PAGE.width, height: PAGE.height,
        "font-family": FONT,
      });
      node("rect", { x: 0, y: 0, width: PAGE.width, height: PAGE.height, fill: INK.surface }, root);
      pages.push(root);
      page = root;
      if (pages.length === 1) {
        node("rect", { x: 0, y: 0, width: PAGE.width, height: 128, fill: accent }, root);
        node("rect", { x: 0, y: 128, width: PAGE.width, height: 5, fill: INK.ink, opacity: 0.12 }, root);
        node("text", { x: PAGE.margin, y: 56, fill: "#ffffff", "font-size": 26, "font-weight": 700 }, root, clip(doc.title, 46));
        wrap(doc.subtitle, 78).slice(0, 2).forEach((line, index) => {
          node("text", { x: PAGE.margin, y: 86 + index * 20, fill: "#ffffff", "font-size": 14, opacity: 0.92 }, root, line);
        });
        node("text", { x: PAGE.width - PAGE.margin, y: 56, fill: "#ffffff", "font-size": 18, "font-weight": 700, "text-anchor": "end" }, root, doc.brand);
        y = 128 + 30;
      } else {
        node("rect", { x: 0, y: 0, width: PAGE.width, height: 6, fill: accent }, root);
        node("text", { x: PAGE.margin, y: 30, fill: INK.muted, "font-size": 11 }, root, clip(doc.title, 90));
        node("line", { x1: PAGE.margin, x2: PAGE.width - PAGE.margin, y1: 40, y2: 40, stroke: INK.grid }, root);
        y = 64;
      }
    }
    function room(height) {
      if (!page || y + height > limit) newPage();
    }
    function heading(value) {
      room(60);
      node("text", { x: PAGE.margin, y: y + 18, fill: INK.ink, "font-size": 18, "font-weight": 700 }, page, value);
      node("rect", { x: PAGE.margin, y: y + 26, width: 36, height: 3, fill: accent }, page);
      y += 46;
    }
    function paragraph(value, { size = 12, color = INK.ink, bullet = false } = {}) {
      const lines = wrap(value, Math.floor(contentWidth / (size * 0.5)) - (bullet ? 3 : 0));
      room(lines.length * (size + 7) + 6);
      lines.forEach((line, index) => {
        if (bullet && !index) node("circle", { cx: PAGE.margin + 4, cy: y + size - 4, r: 2.6, fill: accent }, page);
        node("text", { x: PAGE.margin + (bullet ? 16 : 0), y: y + size, fill: color, "font-size": size }, page, line);
        y += size + 7;
      });
      y += 5;
    }
    function kpis(items) {
      room(92);
      const gap = 10, width = (contentWidth - gap * (items.length - 1)) / items.length;
      items.forEach(([value, label], index) => {
        const x = PAGE.margin + index * (width + gap);
        node("rect", { x, y, width, height: 78, rx: 8, fill: INK.panel }, page);
        node("rect", { x, y, width: 4, height: 78, rx: 2, fill: accent }, page);
        node("text", { x: x + 14, y: y + 32, fill: accent, "font-size": 24, "font-weight": 700 }, page, value);
        wrap(label, Math.max(8, Math.floor((width - 24) / 5.6))).slice(0, 3).forEach((line, row) => {
          node("text", { x: x + 14, y: y + 50 + row * 12, fill: INK.muted, "font-size": 10 }, page, line);
        });
      });
      y += 78 + 22;
    }
    function chart(block) {
      const source = block.svg;
      const width = contentWidth, height = (Number(source.getAttribute("height")) * width) / Number(source.getAttribute("width"));
      const need = height + 70;
      room(need);
      node("rect", { x: PAGE.margin, y, width: contentWidth, height: need - 12, rx: 10, fill: INK.surface, stroke: INK.grid }, page);
      node("text", { x: PAGE.margin + 16, y: y + 26, fill: INK.ink, "font-size": 14, "font-weight": 700 }, page, block.title);
      if (block.note) node("text", { x: PAGE.margin + 16, y: y + 44, fill: INK.muted, "font-size": 10 }, page, clip(block.note, 120));
      const nested = source.cloneNode(true);
      const inner = contentWidth - 32;
      nested.setAttribute("x", PAGE.margin + 16);
      nested.setAttribute("y", y + 54);
      nested.setAttribute("width", inner);
      nested.setAttribute("height", (height * inner) / width);
      page.append(nested);
      y += need + 4;
    }
    function table(block) {
      const rows = block.rows.slice(0, MAX_TABLE_ROWS), columns = block.columns;
      const weights = columns.map((label, index) =>
        Math.min(26, Math.max(5, label.length * 0.8, ...rows.map((row) => String(row[index] ?? "").length))));
      const total = weights.reduce((sum, value) => sum + value, 0);
      const widths = weights.map((value) => (value / total) * contentWidth);
      const numeric = columns.map((_, index) => rows.length > 0 && rows.every((row) => /^[+\-−]?[\d.,\s]+%?$/.test(String(row[index] ?? ""))));
      const rowHeight = 22;
      const header = () => {
        node("rect", { x: PAGE.margin, y, width: contentWidth, height: rowHeight + 2, rx: 4, fill: accent }, page);
        let x = PAGE.margin;
        columns.forEach((label, index) => {
          const right = numeric[index];
          node("text", {
            x: right ? x + widths[index] - 8 : x + 8, y: y + 16, fill: "#ffffff", "font-size": 10.5, "font-weight": 700,
            "text-anchor": right ? "end" : "start",
          }, page, clip(label, Math.floor(widths[index] / 5.6)));
          x += widths[index];
        });
        y += rowHeight + 4;
      };
      room(60 + rowHeight * 2);
      node("text", { x: PAGE.margin, y: y + 14, fill: INK.ink, "font-size": 14, "font-weight": 700 }, page, block.title);
      y += 24;
      header();
      rows.forEach((row, rowIndex) => {
        if (y + rowHeight > limit) { newPage(); header(); }
        if (rowIndex % 2 === 0) node("rect", { x: PAGE.margin, y, width: contentWidth, height: rowHeight, fill: INK.panel, opacity: 0.7 }, page);
        let x = PAGE.margin;
        row.forEach((value, index) => {
          const right = numeric[index], text = clip(String(value ?? ""), Math.floor(widths[index] / 5.6));
          node("text", {
            x: right ? x + widths[index] - 8 : x + 8, y: y + 15, fill: INK.ink, "font-size": 10.5,
            "text-anchor": right ? "end" : "start",
          }, page, text);
          x += widths[index];
        });
        y += rowHeight;
      });
      if (block.rows.length > rows.length) {
        y += 4;
        paragraph(fmt(doc.truncated, { n: rows.length, total: block.rows.length }), { size: 10, color: INK.muted });
      }
      y += 18;
    }

    newPage();
    if (doc.kpis?.length) kpis(doc.kpis);
    if (doc.findingsTitle && doc.findings?.length) {
      heading(doc.findingsTitle);
      for (const line of doc.findings) paragraph(line, { bullet: true });
    }
    for (const note of doc.notes ?? []) paragraph(note, { size: 10, color: INK.muted });
    for (const block of doc.blocks) {
      if (block.type === "chart") chart(block);
      else if (block.type === "heading") { y += 6; heading(block.title); } else if (block.type === "table") table(block);
    }
    pages.forEach((root, index) => {
      node("line", { x1: PAGE.margin, x2: PAGE.width - PAGE.margin, y1: PAGE.height - 36, y2: PAGE.height - 36, stroke: INK.grid }, root);
      node("text", { x: PAGE.margin, y: PAGE.height - 18, fill: INK.muted, "font-size": 10 }, root, clip(doc.footer, 100));
      node("text", { x: PAGE.width - PAGE.margin, y: PAGE.height - 18, fill: INK.muted, "font-size": 10, "text-anchor": "end" }, root,
        fmt(doc.pageLabel, { n: index + 1, total: pages.length }));
    });
    return pages;
  }

  // ---- rasterise pages and write the PDF container ------------------------------------------------

  async function jpeg(root) {
    const image = new Image();
    const loaded = new Promise((resolve, reject) => { image.onload = resolve; image.onerror = reject; });
    image.src = `data:image/svg+xml;charset=utf-8,${encodeURIComponent(new XMLSerializer().serializeToString(root))}`;
    await loaded;
    const canvas = document.createElement("canvas");
    canvas.width = PAGE.width * SCALE;
    canvas.height = PAGE.height * SCALE;
    const context = canvas.getContext("2d");
    context.fillStyle = "#ffffff";
    context.fillRect(0, 0, canvas.width, canvas.height);
    context.drawImage(image, 0, 0, canvas.width, canvas.height);
    const blob = await new Promise((resolve, reject) => canvas.toBlob((value) => (value ? resolve(value) : reject(new Error("jpeg"))), "image/jpeg", 0.92));
    return new Uint8Array(await blob.arrayBuffer());
  }

  function pdf(images, title) {
    const encoder = new TextEncoder();
    const chunks = [], offsets = [];
    let length = 0;
    const push = (data) => { const bytes = typeof data === "string" ? encoder.encode(data) : data; chunks.push(bytes); length += bytes.length; };
    const begin = (id) => { offsets[id] = length; push(`${id} 0 obj\n`); };
    const count = images.length;
    // Object ids: 1 catalog, 2 pages, 3 info, then per page: page, content, image.
    const pageId = (index) => 4 + index * 3;
    const width = 595.28, height = 841.89;
    push("%PDF-1.4\n%âãÏÓ\n");
    begin(1); push("<< /Type /Catalog /Pages 2 0 R >>\nendobj\n");
    begin(2); push(`<< /Type /Pages /Count ${count} /Kids [${images.map((_, index) => `${pageId(index)} 0 R`).join(" ")}] >>\nendobj\n`);
    // Title is escaped as a UTF-16BE hex string so any characters are safe.
    const hex = Array.from(`﻿${title}`).flatMap((char) => { const code = char.codePointAt(0); return code > 0xffff ? [] : [code.toString(16).padStart(4, "0")]; }).join("");
    begin(3); push(`<< /Title <${hex}> /Producer (HitRadar) >>\nendobj\n`);
    images.forEach((data, index) => {
      const id = pageId(index);
      begin(id);
      push(`<< /Type /Page /Parent 2 0 R /MediaBox [0 0 ${width} ${height}] /Resources << /XObject << /Im0 ${id + 2} 0 R >> >> /Contents ${id + 1} 0 R >>\nendobj\n`);
      const content = `q ${width} 0 0 ${height} 0 0 cm /Im0 Do Q`;
      begin(id + 1); push(`<< /Length ${content.length} >>\nstream\n${content}\nendstream\nendobj\n`);
      begin(id + 2);
      push(`<< /Type /XObject /Subtype /Image /Width ${PAGE.width * SCALE} /Height ${PAGE.height * SCALE} /ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /DCTDecode /Length ${data.length} >>\nstream\n`);
      push(data); push("\nendstream\nendobj\n");
    });
    const size = pageId(count - 1) + 3, start = length;
    push(`xref\n0 ${size}\n0000000000 65535 f \n`);
    for (let id = 1; id < size; id++) push(`${String(offsets[id]).padStart(10, "0")} 00000 n \n`);
    push(`trailer\n<< /Size ${size} /Root 1 0 R /Info 3 0 R >>\nstartxref\n${start}\n%%EOF\n`);
    return new Blob(chunks, { type: "application/pdf" });
  }

  async function build(doc, accent) {
    const pages = layout(doc, /^#[0-9a-f]{6}$/i.test(accent) ? accent : "#b11f4b");
    const images = [];
    for (const root of pages) images.push(await jpeg(root));
    return pdf(images, doc.title);
  }

  window.AnalysisPdf = { build, fmt };
})();
