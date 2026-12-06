const panel = document.getElementById("mcp-apps");
if (panel) {
  const copy = panel.dataset;
  const toolTitles = JSON.parse(copy.toolTitles);
  const byId = (id) => document.getElementById(id);
  const status = byId("mcp-status");
  const settings = byId("mcp-settings");
  const content = ["mcp-connect-body", "mcp-tools-card", "mcp-connections-card"];
  let busy = false;
  let loaded = false;

  async function api(path = "", body) {
    const response = await fetch(`/api/auth/mcp${path}`, body === undefined ? { cache: "no-store" } : {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
    });
    if (!response.ok) throw new Error(`MCP settings failed: ${response.status}`);
    return response.json();
  }

  function report(error, target) {
    console.debug(error.message);
    target.textContent = copy.failed;
  }

  function hideContent() {
    content.forEach((id) => { byId(id).hidden = true; });
  }

  function setBusy(value) {
    busy = value;
    panel.setAttribute("aria-busy", String(value));
    settings?.querySelectorAll("button, input[type=checkbox]").forEach((control) => {
      control.disabled = value || !loaded;
    });
    byId("mcp-connections").querySelectorAll("button").forEach((button) => { button.disabled = value; });
    byId("mcp-retry").disabled = value;
  }

  async function refresh() {
    const data = await api();
    if (settings) {
      settings.elements.enabled.checked = data.enabled;
      byId("mcp-origin").value = new URL(data.url).origin;
    }
    loaded = true;
    byId("mcp-retry-action").hidden = true;
    hideContent();
    status.textContent = !data.available ? copy.noOwner : !data.enabled ? copy.disabled : "";
    if (!data.available || !data.enabled) return;

    byId("mcp-url").value = data.url;
    byId("mcp-warning").hidden = data.url.startsWith("https://");
    const shellUrl = "'" + data.url.replaceAll("'", "'\"'\"'") + "'";
    byId("mcp-cli").textContent = `claude mcp add \\\n  --transport http \\\n  hitradar \\\n  ${shellUrl}`;
    byId("mcp-vscode").textContent = JSON.stringify({
      servers: { hitradar: { type: "http", url: data.url } },
    }, null, 2);
    byId("mcp-tools").replaceChildren(...data.tools.map((tool) => {
      const title = toolTitles[tool.name];
      if (!title) throw new Error(`Missing MCP tool translation: ${tool.name}`);
      const li = document.createElement("li");
      const name = document.createElement("strong");
      name.textContent = title;
      const badge = document.createElement("span");
      badge.className = "badge";
      badge.textContent = copy.readOnly;
      li.append(name, badge);
      return li;
    }));
    const apps = data.apps.map((app) => {
      const li = document.createElement("li");
      const name = document.createElement("strong");
      name.textContent = app.name;
      const action = document.createElement("div");
      action.className = "stack";
      const result = document.createElement("p");
      result.setAttribute("role", "status");
      const button = document.createElement("button");
      button.type = "button";
      button.className = "secondary";
      button.textContent = copy.revoke;
      button.disabled = busy;
      button.addEventListener("click", async () => {
        if (busy || !window.confirm(copy.confirm)) return;
        setBusy(true);
        result.textContent = copy.loading;
        byId("mcp-connections-status").textContent = "";
        try {
          await api(`/apps/${encodeURIComponent(app.id)}/remove`, {});
          // Remove revoked access immediately, even if the following status read fails.
          li.remove();
          byId("mcp-connections-status").textContent = copy.revoked;
          await refresh();
        } catch (error) {
          report(error, li.isConnected ? result : byId("mcp-connections-status"));
          byId("mcp-retry-action").hidden = false;
        } finally { setBusy(false); }
      });
      action.append(button, result);
      li.append(name, action);
      return li;
    });
    if (!apps.length) {
      const li = document.createElement("li");
      li.textContent = copy.empty;
      apps.push(li);
    }
    byId("mcp-connections").replaceChildren(...apps);
    content.forEach((id) => { byId(id).hidden = false; });
  }

  byId("mcp-copy").addEventListener("click", async () => {
    const button = byId("mcp-copy");
    button.disabled = true;
    const result = byId("mcp-copy-status");
    result.textContent = copy.loading;
    try {
      await navigator.clipboard.writeText(byId("mcp-url").value);
      result.textContent = copy.copied;
    } catch (error) {
      byId("mcp-url").select();
      report(error, result);
    } finally { button.disabled = false; }
  });

  settings?.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (busy) return;
    const enabled = settings.elements.enabled.checked;
    const result = byId("mcp-settings-status");
    setBusy(true);
    result.textContent = copy.loading;
    try {
      await api("/settings", { enabled });
      hideContent();
      await refresh();
      result.textContent = copy.saved;
    } catch (error) {
      report(error, result);
      hideContent();
      status.textContent = copy.failed;
      byId("mcp-retry-action").hidden = false;
    } finally { setBusy(false); }
  });

  async function load() {
    if (busy) return;
    setBusy(true);
    status.textContent = copy.loading;
    try {
      await refresh();
    } catch (error) {
      hideContent();
      report(error, status);
      byId("mcp-retry-action").hidden = false;
    } finally { setBusy(false); }
  }
  byId("mcp-retry").addEventListener("click", load);
  load();
}
