/* Recat Studio browser notifications (frontend/src/notifications.js, backend push.py). Shows the push itself (the server sends
   data-only messages for browsers) and opens the right page when it is tapped. No fetch handler: it never touches page loading. */
self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', (event) => event.waitUntil(self.clients.claim()));

self.addEventListener('push', (event) => {
  let p = {};
  try { p = event.data ? event.data.json() : {}; } catch (e) { p = {}; }
  const d = p.data || p;
  const n = p.notification || {};
  const title = d.title || n.title || 'Recat Studio';
  const body = d.body || n.body || '';
  // a newer notification of the same thing replaces the older one on screen
  const tag = d.kind === 'video' ? `video-${d.job_id || d.long_id || ''}` : `${d.kind || 'news'}-${d.push_id || ''}`;
  event.waitUntil(self.registration.showNotification(title, { body, icon: '/recat-icon.png', badge: '/recat-icon.png', tag, data: d }));
});

self.addEventListener('notificationclick', (event) => {
  event.notification.close();
  const d = event.notification.data || {};
  const query = d.open === 'job' ? (d.job_id ? `?open=job&job=${encodeURIComponent(d.job_id)}` : '?open=history') : '?open=notifications';
  event.waitUntil((async () => {
    const tabs = await self.clients.matchAll({ type: 'window', includeUncontrolled: true });
    for (const tab of tabs) {
      if (new URL(tab.url).origin === self.location.origin) {
        tab.postMessage({ type: 'recat-open', ...d });
        return tab.focus();
      }
    }
    return self.clients.openWindow(`/${query}`);
  })());
});
