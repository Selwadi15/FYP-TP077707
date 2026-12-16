// Kenali service worker. The server makes this file from a template (app/routes.py, app/shell.py):
//   * CACHE carries a hash of every shell file, so any change to a page, script, style or icon gives a new worker and a new
//     cache, and the old cache is deleted when the new worker takes over.
//   * SHELL lists the shell files themselves, so the list can never be out of date.
// A new worker does not take over by itself. It waits, the page shows "A new version of Kenali is ready" with a Reload
// button, and the button sends SKIP_WAITING. Only then does the page change under the person.
// What is cached: the shell, the public species guide (in its own cache) and the species photos. The photos are not in the
// install list: each one is saved the first time it is shown (cache first, then the network), in its own cache. Results
// and the contact routes are never cached, so a result and an alert always come from the server.
const CACHE = {{ cache_name|tojson }};
const SHELL = {{ shell|tojson }};
const DATA_CACHE = "kenali-data-v1";
const GUIDE = "/api/species/guide";
const PHOTO_CACHE = "kenali-photos-v1";
const PHOTOS = "/static/species/";

self.addEventListener("install", (event) => {
  event.waitUntil(caches.open(CACHE).then((cache) => cache.addAll(SHELL)));
});

self.addEventListener("message", (event) => {
  if (event.data && event.data.type === "SKIP_WAITING") self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.filter((k) => k !== CACHE && k !== DATA_CACHE && k !== PHOTO_CACHE).map((k) => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

// The guide: show the saved copy at once and refresh it in the background. With no saved copy, ask the network.
function guide(req) {
  return caches.open(DATA_CACHE).then((cache) =>
    cache.match(GUIDE).then((saved) => {
      const fresh = fetch(req).then((resp) => {
        if (resp.ok) cache.put(GUIDE, resp.clone());
        return resp;
      });
      if (saved) { fresh.catch(() => {}); return saved; }
      return fresh;
    })
  );
}

// A species photo: the saved copy if there is one, else the network, and a good answer is saved for next time.
function photo(req) {
  return caches.open(PHOTO_CACHE).then((cache) =>
    cache.match(req).then((hit) => hit || fetch(req).then((resp) => {
      if (resp.ok) cache.put(req, resp.clone());
      return resp;
    }))
  );
}

// The shell: network first, so a new version shows up at once, with the saved copy as the offline fallback.
function shell(req, key) {
  return fetch(req)
    .then((resp) => {
      if (resp.ok) {
        const copy = resp.clone();
        caches.open(CACHE).then((cache) => cache.put(key, copy));
      }
      return resp;
    })
    .catch(() => caches.match(key).then((hit) => hit || Promise.reject(new Error("offline"))));
}

self.addEventListener("fetch", (event) => {
  const req = event.request;
  const url = new URL(req.url);
  if (req.method !== "GET" || url.origin !== self.location.origin) return;
  if (url.pathname === GUIDE) { event.respondWith(guide(req)); return; }
  if (url.pathname.startsWith(PHOTOS)) { event.respondWith(photo(req)); return; }
  if (url.pathname.startsWith("/api/")) return;                       // the browser handles it normally
  if (url.pathname === "/contact") { event.respondWith(shell(req, "/")); return; }   // the same page as "/"
  if (SHELL.includes(url.pathname)) event.respondWith(shell(req, url.pathname === "/" ? "/" : req));
});
