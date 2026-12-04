// Pruebas de la lógica del celular. Correr con: node --test tests/
const test = require("node:test");
const assert = require("node:assert/strict");
const L = require("../app/static/logica.js");

test("no repite el mismo código mientras sigue a la vista", () => {
  const aceptar = L.crearFiltroRepetidos(1500);
  assert.equal(aceptar("A", 0), true);
  assert.equal(aceptar("A", 1000), false);
  assert.equal(aceptar("A", 2000), false); // seguía a la vista: la espera se alargó
  assert.equal(aceptar("A", 4000), true);
  assert.equal(aceptar("B", 4001), true);
  assert.equal(aceptar("A", 4002), true); // otro producto en medio: sí cuenta
});

test("espera de reintentos crece y tiene tope", () => {
  assert.deepEqual([0, 1, 2, 3, 10].map(L.esperaReintento), [300, 600, 1200, 2400, 5000]);
});

test("ids únicos aun sin randomUUID", () => {
  const cripto = { getRandomValues: (a) => require("node:crypto").getRandomValues(a) };
  const a = L.nuevoId(cripto), b = L.nuevoId(cripto);
  assert.match(a, /^[0-9a-f]{32}$/);
  assert.notEqual(a, b);
});

test("resumen de latencias", () => {
  const valores = Array.from({ length: 100 }, (_, i) => i + 1);
  assert.deepEqual(L.resumen(valores), { cuantos: 100, mediana: 50, p95: 95, maximo: 100 });
  assert.equal(L.resumen([]), null);
});

test("solo acepta cuando dos lecturas seguidas coinciden", () => {
  const confirmar = L.crearConfirmador(2, 600);
  assert.equal(confirmar("7501000664221", 0), false);
  assert.equal(confirmar("2548000664221", 50), false); // lectura mala: reinicia
  assert.equal(confirmar("7501000664221", 100), false);
  assert.equal(confirmar("7501000664221", 150), true);
  assert.equal(confirmar("7501000664221", 200), false); // ya se aceptó; no se repite
});

test("dos lecturas muy separadas no cuentan como confirmación", () => {
  const confirmar = L.crearConfirmador(2, 600);
  assert.equal(confirmar("7501000664221", 0), false);
  assert.equal(confirmar("7501000664221", 2000), false);
  assert.equal(confirmar("7501000664221", 2100), true);
});

test("normalizarCodigo: igual que en la PC", () => {
  assert.equal(L.normalizarCodigo("7501055300075", "ean_13"), "7501055300075");
  assert.equal(L.normalizarCodigo("012345678905", "upc_a"), "0012345678905");
  assert.equal(L.normalizarCodigo("2548000664222", "ean_13"), null); // dígito no cuadra
  assert.equal(L.normalizarCodigo("750105530007", "ean_13"), null); // largo equivocado
  assert.equal(L.normalizarCodigo(" ABC-123 ", "code_128"), "ABC-123");
  assert.equal(L.normalizarCodigo("", "code_128"), null);
});

test("lista de ventas: número por día, de la más nueva a la más vieja", () => {
  const v = (cuando, total, estado) => ({ cuando, total, estado, renglones: [] });
  const dias = L.ventasPorDia([
    v("2026-11-21 09:00:00", 500), v("2026-11-20 18:00:00", 900), v("2026-11-21 08:30:00", 300),
    v("2026-11-21 10:00:00", 700, "cancelada"),
  ]);
  assert.deepEqual(dias.map((d) => [d.dia, d.cuantas, d.total]), [["2026-11-21", 2, 800], ["2026-11-20", 1, 900]]);
  assert.deepEqual(dias[0].ventas.map((x) => [x.numero, x.cuando.slice(11, 16)]), [[3, "10:00"], [2, "09:00"], [1, "08:30"]]);
});

test("lista de ventas: textos", () => {
  assert.equal(L.renglonesTexto([{ nombre: "Agua", cantidad: 2 }, { nombre: "Huevo", cantidad: 1500, unidad: "kg" },
    { nombre: "Frijol", cantidad: 500, unidad: "kg" }]), "2 × Agua · 1½ kg Huevo · ½ kg Frijol");
  assert.equal(L.hora12("2026-11-21 00:05:00"), "12:05 a.m.");
  assert.equal(L.hora12("2026-11-21 13:40:00"), "1:40 p.m.");
  assert.equal(L.diaTexto("2026-11-21", "2026-11-21"), "Hoy");
  assert.equal(L.diaTexto("2026-11-20", "2026-11-21"), "Ayer");
  assert.equal(L.diaTexto("2026-11-19", "2026-11-21"), "Jueves 19 de noviembre");
});

// ---------- Encontrar la PC aunque cambie de dirección ----------

test("solo cuenta como WiFi de la tienda las IP caseras", () => {
  for (const ip of ["192.168.100.229", "10.0.0.5", "172.16.0.1", "172.31.255.254"]) assert.equal(L.esIpLocal(ip), true, ip);
  for (const ip of ["8.8.8.8", "172.32.0.1", "127.0.0.1", "192.168.1.256", "pc.local", "", null, "192.168.1"]) {
    assert.equal(L.esIpLocal(ip), false, String(ip));
  }
});

test("busca primero donde ya estuvo la PC y luego en las vecinas", () => {
  const orden = L.lugaresParaBuscar(["192.168.100.229", "192.168.100.240"]);
  assert.deepEqual(orden.slice(0, 6),
    ["192.168.100.229", "192.168.100.240", "192.168.100.230", "192.168.100.228", "192.168.100.231", "192.168.100.227"]);
  assert.equal(orden.length, 254); // .1 a .254, cada una una sola vez
  assert.equal(new Set(orden).size, 254);
  assert.ok(!orden.includes("192.168.100.0") && !orden.includes("192.168.100.255"));
});

test("si ha estado en dos redes, busca en las dos; ignora lo que no es WiFi casero", () => {
  const orden = L.lugaresParaBuscar(["192.168.1.10", "10.0.0.7", "8.8.8.8", "pc.local"]);
  assert.equal(orden.length, 254 * 2);
  assert.ok(!orden.includes("8.8.8.8"));
  assert.deepEqual(L.lugaresParaBuscar([]), []);
});

test("encuentra la PC probando varias a la vez y deja de buscar al encontrarla", async () => {
  const lugares = Array.from({ length: 100 }, (_, i) => "10.0.0." + (i + 1));
  const probadas = [];
  const probar = async (ip) => {
    probadas.push(ip);
    await new Promise((r) => setTimeout(r, 1));
    if (ip === "10.0.0.3") throw new Error("no contesta"); // un error cuenta como "no es aquí"
    return ip === "10.0.0.20";
  };
  assert.equal(await L.buscarPrimero(lugares, probar, 8), "10.0.0.20");
  assert.ok(probadas.length < 40, "siguió buscando de más: " + probadas.length);
  assert.equal(await L.buscarPrimero(lugares, async () => false, 8), null);
  assert.equal(await L.buscarPrimero([], async () => true, 8), null);
});

test("si la PC no aparece, espera cada vez más para volver a buscar", () => {
  assert.deepEqual([0, 1, 2, 3, 4, 9].map(L.esperaBusqueda), [20000, 40000, 80000, 120000, 120000, 120000]);
});

test("recuerda las últimas direcciones de la PC sin repetir", () => {
  let c = L.recordarIp([], "192.168.1.5");
  c = L.recordarIp(c, "192.168.1.9");
  c = L.recordarIp(c, "192.168.1.5");
  assert.deepEqual(c, ["192.168.1.5", "192.168.1.9"]);
  assert.deepEqual(L.recordarIp(c, "localhost"), c);
  const muchas = ["10.0.0.1", "10.0.0.2", "10.0.0.3", "10.0.0.4", "10.0.0.5"];
  assert.deepEqual(L.recordarIp(muchas, "10.0.0.6"), ["10.0.0.6", "10.0.0.1", "10.0.0.2", "10.0.0.3", "10.0.0.4"]);
});
