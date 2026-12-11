/* Lógica sin pantalla de Crédito y Cierre de caja (se prueba con node --test). */
(function () {
  "use strict";

  const NEG = (typeof window !== "undefined" && window.NEGOCIO) || {};
  /** Lo que se cuenta al cerrar la caja: billetes y monedas, de mayor a menor (en centavos).
      Un valor que existe como billete y como moneda se cuenta una sola vez. */
  const DENOMINACIONES = NEG.billetes && NEG.monedas
    ? [...new Set([...NEG.billetes, ...NEG.monedas])].sort((a, b) => b - a)
    : [100000, 50000, 20000, 10000, 5000, 2000, 1000, 500, 200, 100, 50];
  // El billete más chico: de ahí para abajo se muestran como monedas.
  const PRIMERA_MONEDA = NEG.billetes ? Math.min(...NEG.billetes) / 2 : 1000;

  /** conteo = { 50000: 3, 100: 7, ... } → total en centavos. */
  function sumar(conteo) {
    let total = 0;
    for (const d of DENOMINACIONES) {
      const n = Number(conteo[d] || 0);
      if (Number.isInteger(n) && n > 0) total += d * n;
    }
    return total;
  }

  /** Cómo salió el corte: cuadra, sobra o falta (diferencia = contado − esperado). */
  function resultado(diferencia) {
    if (diferencia === 0) return { clase: "cuadra", texto: "Cuadra exacto" };
    if (diferencia > 0) return { clase: "sobra", texto: "Sobran" };
    return { clase: "falta", texto: "Faltan" };
  }

  /** Botones rápidos para registrar un pago: solo los que no pasan del saldo. */
  function abonosRapidos(saldo) {
    return (NEG.pago_rapido || [2000, 5000, 10000, 20000, 50000]).filter((v) => v < saldo);
  }

  /** "2026-11-21 18:05:00" → Date (hora local). */
  function fecha(texto) {
    const [d, h = "00:00:00"] = String(texto || "").split(" ");
    const [a, m, dia] = d.split("-").map(Number);
    const [hh, mm, ss] = h.split(":").map(Number);
    return new Date(a, (m || 1) - 1, dia || 1, hh || 0, mm || 0, ss || 0);
  }

  const api = { DENOMINACIONES, PRIMERA_MONEDA, sumar, resultado, abonosRapidos, fecha };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else window.Cuentas = api;
})();
