const suffix = new URL(import.meta.url).search;
const { ceremony, supported } = await import(`./passkey.js${suffix}`);
const { inviteCode, loginTarget } = await import(`./auth-context.js${suffix}`);
const translations = await fetch(`/static/security-messages.json${suffix}`).then((r) => r.json());
const copy = translations[document.documentElement.lang] || translations.en;
const root = document.getElementById("security-methods");

function node(tag, text) {
  const element = document.createElement(tag);
  if (text) element.textContent = text;
  return element;
}
function field(form, name, text, type = "text", autocomplete = "off") {
  const label = node("label", text);
  const input = node("input");
  Object.assign(input, { name, type, required: true, autocomplete });
  if (name === "username") {
    input.pattern = "[a-z0-9][a-z0-9_.\\-]{2,63}";
    input.maxLength = 64;
    input.autocapitalize = "none";
  }
  if (name === "password") input.maxLength = 256;
  if (name === "otp") {
    input.inputMode = "numeric";
    input.pattern = "[0-9]{6}";
    input.maxLength = 6;
  }
  label.append(input);
  form.append(label);
  return input;
}
async function send(path, body) {
  const response = await fetch(`/api/auth/${path}`, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  });
  if (!response.ok) {
    const result = await response.json().catch(() => ({}));
    throw new Error(result.error === "remaining_method_required" ? copy.methodGuard : copy.failed);
  }
  return response.json();
}
function button(text, action, form) {
  const result = node("button", text);
  result.type = "button";
  result.addEventListener("click", async (event) => {
    if (form) event.preventDefault();
    if (form && !form.reportValidity()) return;
    result.disabled = true;
    try { await action(); }
    catch (error) { status.textContent = error.message || copy.failed; }
    finally { result.disabled = false; }
  });
  return result;
}
const status = node("p");
status.setAttribute("role", "status");
status.setAttribute("aria-live", "polite");

export async function authorize() {
  const settings = await fetch("/api/auth/settings", { cache: "no-store" }).then((r) => {
    if (!r.ok) throw new Error(copy.failed);
    return r.json();
  });
  return new Promise((resolve, reject) => {
    const dialog = node("dialog");
    dialog.className = "security-dialog";
    const heading = node("h2", copy.reauthenticate);
    heading.id = "security-reauth-title";
    dialog.setAttribute("aria-labelledby", heading.id);
    dialog.append(heading);
    const error = node("p");
    error.setAttribute("role", "status");
    const done = () => { dialog.close(); dialog.remove(); resolve(); };
    if (settings.keys.length && supported(false)) {
      const passkey = node("button", copy.passkey);
      passkey.type = "button";
      passkey.onclick = async () => {
        passkey.disabled = true;
        try { await ceremony("authorize"); done(); }
        catch { error.textContent = copy.failed; }
        finally { passkey.disabled = false; }
      };
      dialog.append(passkey);
    }
    if (settings.password) {
      const form = node("form");
      form.className = "stack";
      const password = field(form, "password", copy.password, "password", "current-password");
      const otp = field(form, "otp", copy.otp, "text", "one-time-code");
      const submit = node("button", copy.confirm);
      submit.type = "submit";
      form.append(submit);
      form.onsubmit = async (event) => {
        event.preventDefault();
        submit.disabled = true;
        try {
          await send("password/authorize", { password: password.value, otp: otp.value });
          password.value = ""; otp.value = ""; done();
        } catch { error.textContent = copy.failed; }
        finally { submit.disabled = false; }
      };
      dialog.append(form);
    }
    const cancel = node("button", copy.cancel);
    cancel.type = "button";
    const cancelled = () => { dialog.remove(); reject(new Error(copy.cancel)); };
    cancel.onclick = cancelled;
    dialog.addEventListener("cancel", cancelled);
    dialog.append(error, cancel);
    document.body.append(dialog);
    dialog.showModal();
  });
}

async function enrollment(form, phase) {
  if (phase === "manage") await authorize();
  const values = Object.fromEntries(new FormData(form));
  const pending = await send("password/begin", {
    ...values, phase, code: phase === "invite" ? inviteCode : values.code,
  });
  form.reset();
  form.hidden = true;
  const panel = node("section");
  panel.className = "stack";
  panel.append(node("h3", copy.enroll), node("p", copy.enrollHelp));
  const secret = node("code", pending.secret);
  const link = node("a", copy.openAuthenticator);
  link.href = pending.uri;
  panel.append(secret, link);
  const confirmation = node("form");
  confirmation.className = "stack";
  const otp = field(confirmation, "otp", copy.otp, "text", "one-time-code");
  const confirm = node("button", copy.confirm);
  confirm.type = "submit";
  confirmation.append(confirm);
  confirmation.onsubmit = async (event) => {
    event.preventDefault();
    confirm.disabled = true;
    try {
      await send("password/finish", { state: pending.state, otp: otp.value });
      panel.remove();
      clearTimeout(expiry);
      location.replace(`/?lang=${document.documentElement.lang}`);
    } catch {
      // A failed confirmation consumes enrollment. Never reuse its secret.
      panel.remove();
      form.hidden = false;
      clearTimeout(expiry);
      status.textContent = copy.restartEnrollment;
    }
  };
  panel.append(confirmation);
  root.append(panel);
  const expiry = setTimeout(() => {
    panel.remove(); form.hidden = false; status.textContent = copy.restartEnrollment;
  }, 300000);
  otp.focus();
}

async function render() {
  const phase = root.dataset.phase;
  const settings = await fetch(phase === "manage" ? "/api/auth/settings" : "/api/auth/methods",
    { cache: "no-store" }).then((r) => r.json());
  const passwordEnabled = phase === "manage" ? settings.password_enabled : settings.password;
  const oidcEnabled = phase === "manage" ? settings.oidc_enabled : settings.oidc;
  root.append(node("h2", copy.title));
  if (passwordEnabled || phase === "manage") {
    const form = node("form");
    form.className = "stack";
    if (phase === "setup") field(form, "code", copy.setupCode, "password");
    const username = field(form, "username", copy.username, "text", "username");
    if (phase === "manage") username.value = settings.username;
    field(form, "password", copy.password, "password",
      phase === "login" ? "current-password" : "new-password");
    if (phase === "login") {
      field(form, "otp", copy.otp, "text", "one-time-code");
      const submit = node("button", copy.login);
      submit.type = "submit";
      form.append(submit);
      form.onsubmit = async (event) => {
        event.preventDefault();
        submit.disabled = true;
        try {
          await send("password/login", Object.fromEntries(new FormData(form)));
          form.reset(); location.replace(loginTarget());
        } catch { status.textContent = copy.failed; }
        finally { submit.disabled = false; }
      };
    } else {
      form.append(node("p", copy.passwordHelp));
      const setup = button(phase === "manage" ? copy.changePassword : copy.createPassword,
        () => enrollment(form, phase), form);
      setup.type = "submit";
      form.addEventListener("submit", (event) => event.preventDefault());
      form.append(setup);
    }
    if (phase === "manage" && settings.owner) {
      // The settings response is authoritative; the backend also enforces owner access.
      root.append(button(passwordEnabled ? copy.disablePassword : copy.enablePassword, async () => {
        if (!confirm(copy.toggleConfirm)) return;
        await authorize();
        await send("methods/password-enabled", { enabled: !passwordEnabled });
        location.reload();
      }));
    }
    root.append(form);
    if (phase === "manage" && settings.password) {
      root.append(button(copy.removePassword, async () => {
        if (!confirm(copy.removeConfirm)) return;
        await authorize();
        await send("methods/password/remove", {});
        location.reload();
      }));
    }
  }
  if (oidcEnabled && (phase === "login" || phase === "manage")) {
    root.append(button(phase === "manage" ? copy.linkOidc : copy.oidcLogin, async () => {
      if (phase === "manage") await authorize();
      const { url } = await send("oidc/start", {
        phase: phase === "manage" ? "link" : "login", next: loginTarget(),
      });
      try { localStorage.setItem("hitradar-auth-locale", document.documentElement.lang); }
      catch { /* Storage is optional; callback falls back to English. */ }
      location.assign(url);
    }));
  }
  if (phase === "manage" && settings.oidc_linked) {
    root.append(node("p", copy.oidcLinked));
    root.append(button(copy.unlinkOidc, async () => {
      if (!confirm(copy.removeConfirm)) return;
      await authorize();
      await send("methods/oidc/remove", {});
      location.reload();
    }));
  }
  root.append(status);
}
if (root) render().catch(() => { root.append(status); status.textContent = copy.failed; });
