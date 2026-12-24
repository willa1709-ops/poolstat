const cacheName = 'poolstat-week-1';
const root = new URL('./', self.location);
const dataUrl = new URL('data/pools.json', root).href;
const shell = ['./', './index.html', './style.css?v=week1', './app.js?v=week1', './manifest.webmanifest',
  './icon-192.png', './icon-512.png'].map(path => new URL(path, root).href);

self.addEventListener('install', event => event.waitUntil((async () => {
  const cache = await caches.open(cacheName);
  await cache.addAll(shell.map(url => new Request(url, {cache:'reload'})));
  const response = await fetch(dataUrl, {cache:'no-store'});
  if (!response.ok || !(await response.clone().json()).pools?.length) throw Error('Missing snapshot');
  await cache.put(dataUrl, response);
  await self.skipWaiting();
})()));

self.addEventListener('activate', event => event.waitUntil((async () => {
  for (const key of await caches.keys()) {
    if (key.startsWith('poolstat-week-') && key !== cacheName) await caches.delete(key);
  }
  await self.clients.claim();
})()));

self.addEventListener('fetch', event => {
  const request = event.request;
  const url = new URL(request.url);
  if (request.method !== 'GET' || url.origin !== root.origin) return;
  const bare = url.origin + url.pathname;
  const key = request.mode === 'navigate' || bare === dataUrl ? bare : url.href;
  if (key !== dataUrl && !shell.includes(key)) return;
  event.respondWith((async () => {
    const cache = await caches.open(cacheName);
    try {
      const response = await fetch(request);
      if (!response.ok) throw Error('Unavailable');
      if (key === dataUrl && !(await response.clone().json()).pools?.length) throw Error('Invalid data');
      await cache.put(key, response.clone()).catch(() => {});
      return response;
    } catch (error) {
      const saved = await cache.match(key);
      if (!saved) throw error;
      if (key !== dataUrl) return saved;
      return new Response(saved.body, {headers:{'Content-Type':'application/json','X-Poolstat-Offline':'1'}});
    }
  })());
});
