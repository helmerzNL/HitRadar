export function supported(create) {
  const method = create ? "parseCreationOptionsFromJSON" : "parseRequestOptionsFromJSON";
  return Boolean(window.isSecureContext && window.PublicKeyCredential?.[method]);
}

export function errorMessage(error, copy) {
  if (!window.isSecureContext) return copy.passkeyOrigin;
  if (error.name === "SecurityError") return copy.passkeyRp;
  if (error.name === "NotAllowedError" || error.name === "AbortError") return copy.passkeyCeremony;
  if (error.name === "NotSupportedError") return copy.passkeyBrowser;
  return copy.passkeyCeremony;
}

export async function ceremony(phase, fields = {}) {
  const create = phase !== "login" && phase !== "authorize";
  const send = async (step, body) => {
    const response = await fetch(`/api/auth/${phase}/${step}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    if (!response.ok) throw Object.assign(new Error(`WebAuthn: ${response.status}`),
      { status: response.status, step });
    return response.json();
  };
  const { ticket, options } = await send("options", fields);
  const method = create ? "parseCreationOptionsFromJSON" : "parseRequestOptionsFromJSON";
  const publicKey = PublicKeyCredential[method](options);
  const credential = await navigator.credentials[create ? "create" : "get"]({ publicKey });
  if (!credential) throw new Error("Missing credential");
  await send("verify", { ticket, credential: credential.toJSON() });
}
