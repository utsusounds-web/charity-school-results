/* Charity School Results service worker.
   - Static assets: cache-first.
   - Teacher pages: network-first, with the last successful copy kept so a
     teacher can reopen a page she has already visited while the network or the
     server is down. Entries never leave the phone and are capped in number.
*/
const SHELL = "schoolresult-shell-v3";
const PAGES = "schoolresult-pages-v1";
const MAX_PAGES = 40;

const ASSETS = [
  "/static/css/app.css",
  "/static/css/mobile.css",
  "/static/mobile/common.js",
  "/static/mobile/sheet.js",
  "/static/mobile/pending.js",
  "/static/mobile/remarks.js",
  "/static/img/favicon.svg",
  "/static/img/icon-192.png",
  "/m/offline/"
];

const NO_PAGE_CACHE = ["/m/offline/", "/m/join/", "/m/setup/", "/m/sw.js", "/m/manifest.webmanifest"];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(SHELL).then((cache) =>
      Promise.all(
        ASSETS.map((asset) =>
          cache.add(asset).catch(() => {
            /* an optional asset may be unavailable; keep installing */
          })
        )
      )
    ).then(() => self.skipWaiting())
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((keys) =>
        Promise.all(
          keys
            .filter((key) => key !== SHELL && key !== PAGES)
            .map((key) => caches.delete(key))
        )
      )
      .then(() => self.clients.claim())
  );
});

function trimPages(cache) {
  return cache.keys().then((requests) => {
    if (requests.length <= MAX_PAGES) return;
    return Promise.all(
      requests.slice(0, requests.length - MAX_PAGES).map((request) => cache.delete(request))
    );
  });
}

function remember(request, response) {
  if (!response || !response.ok) return response;
  const type = response.headers.get("content-type") || "";
  if (!type.includes("text/html")) return response;
  const finalUrl = new URL(response.url);
  if (finalUrl.pathname !== new URL(request.url).pathname) return response;
  const copy = response.clone();
  caches.open(PAGES).then((cache) =>
    cache
      .put(request, copy)
      .then(() => trimPages(cache))
      .catch(() => {})
  );
  return response;
}

self.addEventListener("fetch", (event) => {
  const request = event.request;
  if (request.method !== "GET") return;
  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return;
  if (url.pathname.startsWith("/api/") || url.pathname.startsWith("/media/")) return;

  if (url.pathname.startsWith("/static/")) {
    event.respondWith(
      caches.match(request).then(
        (hit) =>
          hit ||
          fetch(request).then((response) => {
            if (response.ok) {
              const copy = response.clone();
              caches.open(SHELL).then((cache) => cache.put(request, copy));
            }
            return response;
          })
      )
    );
    return;
  }

  if (request.mode === "navigate" && url.pathname.startsWith("/m/")) {
    if (NO_PAGE_CACHE.indexOf(url.pathname) !== -1) return;
    event.respondWith(
      fetch(request)
        .then((response) => {
          if (response.status >= 500) {
            return caches.match(request).then((hit) => hit || response);
          }
          return remember(request, response);
        })
        .catch(() =>
          caches.match(request).then(
            (hit) =>
              hit ||
              caches.match("/m/offline/").then(
                (offline) =>
                  offline ||
                  new Response(
                    "<!doctype html><meta name=viewport content='width=device-width'><body style='font-family:sans-serif;padding:24px'><h1>Offline</h1><p>Reconnect to the school network and try again.</p>",
                    { headers: { "Content-Type": "text/html" } }
                  )
              )
          )
        )
    );
    return;
  }

  if (request.mode === "navigate") {
    event.respondWith(
      fetch(request).catch(() =>
        caches.match("/m/offline/").then(
          (hit) =>
            hit ||
            new Response(
              "<!doctype html><meta name=viewport content='width=device-width'><body style='font-family:sans-serif;padding:24px'><h1>Offline</h1><p>Reconnect to the school network and try again.</p>",
              { headers: { "Content-Type": "text/html" } }
            )
        )
      )
    );
  }
});

self.addEventListener("message", (event) => {
  if (!event.data || event.data.action !== "clear-pages") return;
  event.waitUntil(caches.delete(PAGES).then(() => {
    if (event.source) {
      event.source.postMessage({ action: "pages-cleared" });
    }
  }));
});
