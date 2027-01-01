// Sem internet, abre com a última lista vista. Com internet, sempre a mais nova.
const NOME = "lista-v1";
self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", e => e.waitUntil(self.clients.claim()));
self.addEventListener("fetch", e => {
  const u = new URL(e.request.url); if (e.request.method !== "GET" || u.origin !== location.origin) return;
  const chave = u.origin + u.pathname;
  e.respondWith(fetch(e.request).then(r => { if (r.ok) { const c = r.clone(); e.waitUntil(caches.open(NOME).then(k => k.put(chave, c))); } return r; }).catch(async () => await (await caches.open(NOME)).match(chave) || Response.error()));
});
