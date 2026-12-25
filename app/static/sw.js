/* ==========================================================================
   V-Peak Service Worker — Offline Gym Logging Support
   ========================================================================== */

const CACHE_NAME = 'vpeak-offline-v10';
const PRECACHE_URLS = [
  '/offline',
  '/static/css/style.css',
  '/static/css/tokens.css',
  '/static/css/base.css',
  '/static/css/layout.css',
  '/static/css/components.css',
  '/static/css/pages.css',
  '/static/js/app.js',
  '/static/js/offline.js',
  '/static/icon.svg',
  '/static/manifest.json',
  'https://cdn.jsdelivr.net/npm/alpinejs@3.14.8/dist/cdn.min.js',
];

self.addEventListener('install', (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME).then((cache) =>
      Promise.allSettled(PRECACHE_URLS.map((url) => cache.add(url)))
    )
  );
  self.skipWaiting();
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(keys.filter((k) => k !== CACHE_NAME).map((k) => caches.delete(k)))
    )
  );
  self.clients.claim();
});

function fetchWithTimeout(request, ms) {
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => reject(new Error('timeout')), ms);
    fetch(request).then(
      (res) => {
        clearTimeout(timer);
        resolve(res);
      },
      (err) => {
        clearTimeout(timer);
        reject(err);
      }
    );
  });
}

self.addEventListener('fetch', (event) => {
  const { request } = event;
  if (request.method !== 'GET') return;

  const url = new URL(request.url);

  // Navigation requests: Network-first with 3.5s timeout -> fallback to cached /offline
  if (request.mode === 'navigate') {
    if (url.pathname === '/offline') {
      event.respondWith(
        fetchWithTimeout(request, 2500)
          .then((res) => {
            if (res.ok) {
              const copy = res.clone();
              caches.open(CACHE_NAME).then((c) => c.put('/offline', copy));
            }
            return res;
          })
          .catch(() => caches.match('/offline'))
      );
      return;
    }

    event.respondWith(
      fetchWithTimeout(request, 3500).catch(() => caches.match('/offline'))
    );
    return;
  }

  // Static assets & Alpine CDN: Network-First (2s timeout) -> Cache fallback
  // Ensures fresh CSS/JS immediately when online, while staying 100% available offline
  const isStatic =
    (url.origin === self.location.origin && url.pathname.startsWith('/static/')) ||
    url.hostname === 'cdn.jsdelivr.net';

  if (isStatic) {
    event.respondWith(
      fetchWithTimeout(request, 2000)
        .then((res) => {
          if (res && res.ok) {
            const copy = res.clone();
            caches.open(CACHE_NAME).then((c) => c.put(request, copy));
          }
          return res;
        })
        .catch(() => caches.match(request, { ignoreSearch: true }))
    );
  }
});
