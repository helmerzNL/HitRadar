const { ceremony, supported, errorMessage } = await import(`./passkey.js${new URL(import.meta.url).search}`);
const { inviteCode } = await import(`./auth-context.js${new URL(import.meta.url).search}`);
const copies = await fetch(`/static/security-messages.json${new URL(import.meta.url).search}`).then((r) => r.json());
const copy = copies[document.documentElement.lang] || copies.en;

const form = document.getElementById("passkey");
if ("serviceWorker" in navigator) {
  navigator.serviceWorker.register("/sw.js", { updateViaCache: "none" }).catch(console.warn);
}
if (form) {
  const { phase, failed, badCode, unavailable, retry } = form.dataset;
  const status = document.getElementById("auth-status");
  const button = form.querySelector("button");
  const invite = phase === "invite" ? inviteCode : null;
  const enabled = supported(phase !== "login") && (phase !== "invite" || invite);
  if (!enabled) {
    button.disabled = true;
    if (phase !== "setup") status.textContent = phase === "invite" && !invite ? badCode :
      !window.isSecureContext ? copy.passkeyOrigin : copy.passkeyBrowser || unavailable;
  }
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!enabled) return;
    status.textContent = "";
    button.disabled = true;
    try {
      const code = document.getElementById("setup-code");
      const fields = code ? { code: code.value } : invite ? { code: invite } : {};
      await ceremony(phase, fields);
      if (code) code.value = "";
      if (invite) location.replace(`/?lang=${document.documentElement.lang}`);
      else {
        const next = new URLSearchParams(location.search).get("next");
        const target = next?.startsWith("/oauth/authorize?") && new URL(next, location.origin);
        if (target && next.startsWith("/oauth/authorize?") &&
            target.origin === location.origin && target.pathname === "/oauth/authorize") {
          location.replace(target.href);
        } else location.reload();
      }
    } catch (error) {
      console.debug("Passkey ceremony did not complete", error.name);
      status.textContent = error.status === 401 && error.step === "options" && phase !== "login" ? badCode :
        error.status === 429 ? retry : error.status ? copy.passkeyCeremony || failed : errorMessage(error, copy);
    } finally {
      button.disabled = false;
    }
  });
}
