// Guarda la app en el celular para que abra aunque la computadora esté apagada.
// Abre lo guardado al instante y, si la compu contesta, se actualiza para la próxima vez.
// Si la PC cambió de dirección en el WiFi, la app la busca y nos avisa dónde quedó
// (mensaje "pc"): de ahí traemos las actualizaciones, porque la dirección vieja ya no contesta.
const CAJA = "tienda-celular-v6";
const CAJA_PC = "tienda-celular-pc"; // dónde está la PC ahora (no se borra al actualizar)
const APP = ["/celular", "/negocio.js", "/static/celular.js", "/static/celular.css", "/static/celular-icono.png",
  "/static/vendor/hanken-grotesk.woff2", "/static/logica.js", "/static/lector.js",
  "/static/vendor/zxing-0.21.3.min.js"];

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(CAJA).then((c) => c.addAll(APP)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (e) => {
  e.waitUntil(
    caches.keys()
      .then((ks) => Promise.all(ks.filter((k) => k !== CAJA && k !== CAJA_PC).map((k) => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener("message", (e) => {
  if (!e.data || e.data.tipo !== "pc") return;
  e.waitUntil(caches.open(CAJA_PC).then((c) => c.put("/donde-esta-la-pc", new Response(e.data.base || ""))));
});

async function dondeEstaLaPc() {
  const r = await (await caches.open(CAJA_PC)).match("/donde-esta-la-pc");
  return r ? r.text() : "";
}

/** La PC en su dirección de siempre; si no contesta a tiempo, en la que encontró la app. */
async function deLaPc(peticion, esperaMs) {
  const control = new AbortController();
  const t = setTimeout(() => control.abort(), esperaMs);
  try {
    return await fetch(peticion, { signal: control.signal });
  } catch (error) {
    const base = await dondeEstaLaPc();
    if (!base) throw error;
    const u = new URL(peticion.url);
    const r = await fetch(base + u.pathname + u.search, { mode: "cors", cache: "no-store" });
    // Se guarda como si viniera de la dirección de siempre: así la app no nota la diferencia.
    return new Response(await r.blob(), { status: r.status, statusText: r.statusText,
      headers: { "Content-Type": r.headers.get("Content-Type") || "application/octet-stream" } });
  } finally { clearTimeout(t); }
}

self.addEventListener("fetch", (e) => {
  const url = new URL(e.request.url);
  if (e.request.method !== "GET" || url.origin !== location.origin || url.pathname.startsWith("/api/")) return;
  const clave = url.pathname === "/celular" ? "/celular" : e.request;
  // Si llega con la llave (el QR o el ícono), primero la PC: así la página trae el manifiesto
  // con la llave y el ícono que se agregue a inicio sí queda conectado. Sin PC, lo guardado.
  if (url.pathname === "/celular" && url.searchParams.has("llave")) {
    e.respondWith(
      deLaPc(e.request, 2500)
        .then((r) => { if (r.ok) { const copia = r.clone(); e.waitUntil(caches.open(CAJA).then((c) => c.put(clave, copia))); } return r; })
        .catch(() => caches.match(clave).then((g) => g || new Response("Sin conexión", { status: 503 })))
    );
    return;
  }
  e.respondWith(
    caches.open(CAJA).then(async (c) => {
      const guardada = await c.match(clave, { ignoreSearch: true });
      const red = deLaPc(e.request, 8000)
        .then((r) => { if (r.ok) c.put(clave, r.clone()); return r; })
        .catch(() => null);
      if (guardada) { e.waitUntil(red); return guardada; }
      return (await red) || new Response("Sin conexión", { status: 503 });
    })
  );
});
