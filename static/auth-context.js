export const inviteCode = new URLSearchParams(location.hash.slice(1)).get("invite");
if (inviteCode) history.replaceState(null, "", location.pathname + location.search);

export function loginTarget() {
  const home = `/?lang=${document.documentElement.lang}`;
  const next = new URLSearchParams(location.search).get("next");
  if (!next?.startsWith("/oauth/authorize?")) return home;
  const target = new URL(next, location.origin);
  return target.origin === location.origin && target.pathname === "/oauth/authorize" ? next : home;
}
