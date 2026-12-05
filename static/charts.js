"use strict";

(() => {
  const el = (id) => document.getElementById(id);
  const copy = el("chart-copy").dataset;
  const queue = el("chart-queue");
  const edition = el("chart-edition");
  const entries = el("chart-entries");
  const status = el("chart-library-status");
  const more = el("chart-next");
  let cursor = null;
  let revision = 0;
  let query = "";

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
      for (const label of [copy.position, copy.artist, copy.title]) {
        const cell = document.createElement("th");
        cell.scope = "col";
        cell.textContent = label;
        header.append(cell);
      }
      tbody = table.createTBody();
      target.append(table);
    }
    for (const row of rows) {
      const tr = tbody.insertRow();
      for (const value of [row.position, row.artist, row.title]) tr.insertCell().textContent = value;
    }
  }

  async function loadRows(append = false) {
    const current = ++revision;
    status.textContent = "";
    more.hidden = true;
    if (!append) entries.replaceChildren();
    if (!edition.value) return;
    try {
      const params = new URLSearchParams({ q: query, after: append ? cursor : 0 });
      const data = await json(`/api/charts/${edition.value}/entries?${params}`);
      if (current !== revision) return;
      cursor = data.next;
      showRows(entries, data.rows, append);
      if (!append && !data.rows.length) status.textContent = copy.noResults;
      more.hidden = cursor === null;
    } catch (error) {
      if (current === revision) status.textContent = error.message;
    }
  }

  async function loadEditions(selected = edition.value) {
    const rows = await json("/api/charts");
    edition.replaceChildren(...rows.map((row) => new Option(
      `${row.name} — ${row.year}${row.week ? ` / ${String(row.week).padStart(2, "0")}` : ""}`, row.id)));
    el("chart-names").replaceChildren(...Array.from(new Set(rows.map((row) => row.name)), (name) => new Option(name)));
    if (rows.some((row) => row.id === selected)) edition.value = selected;
    edition.disabled = !rows.length;
    await loadRows();
    if (!rows.length) status.textContent = copy.noResults;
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
            await loadEditions(data.edition).catch((error) => { status.textContent = error.message; });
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
  picker.addEventListener("change", () => { addFiles(picker.files); picker.value = ""; });
  const drop = el("chart-drop");
  for (const name of ["dragover", "drop"]) {
    drop.addEventListener(name, (event) => {
      event.preventDefault();
      if (name === "drop") addFiles(event.dataTransfer.files);
    });
  }
  edition.addEventListener("change", () => loadRows());
  el("chart-search-form").addEventListener("submit", (event) => {
    event.preventDefault();
    query = el("chart-search").value;
    loadRows();
  });
  more.addEventListener("click", () => loadRows(true));
  loadEditions().catch((error) => { status.textContent = error.message; });
})();
