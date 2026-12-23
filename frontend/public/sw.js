// Krikbuzz Live service worker: the app opens offline and shows the saved scorecard.
// Live data (API and WebSocket) always goes to the network; the app keeps its
// own saved copy of the last score in localStorage for when that fails.
const CACHE = "krikbuzz-shell-v3";
const SHELL = ["/", "/manifest.webmanifest", "/icon.svg", "/icon-192.png"];

self.addEventListener("install", (event) => {
  event.waitUntil(caches.open(CACHE).then((c) => c.addAll(SHELL)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
      .then(() => self.clients.claim()),
  );
});

self.addEventListener("fetch", (event) => {
  const url = new URL(event.request.url);
  if (event.request.method !== "GET" || url.origin !== location.origin) return;
  if (url.pathname.startsWith("/api/") || url.pathname.startsWith("/ws")) return;
  if (url.pathname.startsWith("/assets/")) {
    // Built files have a hash in their name, so a cached copy is always right.
    event.respondWith(caches.match(event.request).then((hit) => hit || fetch(event.request).then((res) => {
      const copy = res.clone();
      caches.open(CACHE).then((c) => c.put(event.request, copy));
      return res;
    })));
    return;
  }
  if (event.request.mode === "navigate") {
    // Pages: network first, so the score inside the page is fresh; cache when offline.
    event.respondWith(fetch(event.request).then((res) => {
      const copy = res.clone();
      caches.open(CACHE).then((c) => c.put("/", copy));
      return res;
    }).catch(() => caches.match("/")));
  }
});

// Wicket alerts sent by the server (Web Push). They arrive even when no tab is open.
self.addEventListener("push", (event) => {
  let alert = {};
  try {
    alert = event.data ? event.data.json() : {};
  } catch {
    alert = { body: event.data ? event.data.text() : "" };
  }
  event.waitUntil(self.registration.showNotification(alert.title || "Krikbuzz Live", {
    body: alert.body || "",
    tag: alert.tag || "wicket", // the next wicket replaces this alert instead of piling up
    renotify: true,
    icon: "/icon-192.png",
    badge: "/icon-192.png",
    data: { url: alert.url || "/" },
  }));
});

// A tap on an alert opens that match, or brings its open tab to the front.
self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const url = new URL((event.notification.data && event.notification.data.url) || "/", self.location.origin).href;
  event.waitUntil(self.clients.matchAll({ type: "window", includeUncontrolled: true }).then((list) => {
    const open = list.find((c) => c.url.split("#")[0] === url);
    return open ? open.focus() : self.clients.openWindow(url);
  }));
});
