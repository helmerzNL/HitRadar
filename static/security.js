const suffix = new URL(import.meta.url).search;
const { ceremony, supported, errorMessage } = await import(`./passkey.js${suffix}`);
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
  input.spellcheck = false;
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
    throw new Error(result.error === "remaining_method_required" ? copy.methodGuard :
      result.error === "setup_bad_code" ? copy.badSetupCode :
      result.error === "provider_configuration_failed" ? copy.providerConfigurationFailed :
      result.error === "provider_unavailable" ? copy.providerUnavailable : copy.failed);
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

function restartSetup() {
  document.getElementById("setup-gate").hidden = false;
  document.getElementById("setup-choices").hidden = true;
  document.getElementById("setup-method-screen").hidden = true;
  document.getElementById("setup-back").disabled = false;
  document.getElementById("setup-code").focus();
}

export async function authorize() {
  const settings = await fetch("/api/auth/settings", { cache: "no-store" }).then((r) => {
    if (!r.ok) throw new Error(copy.failed);
    return r.json();
  });
  // This is a server-validated, single-use authorization window, not an OIDC login shortcut.
  if (settings.step_up) return;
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
        catch (failure) { error.textContent = errorMessage(failure, copy); }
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
    if (settings.oidc_enabled && settings.oidc_linked) {
      dialog.append(node("p", copy.oidcFreshHelp));
      const oidc = node("button", copy.oidcFresh);
      oidc.type = "button";
      oidc.onclick = async () => {
        oidc.disabled = true;
        try { await redirectOidc("authorize"); }
        catch (failure) { error.textContent = failure.message; oidc.disabled = false; }
      };
      dialog.append(oidc);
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
    ...values, phase, code: phase === "invite" ? inviteCode :
      phase === "setup" ? document.getElementById("setup-code").value : values.code,
  });
  if (phase === "setup") document.getElementById("setup-code").value = "";
  form.reset();
  form.hidden = true;
  if (phase === "setup") {
    for (const choice of document.querySelectorAll("#setup-choices input")) choice.disabled = true;
    document.getElementById("setup-back").disabled = true;
  }
  const panel = node("section");
  panel.className = "stack";
  panel.append(node(phase === "setup" ? "h2" : "h3", copy.enroll), node("p", copy.enrollHelp));
  const qr = node("img");
  qr.className = "mfa-qr";
  qr.src = pending.qr;
  qr.alt = copy.qrAlt;
  qr.width = qr.height = 240;
  panel.append(qr);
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
      if (phase === "setup") {
        restartSetup();
      }
    }
  };
  panel.append(confirmation);
  form.parentElement.append(panel);
  const expiry = setTimeout(() => {
    panel.remove(); form.hidden = false; status.textContent = copy.restartEnrollment;
    if (phase === "setup") {
      restartSetup();
    }
  }, 300000);
  otp.focus();
}

async function redirectOidc(phase) {
  const { url } = await send("oidc/start", {
    phase, next: loginTarget(),
    code: phase === "setup" ? document.getElementById("setup-code").value : undefined,
  });
  try { localStorage.setItem("hitradar-auth-locale", document.documentElement.lang); }
  catch { /* Storage is optional; callback falls back to English. */ }
  location.assign(url);
}

function providerForm(parent, phase, config, grant, onSaved) {
  const form = node("form");
  form.className = "stack";
  form.append(node(phase === "setup" ? "h2" : "h3", copy.configureOidc), node("p", copy.callbackHelp));
  form.append(node("code", config.callback));
  const issuer = field(form, "issuer", copy.issuer, "url");
  issuer.value = config.issuer;
  const client = field(form, "client_id", copy.clientId);
  client.value = config.client_id;
  const secret = field(form, "secret", copy.clientSecret, "password", "new-password");
  secret.required = false;
  form.append(node("p", copy.secretHelp));
  let clear;
  if (config.secret_set) {
    const label = node("label");
    label.className = "setup-choice";
    clear = node("input");
    Object.assign(clear, { type: "checkbox", name: "clear_secret" });
    clear.addEventListener("change", () => {
      secret.disabled = clear.checked;
      if (clear.checked) secret.value = "";
    });
    label.append(clear, document.createTextNode(copy.clearSecret));
    form.append(label);
  }
  const save = node("button", copy.saveProvider);
  save.type = "submit";
  form.append(save);
  form.onsubmit = async (event) => {
    event.preventDefault(); save.disabled = true;
    try {
      if (phase === "manage") await authorize();
      await send("oidc/configure", {
        phase, state: grant, ...Object.fromEntries(new FormData(form)),
        clear_secret: Boolean(clear?.checked),
      });
      secret.value = "";
      status.textContent = copy.providerSaved;
      onSaved();
    } catch (error) {
      status.textContent = error.message;
      // Setup grants are consumed by attempts, including failed discovery.
      if (phase === "setup") {
        form.hidden = true;
        restartSetup();
      }
    } finally { save.disabled = false; }
  };
  parent.append(form);
}

async function render() {
  const phase = root.dataset.phase;
  const settings = await fetch(phase === "manage" ? "/api/auth/settings" : "/api/auth/methods",
    { cache: "no-store" }).then((r) => r.json());
  const passwordEnabled = phase === "manage" ? settings.password_enabled : settings.password;
  const oidcEnabled = phase === "manage" ? settings.oidc_enabled : settings.oidc;
  let passwordPanel = root;
  let oidcPanel = root;
  if (phase === "setup") {
    const gate = document.getElementById("setup-gate");
    const gateButton = gate.querySelector("button");
    gateButton.textContent = copy.setupContinue;
    const chooser = node("fieldset");
    chooser.hidden = true;
    chooser.className = "stack";
    chooser.id = "setup-choices";
    chooser.append(node("legend", copy.chooseMethod));
    const passkeyPanel = document.getElementById("passkey");
    passkeyPanel.querySelector("button").textContent = copy.createPasskey;
    if (!supported(true)) passkeyPanel.append(node("p",
      window.isSecureContext ? copy.passkeyBrowser : copy.passkeyOrigin));
    passwordPanel = node("section"); oidcPanel = node("section");
    passwordPanel.className = oidcPanel.className = "stack";
    passwordPanel.hidden = oidcPanel.hidden = true;
    const screen = node("section");
    screen.id = "setup-method-screen";
    screen.className = "stack";
    screen.hidden = true;
    const heading = node("h2");
    heading.tabIndex = -1;
    const next = node("button", copy.next);
    next.type = "button";
    next.disabled = true;
    next.id = "setup-next";
    const choices = [
      ["passkey", copy.passkey, passkeyPanel, true],
      ["password", copy.passwordChoice, passwordPanel, passwordEnabled],
      ["oidc", copy.oidcLogin, oidcPanel, true],
    ];
    for (const [value, text, panel, available] of choices) {
      const label = node("label");
      const radio = node("input");
      Object.assign(radio, { type: "radio", name: "setup-method", value, disabled: !available });
      radio.addEventListener("change", () => {
        next.disabled = false;
        status.textContent = "";
      });
      label.className = "setup-choice";
      label.append(radio, document.createTextNode(text));
      chooser.append(label);
    }
    if (!passwordEnabled) chooser.append(node("p", copy.passwordUnavailable));
    chooser.append(next);
    next.addEventListener("click", () => {
      const selected = chooser.querySelector("input:checked");
      if (!selected || selected.disabled) return;
      for (const [value, text, panel] of choices) {
        panel.hidden = value !== selected.value;
        if (value === selected.value) heading.textContent = text;
      }
      chooser.hidden = true;
      screen.hidden = false;
      status.textContent = "";
      heading.focus();
    });
    const back = node("button", copy.back);
    back.type = "button";
    back.id = "setup-back";
    back.addEventListener("click", () => {
      screen.hidden = true;
      chooser.hidden = false;
      for (const [, , panel] of choices) panel.hidden = true;
      status.textContent = "";
      chooser.querySelector("input:checked")?.focus();
    });
    screen.append(heading, passkeyPanel, passwordPanel, oidcPanel, back);
    oidcPanel.append(node("p", copy.oidcSetupHelp));
    const oidcStart = button(copy.oidcLogin, () => redirectOidc("setup"));
    oidcStart.disabled = !oidcEnabled;
    oidcPanel.append(oidcStart);
    let configurationForm;
    gate.onsubmit = async (event) => {
      event.preventDefault();
      gateButton.disabled = true;
      try {
        const grant = await send("setup/gate", { code: document.getElementById("setup-code").value });
        configurationForm?.remove();
        providerForm(oidcPanel, "setup", grant.configuration, grant.state, () => {
          oidcStart.disabled = false;
          configurationForm.remove();
        });
        configurationForm = oidcPanel.querySelector("form");
        gate.hidden = true;
        chooser.hidden = false;
        screen.hidden = true;
        back.disabled = false;
        next.disabled = true;
        for (const input of chooser.querySelectorAll("input")) {
          input.disabled = input.value === "password" && !passwordEnabled;
          input.checked = false;
        }
        for (const [, , panel] of choices) panel.hidden = true;
        chooser.querySelector("input:not(:disabled)").focus();
        status.textContent = "";
      } catch (error) {
        status.textContent = error.message;
        document.getElementById("setup-code").focus();
      }
      finally { gateButton.disabled = false; }
    };
    root.append(chooser, screen);
  } else root.append(node("h2", copy.title));
  if (passwordEnabled || phase === "manage") {
    const form = node("form");
    form.className = "stack";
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
    passwordPanel.append(form);
    if (phase === "manage" && settings.password) {
      root.append(button(copy.removePassword, async () => {
        if (!confirm(copy.removeConfirm)) return;
        await authorize();
        await send("methods/password/remove", {});
        location.reload();
      }));
    }
  }
  if (oidcEnabled && ["login", "manage"].includes(phase)) {
    oidcPanel.append(button(phase === "manage" ? copy.linkOidc : copy.oidcLogin, async () => {
      if (phase === "manage") await authorize();
      await redirectOidc(phase === "manage" ? "link" : phase);
    }));
  }
  if (phase === "manage" && settings.owner) {
    const configure = button(copy.configureOidc, async () => {
      await authorize();
      const config = await send("oidc/configuration", {});
      providerForm(root, "manage", config, undefined, () => location.reload());
      configure.hidden = true;
    });
    root.append(configure);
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
