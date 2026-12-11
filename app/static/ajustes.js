// Ajustes: respaldo fuera de la PC, celulares, PIN del dueño, licencia y abrir con Windows.
(function () {
  "use strict";
  const T = window.Tienda;
  const $ = (id) => document.getElementById(id);
  let datos = null;

  function cuando(iso) {
    if (!iso) return "";
    const f = new Date(iso);
    const hoy = new Date();
    const hora = f.toLocaleTimeString("es-MX", { hour: "numeric", minute: "2-digit" });
    if (f.toDateString() === hoy.toDateString()) return "hoy a las " + hora;
    const ayer = new Date(hoy); ayer.setDate(hoy.getDate() - 1);
    if (f.toDateString() === ayer.toDateString()) return "ayer a las " + hora;
    return f.toLocaleDateString("es-MX", { day: "numeric", month: "long" }) + " a las " + hora;
  }

  function ponerEstado(id, texto, tipo) {
    const p = $(id);
    p.textContent = texto;
    p.className = "estado " + (tipo || "");
  }

  function pintarRespaldo(r) {
    if (!r.destino) ponerEstado("r-estado", "Ahora los respaldos solo están en esta computadora.", "ojo");
    else if (r.alerta) ponerEstado("r-estado", r.alerta, "mal");
    else ponerEstado("r-estado", `Se copia a ${r.destino}. Última copia: ${cuando(r.ultimo_ok)}.`, "bien");
    $("r-ruta").value = r.destino || "";
    $("r-quitar").hidden = $("r-ahora").hidden = !r.destino;
    const sug = $("r-sugerencias");
    sug.replaceChildren();
    for (const s of r.sugerencias || []) {
      const b = T.el("button", "", s.que);
      b.type = "button";
      b.title = s.ruta;
      b.onclick = () => { $("r-ruta").value = s.ruta; $("r-ruta").focus(); };
      sug.appendChild(b);
    }
  }

  function pintarPin(puesto) {
    ponerEstado("p-estado", puesto ? "El PIN está puesto." : "Sin PIN: cualquiera puede entrar a todo.", puesto ? "bien" : "");
    $("p-lbl").textContent = puesto ? "Cambiar el PIN (4 a 8 números)" : "PIN nuevo (4 a 8 números)";
    $("p-acciones").hidden = !puesto;
  }

  function pintarLicencia(l) {
    $("l-equipo").textContent = l.equipo;
    if (l.activa) {
      ponerEstado("l-estado", `Licencia activa${l.negocio ? " para " + l.negocio : ""}${l.vence ? ", vence el " + l.vence : ""}.`, "bien");
      $("l-forma").hidden = true;
    } else if (datos && datos.ejemplo) {
      ponerEstado("l-estado", "Modo de práctica: no necesita licencia.", "");
    } else {
      ponerEstado("l-estado", l.aviso || "", l.puede_vender ? "ojo" : "mal");
    }
  }

  function pintarInicio(d) {
    $("inicio-tarjeta").hidden = !d.inicio_disponible;
    for (const b of $("i-segin").children) {
      const on = (b.dataset.v === "si") === d.inicio_con_windows;
      b.classList.toggle("on", on);
      b.setAttribute("aria-checked", on);
    }
  }

  async function cargar() {
    datos = await T.api("/api/ajustes");
    pintarRespaldo(datos.respaldo);
    pintarPin(datos.pin);
    pintarLicencia(datos.licencia);
    pintarInicio(datos);
  }

  async function intentar(boton, trabajo, bien) {
    boton.disabled = true;
    try {
      await trabajo();
      if (bien) T.aviso(bien);
    } catch (e) {
      T.aviso(e.message, true);
    } finally {
      boton.disabled = false;
    }
  }

  $("r-forma").onsubmit = (e) => {
    e.preventDefault();
    const b = e.submitter || $("r-forma").querySelector("button");
    intentar(b, async () => {
      const r = await T.api("/api/ajustes/respaldo", { ruta: $("r-ruta").value.trim() });
      datos.respaldo = { ...datos.respaldo, ...r };
      pintarRespaldo(datos.respaldo);
    }, "Listo: los respaldos se copiarán ahí.");
  };
  $("r-ahora").onclick = () => intentar($("r-ahora"), async () => {
    const r = await T.api("/api/ajustes/respaldo/ahora", {});
    datos.respaldo = { ...datos.respaldo, ...r };
    pintarRespaldo(datos.respaldo);
    if (r.alerta) throw new Error(r.error || r.alerta);
  }, "Copia hecha.");
  $("r-quitar").onclick = () => intentar($("r-quitar"), async () => {
    const r = await T.api("/api/ajustes/respaldo", { ruta: "" });
    datos.respaldo = { ...datos.respaldo, ...r };
    pintarRespaldo(datos.respaldo);
  });

  // Desconectar: se toca dos veces para no hacerlo por accidente.
  let seguro = null;
  $("c-desconectar").onclick = () => {
    const b = $("c-desconectar");
    if (!seguro) {
      b.textContent = "¿Seguro? Toca otra vez para desconectarlos";
      seguro = setTimeout(() => { seguro = null; b.textContent = "Desconectar todos los celulares"; }, 5000);
      return;
    }
    clearTimeout(seguro); seguro = null;
    b.textContent = "Desconectar todos los celulares";
    intentar(b, () => T.api("/api/ajustes/celulares/desconectar", {}),
      "Listo. Vuelve a conectar los celulares de la tienda con el código QR.");
  };

  $("p-forma").onsubmit = (e) => {
    e.preventDefault();
    const pin = $("p-nuevo").value, otra = $("p-otra").value;
    if (!/^\d{4,8}$/.test(pin)) { T.aviso("El PIN debe tener de 4 a 8 números.", true); return; }
    if (pin !== otra) { T.aviso("Los dos PIN no son iguales.", true); return; }
    intentar($("p-forma").querySelector("button"), async () => {
      await T.api("/api/ajustes/pin", { pin });
      $("p-nuevo").value = $("p-otra").value = "";
      pintarPin(true);
    }, "PIN guardado.");
  };
  $("p-quitar").onclick = () => intentar($("p-quitar"), async () => {
    await T.api("/api/ajustes/pin", { pin: "" });
    pintarPin(false);
  }, "Se quitó el PIN.");
  $("p-salir").onclick = async () => {
    await fetch("/api/ajustes/pin/salir", { method: "POST" }).catch(() => {});
    location.href = "/vender";
  };

  $("l-forma").onsubmit = (e) => {
    e.preventDefault();
    intentar($("l-forma").querySelector("button"), async () => {
      const l = await T.api("/api/ajustes/licencia", { clave: $("l-clave").value });
      pintarLicencia(l);
    }, "Licencia activada. ¡Gracias!");
  };

  for (const b of $("i-segin").children) {
    b.onclick = () => intentar(b, async () => {
      const r = await T.api("/api/ajustes/inicio", { activo: b.dataset.v === "si" });
      datos.inicio_con_windows = r.inicio_con_windows;
      pintarInicio(datos);
    });
  }

  T.montar({
    seccion: "ajustes",
    alElegir: () => T.aviso("Para vender ese producto, abre Vender (abajo a la izquierda)."),
    codigoNuevo: () => T.aviso("Ese código no está registrado. Dalo de alta en Vender o en Productos."),
    escribirBusca: () => false,
    antesDeSalir: () => null,
  });
  cargar().catch((e) => T.aviso(e.message, true));
})();
