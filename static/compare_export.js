"use strict";

// Print-ready export of a chart comparison. The comparison is laid out once as an SVG on A3 or A2 paper (the
// smallest sheet that fits at full size; above that everything is scaled to fit A2). The same SVG is offered as
// a scalable image and, rasterised, wrapped in a minimal one-page PDF. No libraries and no requests.
(() => {
  const PAPERS = [
    ["A3", "landscape", 1587, 1123],
    ["A3", "portrait", 1123, 1587],
    ["A2", "landscape", 2245, 1587],
    ["A2", "portrait", 1587, 2245],
  ]; // sheet sizes in CSS pixels at 96 dpi
  const SIZE = { margin: 40, top: 100, head: 46, row: 20, gap: 56, column: 200, foot: 64, minimum: 820 };
  const INK = { ink: "#261a1e", muted: "#6b5f64", line: "#968a8e", panel: "#f3eeed", border: "#e3dbdd", accent: "#b11f4b" };
  const FONT = "system-ui, -apple-system, 'Segoe UI', Roboto, 'Helvetica Neue', Arial, sans-serif";
  const escape = (value) => String(value).replace(/[&<>"]/g, (char) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[char]);

  function clip(text, width, size, weight, measure) {
    const value = String(text);
    if (measure(value, size, weight) <= width) return value;
    let low = 0;
    let high = value.length;
    while (low < high) {
      const middle = Math.ceil((low + high) / 2);
      if (measure(`${value.slice(0, middle)}…`, size, weight) <= width) low = middle;
      else high = middle - 1;
    }
    return `${value.slice(0, Math.max(1, low))}…`;
  }

  function paper(count, rows) {
    const columnsWidth = count * SIZE.column + (count - 1) * SIZE.gap;
    const width = Math.max(SIZE.minimum, columnsWidth) + SIZE.margin * 2;
    const height = SIZE.top + SIZE.head + 6 + Math.max(1, rows) * SIZE.row + SIZE.foot;
    const fits = PAPERS.find(([, , w, h]) => width <= w && height <= h);
    if (fits) return { name: fits[0], orientation: fits[1], width: fits[2], height: fits[3], scale: 1, content: { width, height, columnsWidth } };
    const [name, orientation, w, h] = PAPERS.filter(([size]) => size === "A2")
      .sort((a, b) => Math.min(b[2] / width, b[3] / height) - Math.min(a[2] / width, a[3] / height))[0];
    return { name, orientation, width: w, height: h, scale: Math.min(w / width, h / height), content: { width, height, columnsWidth } };
  }

  // model: { title, subtitle, brand, columns: [{ chart, label, rows: [{ position, track_id, title, artist }] }],
  //          positions, start, limit, colours, threshold, legend: [[key, label]], range, gone }
  function svg(model, measure) {
    const { columns, positions, start } = model;
    const rowCount = Math.max(1, ...columns.map((column) => column.rows.reduce((top, row) => Math.max(top, row.position - start + 1), 0)));
    const sheet = paper(columns.length, rowCount);
    const { content } = sheet;
    const offsetX = (sheet.width - content.width * sheet.scale) / 2;
    const offsetY = 0;
    const left = (index) => SIZE.margin + (content.width - SIZE.margin * 2 - content.columnsWidth) / 2 + index * (SIZE.column + SIZE.gap);
    const rowsTop = SIZE.top + SIZE.head + 6;
    const rowY = (position) => rowsTop + (position - start) * SIZE.row;
    const out = [];
    const text = (x, y, value, size, fill, extra = "") => out.push(
      `<text x="${x}" y="${y}" font-size="${size}" fill="${fill}" ${extra}>${escape(value)}</text>`);

    out.push(`<g transform="translate(${offsetX} ${offsetY}) scale(${sheet.scale})">`);
    text(SIZE.margin, 46, model.title, 26, INK.ink, 'font-weight="700"');
    text(content.width - SIZE.margin, 46, model.brand, 18, INK.accent, 'font-weight="700" text-anchor="end"');
    text(SIZE.margin, 72, clip(model.subtitle, content.width - SIZE.margin * 2, 13, 400, measure), 13, INK.muted);
    out.push(`<rect x="${SIZE.margin}" y="82" width="36" height="3" fill="${INK.accent}"/>`);

    columns.forEach((column, index) => {
      const x = left(index);
      out.push(`<rect x="${x}" y="${SIZE.top}" width="${SIZE.column}" height="${SIZE.head}" rx="6" fill="${INK.panel}" stroke="${INK.border}"/>`);
      text(x + 10, SIZE.top + 20, clip(column.chart, SIZE.column - 20, 13, 700, measure), 13, INK.ink, 'font-weight="700"');
      text(x + 10, SIZE.top + 37, clip(column.label, SIZE.column - 20, 11, 400, measure), 11, INK.muted);
      for (const row of column.rows) {
        const y = rowY(row.position);
        const next = columns[index + 1] && (positions[row.track_id] || {})[columns[index + 1].id];
        const reserve = columns[index + 1] ? 38 : 8;
        out.push(`<rect x="${x}" y="${y}" width="${SIZE.column}" height="${SIZE.row - 2}" rx="4" fill="#ffffff" stroke="${INK.border}"/>`);
        text(x + 24, y + 13, row.position, 10, INK.accent, 'font-weight="700" text-anchor="end"');
        const label = `${row.title} – ${row.artist}`;
        text(x + 30, y + 13, clip(label, SIZE.column - 30 - reserve, 10, 400, measure), 10, INK.ink);
        if (columns[index + 1]) {
          text(x + SIZE.column - 6, y + 13, next ? `→ ${next}` : "→ ×", 9, INK.muted, 'text-anchor="end"');
        }
      }
    });

    const lines = [];
    const row = (index, track) => columns[index].rows.find((item) => item.track_id === track);
    const stroke = (kind) => {
      const [direction, size] = kind.split("-");
      const colour = model.colours[`${size}_${direction}`];
      const big = size === "big";
      return `stroke="${colour}" stroke-width="${big ? 2.6 : 1.4}"${kind.startsWith("down") ? ' stroke-dasharray="6 3"' : ""} opacity="0.9"`;
    };
    for (let index = 0; index < columns.length - 1; index += 1) {
      const toRight = left(index) + SIZE.column;
      const toLeft = left(index + 1);
      const bend = (toLeft - toRight) / 2;
      for (const source of columns[index].rows) {
        const target = row(index + 1, source.track_id);
        const y1 = rowY(source.position) + (SIZE.row - 2) / 2;
        if (target) {
          const y2 = rowY(target.position) + (SIZE.row - 2) / 2;
          const moved = source.position - target.position;
          const kind = moved === 0 ? "same" : `${moved > 0 ? "up" : "down"}-${Math.abs(moved) >= model.threshold ? "big" : "small"}`;
          const style = kind === "same" ? `stroke="${INK.line}" stroke-width="1.2" opacity="0.7"` : stroke(kind);
          lines.push(`<path d="M${toRight} ${y1}C${toRight + bend} ${y1} ${toLeft - bend} ${y2} ${toLeft} ${y2}" fill="none" ${style}/>`);
        } else if (positions[source.track_id]?.[columns[index + 1].id]) {
          const sign = positions[source.track_id][columns[index + 1].id] < start ? -1 : 1;
          lines.push(`<path d="M${toRight} ${y1}C${toRight + 20} ${y1} ${toRight + 20} ${y1 + sign * 24} ${toRight + 26} ${y1 + sign * 32}" fill="none" stroke="${INK.line}" stroke-width="1.2" stroke-dasharray="2 3"/>`);
        }
      }
      for (const target of columns[index + 1].rows) {
        if (row(index, target.track_id) || !positions[target.track_id]?.[columns[index].id]) continue;
        const sign = positions[target.track_id][columns[index].id] < start ? -1 : 1;
        const y2 = rowY(target.position) + (SIZE.row - 2) / 2;
        lines.push(`<path d="M${toLeft - 26} ${y2 + sign * 32}C${toLeft - 20} ${y2 + sign * 24} ${toLeft - 20} ${y2} ${toLeft} ${y2}" fill="none" stroke="${INK.line}" stroke-width="1.2" stroke-dasharray="2 3"/>`);
      }
    }
    out.push(...lines);

    let legendX = SIZE.margin;
    const legendY = content.height - 28;
    for (const [kind, label] of model.legend) {
      const style = kind === "same" ? `stroke="${INK.line}" stroke-width="1.2"` : stroke(kind);
      out.push(`<path d="M${legendX} ${legendY - 4}h28" fill="none" ${style}/>`);
      text(legendX + 36, legendY, label, 11, INK.muted);
      legendX += 36 + Math.ceil(measure(label, 11, 400)) + 28;
    }
    text(content.width - SIZE.margin, legendY, model.range, 11, INK.muted, 'text-anchor="end"');
    out.push("</g>");
    const mm = (pixels) => Math.round((pixels * 25.4) / 96);
    return {
      sheet,
      text: `<svg xmlns="http://www.w3.org/2000/svg" width="${mm(sheet.width)}mm" height="${mm(sheet.height)}mm" viewBox="0 0 ${sheet.width} ${sheet.height}" font-family="${FONT}"><title>${escape(model.title)}</title><rect width="${sheet.width}" height="${sheet.height}" fill="#ffffff"/>${out.join("")}</svg>`,
    };
  }

  async function jpeg(markup, sheet) {
    const url = URL.createObjectURL(new Blob([markup], { type: "image/svg+xml" }));
    try {
      const image = new Image();
      await new Promise((resolve, reject) => {
        image.onload = resolve;
        image.onerror = () => reject(new Error("svg"));
        image.src = url;
      });
      const factor = Math.min(2, 4096 / Math.max(sheet.width, sheet.height));
      const canvas = document.createElement("canvas");
      canvas.width = Math.round(sheet.width * factor);
      canvas.height = Math.round(sheet.height * factor);
      const context = canvas.getContext("2d");
      context.fillStyle = "#ffffff";
      context.fillRect(0, 0, canvas.width, canvas.height);
      context.drawImage(image, 0, 0, canvas.width, canvas.height);
      const blob = await new Promise((resolve, reject) => canvas.toBlob((value) => (value ? resolve(value) : reject(new Error("jpeg"))), "image/jpeg", 0.92));
      return { data: new Uint8Array(await blob.arrayBuffer()), width: canvas.width, height: canvas.height };
    } finally {
      URL.revokeObjectURL(url);
    }
  }

  function pdf(image, sheet, title) {
    const encoder = new TextEncoder();
    const chunks = [];
    const offsets = [];
    let length = 0;
    const push = (data) => {
      const bytes = typeof data === "string" ? encoder.encode(data) : data;
      chunks.push(bytes);
      length += bytes.length;
    };
    const begin = (id) => {
      offsets[id] = length;
      push(`${id} 0 obj\n`);
    };
    const width = Math.round(sheet.width * 0.75 * 100) / 100;
    const height = Math.round(sheet.height * 0.75 * 100) / 100;
    const hex = Array.from(`﻿${title}`).flatMap((char) => {
      const code = char.codePointAt(0);
      return code > 0xffff ? [] : [code.toString(16).padStart(4, "0")];
    }).join("");
    push("%PDF-1.4\n%âãÏÓ\n");
    begin(1); push("<< /Type /Catalog /Pages 2 0 R >>\nendobj\n");
    begin(2); push("<< /Type /Pages /Count 1 /Kids [4 0 R] >>\nendobj\n");
    begin(3); push(`<< /Title <${hex}> /Producer (HitRadar) >>\nendobj\n`);
    begin(4);
    push(`<< /Type /Page /Parent 2 0 R /MediaBox [0 0 ${width} ${height}] /Resources << /XObject << /Im0 6 0 R >> >> /Contents 5 0 R >>\nendobj\n`);
    const content = `q ${width} 0 0 ${height} 0 0 cm /Im0 Do Q`;
    begin(5); push(`<< /Length ${content.length} >>\nstream\n${content}\nendstream\nendobj\n`);
    begin(6);
    push(`<< /Type /XObject /Subtype /Image /Width ${image.width} /Height ${image.height} /ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /DCTDecode /Length ${image.data.length} >>\nstream\n`);
    push(image.data);
    push("\nendstream\nendobj\n");
    const start = length;
    push("xref\n0 7\n0000000000 65535 f \n");
    for (let id = 1; id < 7; id += 1) push(`${String(offsets[id]).padStart(10, "0")} 00000 n \n`);
    push(`trailer\n<< /Size 7 /Root 1 0 R /Info 3 0 R >>\nstartxref\n${start}\n%%EOF\n`);
    return new Blob(chunks, { type: "application/pdf" });
  }

  window.CompareExport = { svg, jpeg, pdf, paper, clip };
})();
