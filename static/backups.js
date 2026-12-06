"use strict";

(() => {
  const panel = document.getElementById("backup-panel");
  if (!panel) return;
  const copy = document.getElementById("backup-copy").dataset;
  const list = document.getElementById("backup-list");
  const status = document.getElementById("backup-status");
  const upload = document.getElementById("backup-upload");
  let restored = false;

  async function api(path, options = {}) {
    const response = await fetch(path, { cache: "no-store", ...options });
    if (response.status === 413) {
      const error = new Error("Backup exceeds server upload limit");
      error.code = "size";
      throw error;
    }
    const result = await response.json();
    if (!response.ok) {
      const error = new Error(`Backup: HTTP ${response.status}`);
      error.code = ["database", "unsafe_path"].includes(result.error) ? "invalid" : result.error;
      throw error;
    }
    return result;
  }

  async function action(work) {
    panel.querySelectorAll("button, input").forEach((control) => { control.disabled = true; });
    status.textContent = copy.working;
    try {
      await work();
    } catch (error) {
      console.warn("HitRadar backup action failed", error);
      status.textContent = copy[error.code] || copy.failed;
    } finally {
      if (!restored) panel.querySelectorAll("button, input").forEach((control) => { control.disabled = false; });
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
      label.textContent = `${backup.name} (${(backup.size / 1024 / 1024).toLocaleString(document.documentElement.lang, { maximumFractionDigits: 2 })} MiB)`;
      const controls = document.createElement("div");
      controls.className = "backup-actions";
      const download = document.createElement("a");
      download.href = `/api/backups/${encodeURIComponent(backup.name)}`;
      download.textContent = copy.download;
      download.download = backup.name;
      const restore = document.createElement("button");
      restore.type = "button";
      restore.className = "secondary";
      restore.textContent = copy.restore;
      restore.addEventListener("click", () => {
        if (!window.confirm(`${backup.name}\n\n${copy.confirm}`)) return;
        action(async () => {
          const result = await api("/api/backups/restore", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ name: backup.name, confirmed: true }),
          });
          restored = true;
          status.textContent = `${copy.restored} ${result.safety_backup}`;
          document.getElementById("backup-login").hidden = false;
          list.replaceChildren();
        });
      });
      controls.append(download, restore);
      item.append(label, controls);
      list.append(item);
    }
  }

  document.getElementById("backup-create").addEventListener("click", () => action(async () => {
    await api("/api/backups", { method: "POST" });
    await refresh();
    status.textContent = copy.created;
  }));
  upload.addEventListener("submit", (event) => {
    event.preventDefault();
    const file = upload.elements.file.files[0];
    if (!file) return;
    action(async () => {
      if (file.size > 1024 ** 3) {
        const error = new Error("Backup upload exceeds 1 GiB");
        error.code = "size";
        throw error;
      }
      await api("/api/backups/upload", {
        method: "POST", headers: { "Content-Type": "application/zip" }, body: file,
      });
      upload.reset();
      await refresh();
      status.textContent = copy.uploaded;
    });
  });
  action(async () => {
    await refresh();
    status.textContent = "";
  });
})();
