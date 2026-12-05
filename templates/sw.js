// HitRadar build {{ build }}
self.addEventListener("message", (event) => {
  if (event.data === "activate") event.waitUntil(self.skipWaiting());
});

self.addEventListener("activate", (event) => event.waitUntil(self.clients.claim()));

self.addEventListener("push", (event) => {
  let message = {};
  try { message = event.data?.json() || {}; } catch (error) { console.warn("Invalid push data", error); }
  event.waitUntil(self.registration.showNotification(message.title || "HitRadar", {
    body: message.body || "",
    icon: "/static/icon-192.png",
    tag: "hitradar-test",
    silent: true,
  }));
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  event.waitUntil((async () => {
    const windows = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
    const client = windows.find(({ url }) => new URL(url).pathname === "/");
    if (client) await client.focus();
    else await self.clients.openWindow("/");
  })());
});
