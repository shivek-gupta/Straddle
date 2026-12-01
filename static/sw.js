// Straddle Pro — High-Speed Algorithmic Trading Progressive Web App (PWA) Service Worker
const CACHE_NAME = 'straddle-pro-pwa-v1.1';

self.addEventListener('install', (event) => {
  self.skipWaiting();
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys().then((keys) => {
      return Promise.all(
        keys.map((key) => {
          if (key !== CACHE_NAME) {
            return caches.delete(key);
          }
        })
      );
    }).then(() => self.clients.claim())
  );
});

self.addEventListener('fetch', (event) => {
  // Always use network-first strategy for real-time live trading data & dashboard
  if (event.request.method !== 'GET') return;

  // Never intercept /api/ endpoints (especially binary Excel/CSV downloads)
  try {
    const reqUrl = new URL(event.request.url);
    if (reqUrl.pathname.startsWith('/api/')) return;
  } catch (e) {}

  event.respondWith(
    fetch(event.request)
      .then((networkResponse) => {
        return networkResponse;
      })
      .catch(() => {
        return caches.match(event.request);
      })
  );
});
