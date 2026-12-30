/// <reference lib="webworker" />
import { cleanupOutdatedCaches, precacheAndRoute } from "workbox-precaching";
import { SHARE_PATH, parkShared } from "./shareInbox";

declare const self: ServiceWorkerGlobalScope;

// App shell only. /api and /ws always go to the network (live data must never be stale).
precacheAndRoute(self.__WB_MANIFEST);
// a new version waits until the app says so (its "New version · Reload" banner), then takes over at once
self.addEventListener("message", (e) => { if (e.data && e.data.type === "SKIP_WAITING") self.skipWaiting(); });
cleanupOutdatedCaches();

self.addEventListener("push", (event) => {
  const d = event.data?.json() ?? {};
  event.waitUntil(self.registration.showNotification(d.title ?? "PrintEase 3D", {
    body: d.body, tag: d.tag, data: { url: d.url ?? "/" },
    // `image` shows the camera frame on Android/desktop; iOS ignores it
    ...(d.image ? { image: d.image } : {}),
    icon: "/icon-192.png", badge: "/icon-192.png",
  } as NotificationOptions));
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const url = event.notification.data?.url ?? "/";
  event.waitUntil((async () => {
    const all = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
    const open = all.find((c) => new URL(c.url).origin === self.location.origin) as WindowClient | undefined;
    if (open) { await open.focus(); await open.navigate(url).catch(() => {}); return; }
    await self.clients.openWindow(url);
  })());
});

// Share sheet -> PrintEase 3D: park the shared files and open the app, which uploads them once it is signed in.
self.addEventListener("fetch", (event) => {
  const req = event.request;
  if (req.method !== "POST" || new URL(req.url).pathname !== SHARE_PATH) return;
  event.respondWith((async () => {
    try {
      const files = (await req.formData()).getAll("files").filter((f): f is File => f instanceof File);
      await parkShared(files);
    } catch { /* nothing parked: the app just opens */ }
    return Response.redirect("/#library", 303);
  })());
});
