/* Banan Auto service worker. Caches only static files and the offline page + the quick-reception shell
   (no customer data); every other page always comes from the network. */
const V = 'banan-v{{ version }}', STATIC = V + '-static', PAGES = V + '-pages';
const QUICK = '{{ quick_url }}', OFFLINE = '{{ offline_url }}';
self.addEventListener('install', e => { e.waitUntil(caches.open(PAGES).then(c => c.add(OFFLINE)).then(() => self.skipWaiting())); });
self.addEventListener('activate', e => { e.waitUntil(caches.keys().then(ks => Promise.all(ks.filter(k => !k.startsWith(V)).map(k => caches.delete(k)))).then(() => self.clients.claim())); });
self.addEventListener('message', e => { if (e.data && e.data.type === 'clear') e.waitUntil(caches.open(PAGES).then(c => c.keys().then(rs => Promise.all(rs.filter(r => !r.url.endsWith(OFFLINE)).map(r => c.delete(r)))))); });
self.addEventListener('fetch', e => {
  const r = e.request, u = new URL(r.url);
  if (r.method !== 'GET' || u.origin !== location.origin) return;
  if (u.pathname.startsWith('/static/')) {  // cache-first, refreshed in the background
    e.respondWith(caches.open(STATIC).then(c => c.match(r).then(hit => {
      const net = fetch(r).then(res => { if (res.ok) c.put(r, res.clone()); return res; }).catch(() => hit);
      return hit || net;
    })));
    return;
  }
  if (r.mode === 'navigate') {
    e.respondWith(fetch(r).then(res => {
      if (u.pathname === QUICK && res.ok) { const copy = res.clone(); caches.open(PAGES).then(c => c.put(r, copy)); }
      return res;
    }).catch(() => caches.match(r).then(hit => hit || caches.match(OFFLINE))));
  }
});
