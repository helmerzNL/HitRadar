"use strict";

const form = document.getElementById("passkey");
if ("serviceWorker" in navigator) {
  navigator.serviceWorker.register("/sw.js", { updateViaCache: "none" }).catch(console.warn);
}
if (form) {
  const { phase, failed, badCode, unavailable, retry } = form.dataset;
  const status = document.getElementById("auth-status");
  const button = form.querySelector("button");
  const create = phase === "setup";
  const parse = create ? "parseCreationOptionsFromJSON" : "parseRequestOptionsFromJSON";
  if (!window.isSecureContext || !window.PublicKeyCredential?.[parse]) {
    button.disabled = true;
    status.textContent = unavailable;
  }
  const post = (step, body) => fetch(`/api/auth/${phase}/${step}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    status.textContent = "";
    button.disabled = true;
    try {
      const code = document.getElementById("setup-code");
      const response = await post("options", code ? { code: code.value } : {});
      if (!response.ok) {
        status.textContent = response.status === 401 && create ? badCode : response.status === 429 ? retry : failed;
        return;
      }
      if (code) code.value = "";
      const { ticket, options } = await response.json();
      const publicKey = PublicKeyCredential[parse](options);
      const credential = await navigator.credentials[create ? "create" : "get"]({ publicKey });
      if (!credential || !(await post("verify", { ticket, credential: credential.toJSON() })).ok) {
        status.textContent = failed;
        return;
      }
      location.reload();
    } catch (error) {
      console.debug("Passkey ceremony did not complete", error.name);
      status.textContent = failed;
    } finally {
      button.disabled = false;
    }
  });
}
