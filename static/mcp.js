const panel = document.getElementById("mcp-apps");
if (panel) {
  const copy = panel.dataset;
  const byId = (id) => document.getElementById(id);
  const status = byId("mcp-status");
  async function api(path = "", body) {
    const response = await fetch(`/api/auth/mcp${path}`, body === undefined ? { cache: "no-store" } : {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
    });
    if (!response.ok) throw new Error(`MCP settings failed: ${response.status}`);
    return response.json();
  }
  async function refresh() {
    const data = await api();
    byId("mcp-url").value = data.url;
    byId("mcp-warning").hidden = data.url.startsWith("https://");
    byId("mcp-cli").textContent = `claude mcp add --transport http hitradar ${data.url}`;
    byId("mcp-vscode").textContent = JSON.stringify({ servers: { hitradar: { type: "http", url: data.url } } });
    byId("mcp-tools").replaceChildren(...data.tools.map((tool) => {
      const li = document.createElement("li");
      li.textContent = `${tool.name}: ${tool.description}`;
      return li;
    }));
    const apps = data.apps.map((app) => {
      const li = document.createElement("li");
      li.textContent = app.name;
      const button = document.createElement("button");
      button.type = "button";
      button.className = "secondary";
      button.textContent = copy.revoke;
      button.addEventListener("click", async () => {
        if (!window.confirm(copy.confirm)) return;
        button.disabled = true;
        try {
          await api(`/apps/${encodeURIComponent(app.id)}/remove`, {});
          await refresh();
          status.textContent = copy.saved;
        } catch (error) {
          console.debug(error.message);
          status.textContent = copy.failed;
          button.disabled = false;
        }
      });
      li.append(button);
      return li;
    });
    if (!apps.length) {
      const li = document.createElement("li");
      li.textContent = copy.empty;
      apps.push(li);
    }
    byId("mcp-connections").replaceChildren(...apps);
    if (byId("mcp-settings")) byId("mcp-settings").elements.enabled.checked = data.enabled;
    status.textContent = data.enabled && data.available ? "" : copy.disabled;
  }
  byId("mcp-copy").addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(byId("mcp-url").value);
      status.textContent = copy.saved;
    } catch (error) {
      console.debug(error.message);
      byId("mcp-url").select();
      status.textContent = copy.failed;
    }
  });
  byId("mcp-settings")?.addEventListener("submit", async (event) => {
    event.preventDefault();
    const form = event.currentTarget;
    const button = form.querySelector("button");
    button.disabled = true;
    try {
      await api("/settings", { enabled: form.elements.enabled.checked });
      await refresh();
      status.textContent = copy.saved;
    } catch (error) {
      console.debug(error.message);
      status.textContent = copy.failed;
    } finally { button.disabled = false; }
  });
  refresh().catch((error) => { console.debug(error.message); status.textContent = copy.failed; });
}
