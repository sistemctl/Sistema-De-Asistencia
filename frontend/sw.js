/* Permite instalar el sistema y abrirlo sin conexión. El servidor completa la versión y los archivos
   al entregar esta página (backend/services/assets.py): con cada publicación cambian solos. */
const CACHE_NAME = 'asistencia-pwa-dev';
const FILES = [];

self.addEventListener('install', event => {
  event.waitUntil(caches.open(CACHE_NAME).then(cache => cache.addAll(['/', '/panel', '/manifest.json', '/favicon.svg', ...FILES])));
  self.skipWaiting();
});

self.addEventListener('activate', event => {
  event.waitUntil(caches.keys().then(names => Promise.all(names.filter(name => name !== CACHE_NAME).map(name => caches.delete(name)))));
  self.clients.claim();
});

const save = (request, response) => {
  if (response.ok) {
    const copy = response.clone();
    caches.open(CACHE_NAME).then(cache => cache.put(request, copy));
  }
  return response;
};

self.addEventListener('fetch', event => {
  const { request } = event, url = new URL(request.url);
  if (request.method !== 'GET' || url.origin !== location.origin) return;
  // Los datos y las fotos de las personas nunca se guardan aquí
  if (url.pathname.startsWith('/api/') || url.pathname.startsWith('/uploads/')) return;

  // Archivos cuyo nombre o dirección cambia con el contenido: si ya están guardados, no hace falta pedirlos
  const fixed = url.pathname.startsWith('/assets/') || url.pathname.startsWith('/js/vendor/')
    || (url.pathname.startsWith('/static/fonts/') && url.searchParams.has('v'));
  // Todas las pantallas son la misma página: se guarda una sola vez
  const page = /^\/(panel|app)(\/|$)/.test(url.pathname) ? '/panel' : request;
  event.respondWith(fixed
    ? caches.match(request).then(saved => saved || fetch(request).then(response => save(request, response)))
    : fetch(request).then(response => save(page, response)).catch(() => caches.match(page)));
});
