"use strict";

(() => {
  const copy = document.getElementById("backup-copy").dataset;
  const panel = document.getElementById("backup-panel");
  const list = document.getElementById("backup-list");
  const progress = document.getElementById("backup-progress");
  const bar = document.getElementById("backup-progress-bar");
  const status = document.getElementById("backup-status");
  const detail = document.getElementById("backup-detail");
  const retry = document.getElementById("backup-retry");
  const dismiss = document.getElementById("backup-dismiss");
  const save = document.getElementById("backup-save");
  const drop = document.getElementById("backup-drop");
  const picker = document.getElementById("backup-file");
  const key = "hitradar.backupOperation";
  const chunkSize = 4 * 1024 * 1024;
  let active;
  let running = false;
  let starting = false;
  let database;
  let savedURL;

  function problem(code) {
    const error = new Error(`Backup: ${code}`);
    error.code = code;
    return error;
  }

  function remember(value) {
    sessionStorage.setItem(key, JSON.stringify(value));
    active = value;
  }

  function disableActions(disabled) {
    panel?.querySelectorAll("button, input").forEach((control) => {
      if (!progress.contains(control)) control.disabled = disabled;
    });
    drop?.setAttribute("aria-disabled", String(disabled));
  }

  const busy = () => Boolean((active && !active.done) || running || starting);

  function render(phase, step = 0, steps = 0) {
    progress.hidden = false;
    bar.hidden = false;
    status.textContent = copy[phase] || copy.working;
    bar.max = steps || 1;
    if (steps) bar.value = step;
    else bar.removeAttribute("value");
    const bytes = ["uploading", "downloading", "downloaded"].includes(phase);
    const number = (value) => (value / 1024 / 1024).toLocaleString(
      document.documentElement.lang, { maximumFractionDigits: 2 },
    );
    detail.textContent = steps
      ? bytes ? `${number(step)} / ${number(steps)} MiB` : `${step} / ${steps}`
      : "";
    disableActions(busy());
  }

  function failure(error) {
    console.warn("HitRadar backup action failed", error);
    render(error.code || "failed");
    bar.hidden = true;
    retry.hidden = !active;
    dismiss.hidden = false;
  }

  async function api(path, options = {}) {
    const response = await fetch(path, { cache: "no-store", ...options });
    if (!response.ok) {
      let result;
      if (response.headers.get("Content-Type")?.includes("application/json")) result = await response.json();
      throw problem(response.status === 413 ? "size" : result?.error || "failed");
    }
    return response.json();
  }

  async function openDatabase() {
    if (database) return database;
    if (!window.indexedDB || !navigator.locks) throw problem("storage");
    database = await new Promise((resolve, reject) => {
      const request = indexedDB.open("hitradar-backup-transfers", 1);
      request.onupgradeneeded = () => {
        request.result.createObjectStore("transfers", { keyPath: "id" });
        request.result.createObjectStore("chunks", { keyPath: ["id", "offset"] });
      };
      request.onsuccess = () => resolve(request.result);
      request.onerror = () => {
        console.warn("Could not open backup transfer storage", request.error);
        reject(problem("storage"));
      };
      request.onblocked = () => reject(problem("storage"));
    });
    return database;
  }

  async function stored(work, mode = "readonly") {
    const db = await openDatabase();
    return new Promise((resolve, reject) => {
      const transaction = db.transaction(["transfers", "chunks"], mode);
      let result;
      work(transaction.objectStore("transfers"), transaction.objectStore("chunks"), (value) => { result = value; });
      transaction.oncomplete = () => resolve(result);
      transaction.onerror = transaction.onabort = () => {
        console.warn("Could not persist backup transfer", transaction.error);
        reject(problem("storage"));
      };
    });
  }

  const range = (id) => IDBKeyRange.bound([id, 0], [id, Number.MAX_SAFE_INTEGER]);
  const record = (id) => stored((transfers, _chunks, done) => {
    const request = transfers.get(id);
    request.onsuccess = () => done(request.result);
  });

  function transfer(path, body, offset, total, end) {
    return new Promise((resolve, reject) => {
      const xhr = new XMLHttpRequest();
      xhr.open(body ? "PUT" : "GET", path);
      xhr.responseType = "blob";
      if (body) {
        xhr.setRequestHeader("Content-Type", "application/zip");
        xhr.setRequestHeader("Upload-Offset", String(offset));
      } else xhr.setRequestHeader("Range", `bytes=${offset}-${end}`);
      const phase = body ? "uploading" : "downloading";
      const report = (event) => render(phase, Math.min(total, offset + event.loaded), total);
      if (body) xhr.upload.onprogress = report;
      else xhr.onprogress = report;
      xhr.onerror = xhr.onabort = () => reject(problem("connection"));
      xhr.onload = async () => {
        try {
          if (body) {
            const result = JSON.parse(await xhr.response.text());
            if (xhr.status !== 200) throw problem(result.error || "failed");
            resolve(result);
          } else {
            const expected = `bytes ${offset}-${end}/${total}`;
            if (xhr.status !== 206 || xhr.getResponseHeader("Content-Range") !== expected
                || xhr.response.size !== end - offset + 1) throw problem("failed");
            resolve(xhr.response);
          }
        } catch (error) { reject(error); }
      };
      xhr.send(body || null);
    });
  }

  async function download() {
    await api("/api/backups");
    const data = await record(active.id);
    if (!data) throw problem("storage");
    render("downloading", data.offset, data.size);
    while (data.offset < data.size) {
      const offset = data.offset;
      const end = Math.min(data.size, offset + chunkSize) - 1;
      const blob = await transfer(`/api/backups/${encodeURIComponent(data.name)}`, null, offset, data.size, end);
      data.offset += blob.size;
      await stored((transfers, chunks) => {
        chunks.put({ id: data.id, offset, blob });
        transfers.put(data);
      }, "readwrite");
    }
    const chunks = await stored((_transfers, chunks, done) => {
      const request = chunks.getAll(range(data.id));
      request.onsuccess = () => done(request.result);
    });
    if (chunks.reduce((size, chunk) => size + chunk.blob.size, 0) !== data.size) throw problem("storage");
    if (savedURL) URL.revokeObjectURL(savedURL);
    savedURL = URL.createObjectURL(new Blob(chunks.map((chunk) => chunk.blob), { type: "application/zip" }));
    save.href = savedURL;
    save.download = data.name;
    save.hidden = false;
    if (!active.done) {
      remember({ ...active, done: true });
      save.click();
    }
    render("downloaded", data.size, data.size);
    dismiss.hidden = false;
  }

  async function follow() {
    for (;;) {
      const state = await api(`/api/backups/operations/${active.id}`);
      if (state.state === "dismissed") {
        sessionStorage.removeItem(key);
        active = null;
        progress.hidden = true;
        if (panel) await refresh();
        return;
      }
      if (state.state === "receiving") {
        const data = await record(active.id);
        if (!data?.file) throw problem("storage");
        render("uploading", state.step, state.steps);
        if (state.step < state.steps) {
          await transfer(`/api/backups/operations/${state.id}/upload`,
            data.file.slice(state.step, Math.min(state.steps, state.step + chunkSize)), state.step, state.steps);
        } else await api(`/api/backups/operations/${state.id}/finish`, { method: "POST" });
        continue;
      }
      if (state.state === "failed") {
        remember({ ...active, done: true });
        throw problem(["database", "unsafe_path"].includes(state.error) ? "invalid" : state.error);
      }
      if (state.state === "done") {
        remember({ ...active, done: true });
        if (document.body.dataset.backupWaiting === "true") {
          location.reload();
          return;
        }
        render(state.kind === "restore" ? "restored" : state.kind === "upload" ? "uploaded" : "created", 1, 1);
        if (state.kind === "restore") {
          status.textContent += ` ${state.result.safety_backup}`;
          if (panel) await refresh();
        } else if (panel) await refresh();
        dismiss.hidden = false;
        return;
      }
      render(state.phase, state.step, state.steps);
      await new Promise((resolve) => setTimeout(resolve, 1000));
    }
  }

  async function run() {
    if (running || !active) return;
    running = true;
    retry.hidden = true;
    try {
      if (!navigator.locks) throw problem("storage");
      await navigator.locks.request("hitradar-backup-transfer", async () => {
        if (active.payload) {
          const existing = await fetch(`/api/backups/operations/${active.id}`, { cache: "no-store" });
          if (existing.status === 404) {
            await api("/api/backups/operations", {
              method: "POST", headers: { "Content-Type": "application/json" },
              body: JSON.stringify(active.payload),
            });
          } else if (!existing.ok) throw problem("failed");
          remember({ id: active.id, kind: active.kind });
        }
        if (active.kind === "download") await download();
        else await follow();
      });
    } catch (error) {
      failure(error);
      if (active?.done) retry.hidden = true;
      else if (error.code === "connection" || error instanceof TypeError) setTimeout(run, 3000);
    } finally {
      running = false;
      disableActions(busy());
    }
  }

  async function clear() {
    if (running) return;
    if (active?.payload) {
      const response = await fetch(`/api/backups/operations/${active.id}`, { cache: "no-store" });
      if (response.status === 404) remember({ ...active, done: true });
      else if (!response.ok) throw problem("failed");
    }
    if (active?.kind === "upload" && !active.done) {
      const state = await api(`/api/backups/operations/${active.id}`);
      if (state.state === "receiving") {
        await api(`/api/backups/operations/${active.id}/cancel`, { method: "POST" });
      } else if (state.state === "running") throw problem("busy");
    }
    if (active && active.kind !== "download" && active.done && !active.payload) {
      await api(`/api/backups/operations/${active.id}/dismiss`, { method: "POST" });
    }
    if (active && ["upload", "download"].includes(active.kind)) {
      await stored((transfers, chunks) => {
        transfers.delete(active.id);
        chunks.delete(range(active.id));
      }, "readwrite");
    }
    sessionStorage.removeItem(key);
    active = null;
    if (savedURL) URL.revokeObjectURL(savedURL);
    savedURL = null;
    save.hidden = retry.hidden = dismiss.hidden = progress.hidden = true;
    disableActions(false);
    if (document.body.dataset.backupWaiting === "true") location.reload();
  }

  async function start(payload, file) {
    if (busy()) return;
    starting = true;
    try {
      if (active?.done) await clear();
      render("waiting");
      // Persist the chosen file before starting a server upload, so leaving cannot lose it.
      const id = crypto.randomUUID().replaceAll("-", "");
      if (file) await stored((transfers) => transfers.put({ id, file }), "readwrite");
      remember({ id, kind: payload.kind, payload: { ...payload, id } });
      await run();
    } catch (error) { failure(error); }
    finally {
      starting = false;
      disableActions(busy());
    }
  }

  async function refresh() {
    const { backups } = await api("/api/backups");
    list.replaceChildren();
    if (!backups.length) {
      const empty = document.createElement("li");
      empty.textContent = copy.empty;
      list.append(empty);
    }
    for (const backup of backups) {
      const item = document.createElement("li");
      const label = document.createElement("span");
      label.textContent = `${backup.name} (${(backup.size / 1024 / 1024).toLocaleString(
        document.documentElement.lang, { maximumFractionDigits: 2 },
      )} MiB)`;
      const timestamp = document.createElement("time");
      const created = backup.created ? new Date(backup.created) : null;
      if (created && Number.isFinite(created.getTime())) {
        const pad = (value) => String(value).padStart(2, "0");
        timestamp.dateTime = backup.created;
        timestamp.textContent = `${pad(created.getDate())}-${pad(created.getMonth() + 1)}-${created.getFullYear()} - ${pad(created.getHours())}:${pad(created.getMinutes())}`;
      } else timestamp.textContent = copy.unknown_date;
      label.append(timestamp);
      const controls = document.createElement("div");
      controls.className = "backup-actions";
      const download = document.createElement("button");
      download.type = "button";
      download.className = "secondary";
      download.textContent = copy.download;
      download.setAttribute("aria-label", `${copy.download} ${backup.name}`);
      download.prepend(actionIcon("M12 4v12M7 11l5 5 5-5M4 20h16"));
      download.addEventListener("click", async () => {
        if (busy()) return;
        starting = true;
        try {
          if (active?.done) await clear();
          render("waiting");
          const data = { ...backup, id: crypto.randomUUID(), kind: "download", offset: 0 };
          await stored((transfers) => transfers.put(data), "readwrite");
          remember({ id: data.id, kind: "download" });
          await run();
        } catch (error) { failure(error); }
        finally {
          starting = false;
          disableActions(busy());
        }
      });
      const restore = document.createElement("button");
      restore.type = "button";
      restore.className = "secondary";
      restore.textContent = copy.restore;
      restore.setAttribute("aria-label", `${copy.restore} ${backup.name}`);
      restore.prepend(actionIcon("M4 10a8 8 0 1 1 1 9M4 4v6h6M12 8v5l3 2"));
      restore.addEventListener("click", () => {
        if (!busy() && window.confirm(`${backup.name}\n\n${copy.confirm}\n\n${copy.continues}`)) {
          start({ kind: "restore", name: backup.name, confirmed: true });
        }
      });
      const remove = document.createElement("button");
      remove.type = "button";
      remove.className = "secondary";
      remove.textContent = copy.delete;
      remove.setAttribute("aria-label", `${copy.delete} ${backup.name}`);
      remove.prepend(actionIcon("M3 6h18M9 6V3h6v3M5 6l1 15h12l1-15M10 10v7M14 10v7"));
      remove.addEventListener("click", async () => {
        if (busy() || !window.confirm(`${backup.name}\n\n${copy.delete_confirm}`)) return;
        starting = true;
        render("working");
        try {
          if (active?.done) await clear();
          await api(`/api/backups/${encodeURIComponent(backup.name)}`, {
            method: "DELETE", headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ confirmed: true }),
          });
          await refresh();
          render("deleted");
          bar.hidden = true;
          dismiss.hidden = false;
        } catch (error) { failure(error); }
        finally {
          starting = false;
          disableActions(busy());
        }
      });
      controls.append(download, restore, remove);
      item.append(label, controls);
      list.append(item);
    }
    disableActions(busy());
  }

  function actionIcon(path) {
    const icon = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    icon.setAttribute("viewBox", "0 0 24 24");
    icon.setAttribute("aria-hidden", "true");
    const shape = document.createElementNS("http://www.w3.org/2000/svg", "path");
    shape.setAttribute("d", path);
    icon.append(shape);
    return icon;
  }

  function uploadFiles(files) {
    if (busy()) return;
    if (files.length !== 1) return failure(problem("single"));
    const file = files[0];
    if (!/\.zip$/i.test(file.name)) return failure(problem("invalid"));
    if (file.size > 1024 ** 3 || !file.size) return failure(problem("size"));
    start({ kind: "upload", size: file.size }, file);
  }

  retry.addEventListener("click", run);
  dismiss.addEventListener("click", () => clear().catch(failure));
  document.getElementById("backup-create")?.addEventListener("click", () => start({ kind: "create" }));
  document.getElementById("backup-upload")?.addEventListener("submit", (event) => {
    event.preventDefault();
    uploadFiles(picker.files);
  });
  picker?.addEventListener("change", () => {
    if (picker.files.length) uploadFiles(picker.files);
    picker.value = "";
  });
  for (const name of ["dragover", "dragleave", "drop"]) {
    drop?.addEventListener(name, (event) => {
      event.preventDefault();
      drop.classList.toggle("is-over", name === "dragover" && !busy());
      if (name === "drop") uploadFiles(event.dataTransfer.files);
    });
  }

  (async () => {
    try {
      active = JSON.parse(sessionStorage.getItem(key));
      if (!active && document.body.dataset.owner === "true") {
        const { operation } = await api("/api/backups/operations");
        if (operation && operation.state !== "dismissed") {
          remember({ id: operation.id, kind: operation.kind });
        }
      }
      if (active) await run();
      if (panel && !active) await refresh();
    } catch (error) { failure(error); }
  })();
})();
