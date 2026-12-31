// Straddle Pro — Progressive Web App (PWA) Service Worker with Background Web Push
const CACHE_NAME = 'straddle-pro-pwa-v2.10';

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
  } catch (e) { }

  event.respondWith(
    fetch(event.request)
      .then((networkResponse) => {
        return networkResponse;
      })
      .catch(() => {
        return caches.match(event.request).then((cached) => cached || Response.error());
      })
  );
});

// Background Web Push handler — fires even when the PWA window is closed or phone is locked
self.addEventListener('push', (event) => {
  let payload = {
    title: '⚡ Straddle Pro Alert',
    body: 'New trading event received.',
    icon: '/static/icons/icon-192.png',
    badge: '/static/icons/icon-192.png',
    tag: 'straddle-alert',
    url: '/',
    requireInteraction: false,
  };

  if (event.data) {
    try {
      const parsed = event.data.json();
      if (parsed && typeof parsed === 'object') {
        payload = Object.assign(payload, parsed);
      }
    } catch (e) {
      try {
        payload.body = event.data.text() || payload.body;
      } catch (e2) { }
    }
  }

  const options = {
    body: payload.body,
    icon: payload.icon || '/static/icons/icon-192.png',
    badge: payload.badge || '/static/icons/icon-192.png',
    tag: payload.tag || 'straddle-alert',
    renotify: true,
    silent: false,
    vibrate: [200, 100, 200],
    requireInteraction: !!payload.requireInteraction,
    data: {
      url: payload.url || '/',
      category: payload.category || 'errors',
    },
    actions: [
      { action: 'open', title: 'Open Dashboard' },
      { action: 'dismiss', title: 'Dismiss' },
    ],
  };

  event.waitUntil(
    Promise.all([
      self.registration.showNotification(payload.title || '⚡ Straddle Pro', options),
      self.clients.matchAll({ type: 'window', includeUncontrolled: true }).then((clientList) => {
        for (const client of clientList) {
          client.postMessage({
            type: 'STRADDLE_PUSH_SOUND',
            category: payload.category || 'order',
          });
        }
      }),
    ])
  );
});

self.addEventListener('notificationclick', (event) => {
  event.notification.close();
  if (event.action === 'dismiss') return;

  const targetUrl = (event.notification.data && event.notification.data.url) || '/';
  event.waitUntil(
    self.clients.matchAll({ type: 'window', includeUncontrolled: true }).then((clientList) => {
      for (const client of clientList) {
        if ('focus' in client) {
          return client.focus();
        }
      }
      if (self.clients.openWindow) {
        return self.clients.openWindow(targetUrl);
      }
    })
  );
});

// Auto-renew push subscription if the browser rotates keys
self.addEventListener('pushsubscriptionchange', (event) => {
  event.waitUntil(
    fetch('/api/push/vapid_public_key')
      .then((res) => res.json())
      .then((data) => {
        if (!data || !data.public_key) return;
        const padding = '='.repeat((4 - (data.public_key.length % 4)) % 4);
        const b64 = (data.public_key + padding).replace(/-/g, '+').replace(/_/g, '/');
        const raw = atob(b64);
        const appServerKey = new Uint8Array(raw.length);
        for (let i = 0; i < raw.length; i++) appServerKey[i] = raw.charCodeAt(i);
        return self.registration.pushManager.subscribe({
          userVisibleOnly: true,
          applicationServerKey: appServerKey,
        });
      })
      .then((newSub) => {
        if (!newSub) return;
        return fetch('/api/push/subscribe', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(newSub.toJSON()),
        });
      })
      .catch(() => { })
  );
});
