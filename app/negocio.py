"""Lo que cambia de un negocio a otro: nombre, giro, si vende a crédito, billetes y textos.

Se arma en tres capas, cada una encima de la anterior:
1. personalizar.json (junto a iniciar.py): los valores de fábrica, fáciles de editar.
2. El giro elegido (abarrotes, panadería, ferretería...): puede cambiar textos.
3. datos/negocio.json: lo que se contestó en la pantalla de primera vez.

Si un archivo falta o está mal escrito, se usa lo de fábrica y se anota en el registro:
el programa nunca deja de abrir por culpa de este archivo.
"""

from __future__ import annotations

import json
import logging
import os
import tempfile
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field

_log = logging.getLogger("tienda.negocio")

PERSONALIZAR = Path(__file__).resolve().parent.parent / "personalizar.json"

# Por si personalizar.json se borró o se rompió al editarlo (las pruebas revisan que coincidan).
TEXTOS_FABRICA: dict[str, str] = {
    "menu_vender": "Vender",
    "menu_entrada": "Entrada de mercancía",
    "menu_productos": "Productos",
    "menu_credito": "Crédito",
    "menu_caja": "Cierre de caja",
    "menu_reportes": "Reportes",
    "credito_titulo": "Crédito",
    "credito_boton_vender": "Venta a crédito",
    "credito_a_quien": "¿A nombre de quién queda el crédito?",
    "credito_vendido": "Venta a crédito",
    "credito_registrar_pago": "Registrar pago",
    "credito_liquidar": "Liquidar todo",
    "credito_pago_hecho": "Pagó",
    "credito_saldo": "Saldo pendiente",
    "credito_con_saldo": "Con saldo",
    "credito_reporte": "Saldos pendientes",
    "credito_ver": "Ver Crédito",
    "credito_ayuda": "Elige un cliente para ver su saldo y registrar sus pagos. Para vender a crédito, cobra desde Vender y toca «Venta a crédito».",
    "credito_ya_no": "Ya no aparecerá para darle crédito.",
    "caja_titulo": "Cierre de caja",
    "entrada_titulo": "Entrada de mercancía",
    "entrada_agregar_piezas": "Agregar existencias",
    "entrada_agregar_kilos": "Agregar kilos",
    "pidieron_boton": "Lo pidieron y no hay",
    "pidieron_titulo": "¿Qué pidió el cliente?",
    "pidieron_sin_existencia": "No hay: anotar que lo pidieron",
    "solicitados_titulo": "Productos más solicitados",
    "solicitados_atendido": "Ya lo vendo",
    "compras_boton": "Lista de compras",
}

_FABRICA: dict[str, Any] = {
    "negocio": {"nombre": "Mi negocio", "giro": "otro", "vende_a_credito": True},
    "dinero": {
        "billetes": [1000, 500, 200, 100, 50, 20],
        "monedas": [20, 10, 5, 2, 1, 0.5],
        "botones_de_pago_rapido": [20, 50, 100, 200, 500],
    },
    "textos": {},
    "giros": {"otro": {"titulo": "Otro tipo de negocio", "textos": {}}},
}

MAX_NOMBRE = 60


def _leer_json(ruta: Path) -> dict[str, Any]:
    try:
        with open(ruta, encoding="utf-8") as f:
            datos = json.load(f)
        return datos if isinstance(datos, dict) else {}
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as error:
        _log.warning("No se pudo leer %s (%s); se usan los valores de fábrica", ruta, error)
        return {}


def _centavos(lista: Any, respaldo: list) -> list[int]:
    """[1000, 0.5] (pesos) → [100000, 50] (centavos), de mayor a menor y sin repetidos."""
    try:
        valores = {round(float(v) * 100) for v in lista}
    except (TypeError, ValueError):
        return _centavos(respaldo, [])
    valores = {v for v in valores if 0 < v <= 10_000_000}
    return sorted(valores, reverse=True) or _centavos(respaldo, [])


def _texto(valor: Any, respaldo: str, maximo: int = MAX_NOMBRE) -> str:
    if not isinstance(valor, str):
        return respaldo
    limpio = " ".join(valor.split())[:maximo]
    return limpio or respaldo


class Negocio:
    """Lee la configuración y guarda las respuestas de la primera vez."""

    def __init__(self, carpeta_datos: Path, *, personalizar: Path = PERSONALIZAR, ejemplo: bool = False) -> None:
        self.archivo = Path(carpeta_datos) / "negocio.json"
        self.personalizar = Path(personalizar)
        self.ejemplo = ejemplo

    def base(self) -> dict[str, Any]:
        datos = _leer_json(self.personalizar)
        base = {clave: datos.get(clave, valor) for clave, valor in _FABRICA.items()}
        for clave in ("negocio", "dinero", "textos", "giros"):
            if not isinstance(base[clave], dict):
                base[clave] = _FABRICA[clave]
        return base

    @property
    def configurado(self) -> bool:
        return self.ejemplo or self.archivo.exists()

    def actual(self) -> dict[str, Any]:
        """Todo junto, listo para las pantallas."""
        base = self.base()
        elegido = _leer_json(self.archivo)
        neg = {**_FABRICA["negocio"], **base["negocio"], **{k: v for k, v in elegido.items()
                                                            if k in _FABRICA["negocio"]}}
        giros = {k: v for k, v in base["giros"].items() if isinstance(v, dict) and not k.startswith("_")}
        giro = neg.get("giro") if neg.get("giro") in giros else next(iter(giros), "otro")
        textos = dict(TEXTOS_FABRICA)
        textos.update({k: v for k, v in base["textos"].items() if isinstance(v, str) and v.strip()})
        extra = giros.get(giro, {}).get("textos", {})
        if isinstance(extra, dict):
            textos.update({k: v for k, v in extra.items() if isinstance(v, str)})
        dinero = base["dinero"]
        fabrica = _FABRICA["dinero"]
        return {
            "nombre": "Negocio de práctica" if self.ejemplo else _texto(neg.get("nombre"), "Mi negocio"),
            "giro": giro,
            "credito": bool(neg.get("vende_a_credito", True)),
            "configurado": self.configurado,
            "ejemplo": self.ejemplo,
            "billetes": _centavos(dinero.get("billetes", fabrica["billetes"]), fabrica["billetes"]),
            "monedas": _centavos(dinero.get("monedas", fabrica["monedas"]), fabrica["monedas"]),
            "pago_rapido": sorted(_centavos(dinero.get("botones_de_pago_rapido", fabrica["botones_de_pago_rapido"]),
                                            fabrica["botones_de_pago_rapido"])),
            "textos": textos,
            "giros": [{"clave": k, "titulo": _texto(v.get("titulo"), k)} for k, v in giros.items()],
        }

    def guardar(self, *, nombre: str, giro: str, credito: bool) -> dict[str, Any]:
        nombre = _texto(nombre, "")
        if not nombre:
            raise ValueError("Escribe el nombre del negocio.")
        giros = {g["clave"] for g in self.actual()["giros"]}
        if giro not in giros:
            raise ValueError("Elige el tipo de negocio de la lista.")
        self.archivo.parent.mkdir(parents=True, exist_ok=True)
        contenido = json.dumps({"nombre": nombre, "giro": giro, "vende_a_credito": bool(credito)},
                               ensure_ascii=False, indent=2)
        # Se escribe aparte y luego se cambia de nombre: si se va la luz a medias, el archivo
        # anterior queda completo.
        fd, temporal = tempfile.mkstemp(dir=self.archivo.parent, prefix=".negocio-", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(contenido)
                f.flush()
                os.fsync(f.fileno())
            os.replace(temporal, self.archivo)
        except BaseException:
            Path(temporal).unlink(missing_ok=True)
            raise
        _log.info("Negocio configurado: %s (%s), crédito %s", nombre, giro, "sí" if credito else "no")
        return self.actual()


# txt("menu_credito") → "Crédito". En el HTML: <h2 data-t="menu_credito">, data-negocio (nombre)
# y data-solo-credito (se oculta si el negocio no vende a crédito).
_AYUDANTE_JS = """window.txt = function (k) { var t = window.NEGOCIO.textos || {}; return t[k] || ""; };
document.addEventListener("DOMContentLoaded", function () {
  var N = window.NEGOCIO;
  document.querySelectorAll("[data-t]").forEach(function (e) { e.textContent = txt(e.dataset.t) || e.textContent; });
  document.querySelectorAll("[data-negocio]").forEach(function (e) { e.textContent = N.nombre; });
  if (!N.credito) document.querySelectorAll("[data-solo-credito]").forEach(function (e) { e.hidden = true; });
  document.title = document.title.replace("Tu tienda", N.nombre);
});
"""


class RespuestasPrimeraVez(BaseModel):
    nombre: str = Field(max_length=200)
    giro: str = Field(max_length=40)
    credito: bool


def crear_rutas(negocio: Negocio, exigir_local) -> APIRouter:
    rutas = APIRouter()

    @rutas.get("/negocio.js", include_in_schema=False)
    async def negocio_js():
        """Se carga antes que todo lo demás, así cada pantalla nace con su nombre y sus textos."""
        datos = json.dumps(negocio.actual(), ensure_ascii=False).replace("</", "<\\/")
        return Response(f"window.NEGOCIO={datos};\n{_AYUDANTE_JS}", media_type="text/javascript; charset=utf-8")

    @rutas.get("/api/negocio")
    async def leer():
        return negocio.actual()

    @rutas.post("/api/negocio")
    async def guardar(respuestas: RespuestasPrimeraVez, request: Request):
        exigir_local(request)
        if negocio.ejemplo:
            raise HTTPException(status_code=409, detail="En el modo de práctica no se cambia el negocio.")
        try:
            return negocio.guardar(nombre=respuestas.nombre, giro=respuestas.giro, credito=respuestas.credito)
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
        except OSError as error:
            _log.exception("No se pudo guardar negocio.json")
            raise HTTPException(status_code=500,
                                detail="No se pudo guardar. Revisa que la carpeta datos no esté protegida.") from error

    return rutas
