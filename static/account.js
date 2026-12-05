const { ceremony, supported } = await import(`./passkey.js${new URL(import.meta.url).search}`);

const byId = (id) => document.getElementById(id);
const copy = byId("account-copy").dataset;
const settings = byId("settings-dialog");

async function request(path, body) {
  const options = body === undefined ? { cache: "no-store" } : { method: "POST" };
  if (body instanceof Blob) options.body = body;
  else if (body !== undefined) {
    options.headers = { "Content-Type": "application/json" };
    options.body = JSON.stringify(body);
  }
  const response = await fetch(`/api/auth/${path}`, options);
  if (response.status === 401) location.reload();
  if (!response.ok) throw new Error(`Account request failed: ${response.status}`);
  return response.json();
}

function item(text, action) {
  const li = document.createElement("li");
  li.textContent = text;
  if (action) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "secondary";
    button.textContent = copy.remove;
    button.addEventListener("click", async () => {
      if (!window.confirm(copy.confirm)) return;
      button.disabled = true;
      try {
        await request(action, {});
        byId("invite-result").hidden = true;
        byId("invite-url").value = "";
        await refresh();
        byId("users-status").textContent = copy.saved;
      } catch {
        byId("users-status").textContent = copy.failed;
        button.disabled = false;
      }
    });
    li.append(button);
  }
  return li;
}

async function refresh() {
  const { keys, users, invites } = await request("settings");
  byId("account-keys").replaceChildren(...keys.map((name) => item(name)));
  if (users) {
    byId("account-users").replaceChildren(...users.map(({ id, name }) =>
      item(`${name} — ${id === "owner" ? copy.owner : copy.member}`, id === "owner" ? "" : `users/${id}/remove`)));
    byId("account-invites").replaceChildren(...invites.map(({ id, name }) => item(name, `invites/${id}/remove`)));
  }
}

for (const button of document.querySelectorAll("[data-dialog]")) {
  button.addEventListener("click", () => {
    byId("profile-menu").open = false;
    byId(button.dataset.dialog).showModal();
    if (settings.open) refresh().catch(() => { byId("keys-status").textContent = copy.failed; });
  });
}

const menu = byId("profile-menu");
document.addEventListener("click", (event) => { if (!menu.contains(event.target)) menu.open = false; });
document.addEventListener("keydown", (event) => { if (event.key === "Escape") menu.open = false; });

function formAction(id, statusId, action) {
  const form = byId(id);
  if (!form) return;
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const button = form.querySelector('button[type="submit"]');
    const status = byId(statusId);
    button.disabled = true;
    status.textContent = "";
    try { await action(form); status.textContent = copy.saved; }
    catch (error) { console.debug(error.message); status.textContent = error.userMessage || copy.failed; }
    finally { button.disabled = false; }
  });
}

formAction("profile-form", "profile-status", async (form) => {
  const name = form.elements.name.value.trim();
  if (!name) throw new Error("Missing name");
  const photo = form.elements.photo.files[0];
  if (photo || form.elements.removePhoto?.checked) {
    try { await request("avatar", photo || new Blob()); }
    catch { throw Object.assign(new Error("Avatar upload rejected"), { userMessage: copy.photoError }); }
  }
  await request("profile", { name });
  location.reload();
});
formAction("add-passkey", "keys-status", async (form) => {
  if (!supported(true) || !supported(false)) throw Object.assign(new Error("WebAuthn unavailable"), { userMessage: copy.unavailable });
  await ceremony("authorize");
  await ceremony("add", { name: form.elements.name.value });
  form.reset();
  await refresh();
});
formAction("create-invite", "users-status", async (form) => {
  const { url } = await request("invites", { name: form.elements.name.value });
  byId("invite-url").value = url;
  byId("invite-result").hidden = false;
  byId("invite-url").select();
  form.reset();
  await refresh();
});
