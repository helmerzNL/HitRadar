export function supported(create) {
  const method = create ? "parseCreationOptionsFromJSON" : "parseRequestOptionsFromJSON";
  return Boolean(window.isSecureContext && window.PublicKeyCredential?.[method]);
}

export async function ceremony(phase, fields = {}) {
  const create = phase !== "login" && phase !== "authorize";
  const send = async (step, body) => {
    const response = await fetch(`/api/auth/${phase}/${step}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    if (!response.ok) throw Object.assign(new Error(`WebAuthn: ${response.status}`), { status: response.status });
    return response.json();
  };
  const { ticket, options } = await send("options", fields);
  const method = create ? "parseCreationOptionsFromJSON" : "parseRequestOptionsFromJSON";
  const publicKey = PublicKeyCredential[method](options);
  const credential = await navigator.credentials[create ? "create" : "get"]({ publicKey });
  if (!credential) throw new Error("Missing credential");
  await send("verify", { ticket, credential: credential.toJSON() });
}
