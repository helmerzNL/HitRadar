"use strict";

window.HitRadarChartHistory = (select, target, appearances, copy, id, width = 640) => {
  const names = [...new Set(appearances.map((row) => row.chart))];
  select.replaceChildren(...names.map((name) => {
    const option = document.createElement("option");
    option.textContent = name;
    option.value = name;
    return option;
  }));

  function plot() {
    const rows = appearances.filter((row) => row.chart === select.value)
      .sort((a, b) => a.year - b.year || a.week - b.week);
    const max = rows.reduce((value, row) => Math.max(value, row.position), 2);
    const svg = (tag, attributes, text) => {
      const element = document.createElementNS("http://www.w3.org/2000/svg", tag);
      for (const [name, value] of Object.entries(attributes)) element.setAttribute(name, String(value));
      if (text !== undefined) element.textContent = text;
      return element;
    };
    const graph = svg("svg", {
      class: "history-chart", viewBox: `0 0 ${width} 240`, role: "img",
      "aria-labelledby": `${id}-title ${id}-description`,
    });
    graph.append(
      svg("title", { id: id + "-title" }, copy.chartJourney + " · " + select.value),
      svg("desc", { id: id + "-description" }, copy.chartJourneyDescription),
    );
    const x = (index) => rows.length === 1 ? (width + 24) / 2 : 48 + index / (rows.length - 1) * (width - 72);
    const y = (position) => 28 + (position - 1) / (max - 1) * 156;
    for (const position of new Set([1, Math.round((max + 1) / 2), max])) {
      graph.append(
        svg("path", { class: "history-chart__grid", d: `M48 ${y(position)}H${width - 24}` }),
        svg("text", { x: 4, y: y(position) + 4 }, "#" + position),
      );
    }
    graph.append(svg("polyline", {
      class: "history-chart__line",
      points: rows.map((row, index) => `${x(index)},${y(row.position)}`).join(" "),
    }));
    const step = Math.max(1, Math.ceil((rows.length - 1) / (width < 480 ? 2 : 4)));
    rows.forEach((row, index) => {
      if (rows.length <= 40 || index === 0 || index === rows.length - 1) {
        const label = row.chart + " · " + (row.chart_date || row.year
          + (row.week ? " · " + copy.week + " " + row.week : ""))
          + " · " + copy.position + ": #" + row.position;
        const point = svg("circle", {
          class: "history-chart__point", cx: x(index), cy: y(row.position), r: 4,
          "aria-label": label,
        });
        point.append(svg("title", {}, label));
        graph.append(point);
      }
      if (index % step === 0 || index === rows.length - 1) {
        const label = row.chart_date || row.year + (row.week ? " / " + row.week : "");
        graph.append(svg("text", { x: x(index), y: 218, "text-anchor": "middle" }, label));
      }
    });
    target.replaceChildren(graph);
  }

  select.addEventListener("change", plot);
  plot();
};
