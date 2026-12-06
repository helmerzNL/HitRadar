const fields = new URLSearchParams(location.search);
history.replaceState(null, "", location.pathname);
(async () => {
  let locale = "en";
  try { locale = localStorage.getItem("hitradar-auth-locale") || "en"; }
  catch { /* Storage is optional. */ }
  const copies = await fetch("/static/security-messages.json", { cache: "no-store" }).then((r) => r.json());
  const copy = copies[locale] || copies.en;
  document.documentElement.lang = locale;
  const status = document.getElementById("oidc-status");
  status.textContent = copy.working;
  try {
    const response = await fetch("/api/auth/oidc/finish", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ state: fields.get("state"), code: fields.get("code") }),
    });
    if (!response.ok) throw new Error("OIDC rejected");
    const result = await response.json();
    const target = new URL(result.next, location.origin);
    if (target.origin !== location.origin) throw new Error("Invalid return path");
    if (target.pathname === "/") target.searchParams.set("lang", locale);
    location.replace(target.href);
  } catch {
    status.textContent = copy.failed;
  }
})();
