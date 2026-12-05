"use strict";

const byId = (id) => document.getElementById(id) ?? { dataset: {}, hidden: false, disabled: false, textContent: "", addEventListener() {} };
const copy = byId("copy").dataset;
const body = document.body.dataset;
const status = (key) => { byId("push-status").textContent = copy[key]; };
const show = (id, visible) => { byId(id).hidden = !visible; };
byId("logout").addEventListener("click", async (event) => {
  const button = event.currentTarget;
  button.disabled = true;
  try {
    const response = await fetch("/api/auth/logout", { method: "POST" });
    if (!response.ok) throw new Error(`Logout: HTTP ${response.status}`);
    location.reload();
  } catch (error) {
    console.warn("Could not sign out", error);
    byId("logout-status").textContent = button.dataset.error;
    button.disabled = false;
  }
});
let installPrompt;

window.addEventListener("beforeinstallprompt", (event) => {
  event.preventDefault();
  installPrompt = event;
  show("install", true);
});
window.addEventListener("appinstalled", () => show("install", false));
byId("install").addEventListener("click", async () => {
  try { await installPrompt?.prompt(); }
  catch (error) { console.warn("Could not open the installation prompt", error); }
  finally { installPrompt = null; show("install", false); }
});

function applicationKey(value) {
  const padded = value.replace(/-/g, "+").replace(/_/g, "/").padEnd(Math.ceil(value.length / 4) * 4, "=");
  return Uint8Array.from(atob(padded), (char) => char.charCodeAt(0));
}

async function setupPush(registration) {
  if (!("PushManager" in window) || !("Notification" in window)) return status("pushUnavailable");
  if (!body.vapid) return status("pushUnconfigured");

  const render = async () => {
    const subscription = await registration.pushManager.getSubscription();
    const denied = Notification.permission === "denied";
    show("subscribe", !subscription && !denied);
    show("unsubscribe", Boolean(subscription));
    show("test-push", Boolean(subscription) && !denied);
    status(denied ? "pushBlocked" : subscription ? "pushEnabled" : "pushHelp");
  };
  const handle = (id, action) => {
    byId(id).addEventListener("click", async () => {
      for (const button of ["subscribe", "unsubscribe", "test-push"]) byId(button).disabled = true;
      try { await action(); }
      catch (error) { console.warn("Web Push action failed", error); status("pushError"); }
      finally {
        for (const button of ["subscribe", "unsubscribe", "test-push"]) byId(button).disabled = false;
      }
    });
  };
  handle("subscribe", async () => {
    if (await Notification.requestPermission() === "granted") {
      await registration.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: applicationKey(body.vapid) });
    }
    await render();
  });
  handle("unsubscribe", async () => {
    const subscription = await registration.pushManager.getSubscription();
    if (subscription && !(await subscription.unsubscribe())) throw new Error("Unsubscribe refused");
    await render();
  });
  handle("test-push", async () => {
    const subscription = await registration.pushManager.getSubscription();
    if (!subscription) return render();
    const response = await fetch("/api/push/test", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ subscription, locale: document.documentElement.lang }),
    });
    if (response.status === 410) {
      await subscription.unsubscribe();
      await render();
      return status("pushExpired");
    }
    const results = { 204: "pushSent", 429: "pushBusy" };
    status(results[response.status] || "pushError");
  });
  await render();
}

let registration;
let reloadRequested = false;

function offerReload() {
  show("reload", true);
}

async function setupWorker() {
  if (!window.isSecureContext || !("serviceWorker" in navigator)) return status("pushUnavailable");
  navigator.serviceWorker.addEventListener("controllerchange", () => {
    if (reloadRequested) location.reload();
  });
  registration = await navigator.serviceWorker.register("/sw.js", { updateViaCache: "none" });
  if (registration.waiting && navigator.serviceWorker.controller) offerReload();
  registration.addEventListener("updatefound", () => {
    const worker = registration.installing;
    worker?.addEventListener("statechange", () => {
      if (worker.state === "installed" && navigator.serviceWorker.controller) offerReload();
    });
  });
  await setupPush(await navigator.serviceWorker.ready);
}

byId("reload-now").addEventListener("click", () => {
  if (registration?.waiting) {
    reloadRequested = true;
    registration.waiting.postMessage("activate");
  } else location.reload();
});

let dismissed;
const releaseDialog = byId("release");
function dismissRelease() {
  dismissed = byId("release-version").textContent;
  try { localStorage.setItem("hitradar.dismissedRelease", dismissed); }
  catch (error) { console.debug("Cannot persist release dismissal", error); }
}
releaseDialog.addEventListener("cancel", dismissRelease);
releaseDialog.querySelector("form").addEventListener("submit", dismissRelease);

async function getJSON(path) {
  const response = await fetch(path, { cache: "no-store" });
  if (!response.ok) throw new Error(`${path}: HTTP ${response.status}`);
  return response.json();
}

async function checkRelease() {
  if (body.owner !== "true") return;
  try {
    const { available, latest, url, error } = await getJSON("/api/update");
    show("update-error", Boolean(error));
    if (!available || releaseDialog.open) return;
    try { dismissed ||= localStorage.getItem("hitradar.dismissedRelease"); }
    catch (storageError) { console.debug("Cannot read release dismissal", storageError); }
    if (latest === dismissed) return;
    byId("release-version").textContent = latest;
    byId("release-link").href = url;
    releaseDialog.showModal();
  } catch (error) {
    console.warn("Could not check for a GitHub release", error);
    show("update-error", true);
  }
}

async function checkRunningBuild() {
  try {
    const { build } = await getJSON("/api/version");
    if (build !== body.build) offerReload();
    await registration?.update();
  } catch (error) { console.debug("Could not check the running build", error); }
}

setupWorker().catch((error) => { console.warn("Service worker setup failed", error); status("pushError"); });
checkRelease();
const check = () => { if (!document.hidden) { checkRelease(); checkRunningBuild(); } };
document.addEventListener("visibilitychange", check);
setInterval(check, 15 * 60 * 1000);
