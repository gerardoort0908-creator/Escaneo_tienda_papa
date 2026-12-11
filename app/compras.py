"""Lista de compras y "Lo pidieron y no hay".

- La lista de compras junta lo que se acabó o se está acabando y lo que más piden y no hay.
  Se ve en pantalla (JSON) o se baja en PDF para imprimirla o llevarla en el celular.
- Las solicitudes se anotan desde la computadora o desde el celular.
"""

from __future__ import annotations

import secrets
from collections.abc import Callable
from datetime import datetime

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field

from tienda import productos as P
from tienda import solicitudes as S
from tienda.nucleo import dinero
from tienda.nucleo.base_datos import BaseDatos
from tienda.operaciones import una_vez

from .inventario import nivel
from .pdf_simple import MARGEN, ANCHO, Documento

TITULO_LISTA = "Lista de compras"
TITULO_SOLICITADOS = "Productos más solicitados"


class Solicitud(BaseModel):
    operacion: str | None = Field(default=None, min_length=8, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    nombre: str | None = Field(default=None, max_length=80)
    producto_id: int | None = Field(default=None, gt=0)


class Atender(BaseModel):
    clave: str = Field(min_length=1, max_length=80)


def sugerido(p: P.Producto) -> int:
    """Cuánto comprar: lo que falta para tener el doble del mínimo (al menos 1 pieza o 1 kilo)."""
    paso = 1000 if p.unidad == "kg" else 1
    return max(2 * p.minimo - max(p.existencia, 0), paso)


def lista(bd: BaseDatos) -> dict:
    faltan = []
    for p in P.buscar(bd, limite=1_000_000):
        n = nivel(p)
        if n == "bien":
            continue
        cuanto = sugerido(p)
        costo = cuanto * p.costo_promedio // (1000 if p.unidad == "kg" else 1)
        faltan.append({"id": p.id, "nombre": p.nombre, "unidad": p.unidad, "existencia": p.existencia,
                       "minimo": p.minimo, "nivel": n, "sugerido": cuanto, "costo_aprox": costo})
    faltan.sort(key=lambda x: (x["nivel"] != "acabado", x["nombre"].casefold()))
    return {"faltan": faltan, "costo_aprox": sum(x["costo_aprox"] for x in faltan),
            "solicitados": S.mas_solicitados(bd, limite=30)}


def _cantidad(valor: int, unidad: str) -> str:
    if unidad == "kg":
        return f"{valor / 1000:g} kg"
    return f"{valor} pza" + ("s" if valor != 1 else "")


def pdf(datos: dict, negocio: str, ahora: datetime | None = None) -> bytes:
    ahora = ahora or datetime.now()
    doc = Documento()
    doc.texto(MARGEN, TITULO_LISTA, 20, negrita=True)
    doc.bajar(18)
    doc.texto(MARGEN, f"{negocio} · {ahora:%d/%m/%Y %H:%M}", 10, gris=True)
    doc.bajar(28)

    col_hay, col_compra, col_costo = 360, 450, ANCHO - MARGEN
    if datos["faltan"]:
        doc.texto(MARGEN, "Se acabó o se está acabando", 13, negrita=True)
        doc.bajar(18)
        doc.texto(MARGEN + 18, "Producto", 9, gris=True)
        doc.texto(col_hay, "Hay", 9, gris=True)
        doc.texto(col_compra, "Comprar", 9, gris=True)
        doc.texto(col_costo, "Costo aprox.", 9, gris=True, derecha=True)
        doc.bajar(6)
        doc.linea()
        doc.bajar(16)
        for x in datos["faltan"]:
            doc.cabe(20)
            doc.casilla(MARGEN)
            doc.texto(MARGEN + 18, x["nombre"][:52], 11)
            doc.texto(col_hay, _cantidad(x["existencia"], x["unidad"]) if x["existencia"] > 0 else "Nada", 10,
                      gris=x["existencia"] > 0, negrita=x["existencia"] <= 0)
            doc.texto(col_compra, _cantidad(x["sugerido"], x["unidad"]), 11, negrita=True)
            if x["costo_aprox"]:
                doc.texto(col_costo, dinero.formatear(x["costo_aprox"]), 10, derecha=True)
            doc.bajar(20)
        doc.linea()
        doc.bajar(16)
        doc.texto(col_costo, f"Total aprox. {dinero.formatear(datos['costo_aprox'])}", 11, negrita=True, derecha=True)
        doc.bajar(30)
    if datos["solicitados"]:
        doc.cabe(60)
        doc.texto(MARGEN, f"{TITULO_SOLICITADOS} (no los tienes)", 13, negrita=True)
        doc.bajar(22)
        for s in datos["solicitados"]:
            doc.cabe(20)
            doc.casilla(MARGEN)
            doc.texto(MARGEN + 18, s["nombre"][:60], 11)
            veces = s["veces"]
            doc.texto(col_costo, f"lo pidieron {veces} {'vez' if veces == 1 else 'veces'}", 10, gris=True, derecha=True)
            doc.bajar(20)
    if not datos["faltan"] and not datos["solicitados"]:
        doc.texto(MARGEN, "No hace falta comprar nada por ahora.", 12)
    return doc.bytes()


def _respuesta_pdf(contenido: bytes) -> Response:
    return Response(contenido, media_type="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="lista-de-compras-{datetime.now():%Y-%m-%d}.pdf"'})


def _nombre_negocio(request: Request) -> str:
    negocio = getattr(request.app.state, "negocio", None)
    try:
        return negocio.actual()["negocio"]["nombre"] if negocio else "Mi negocio"
    except Exception:  # noqa: BLE001 — el nombre es solo un adorno del PDF
        return "Mi negocio"


def _anotar(bd: BaseDatos, s: Solicitud, origen: str) -> dict:
    nombre = s.nombre
    if s.producto_id is not None:
        nombre = nombre or P.obtener(bd, s.producto_id).nombre
    return una_vez(bd, s.operacion, lambda: S.anotar(bd, nombre or "", origen=origen, producto_id=s.producto_id))


def crear_rutas(bd: BaseDatos, exigir_local: Callable[[Request], None]) -> APIRouter:
    rutas = APIRouter(dependencies=[Depends(exigir_local)])

    @rutas.get("/api/compras")
    def ver_lista():
        return lista(bd)

    @rutas.get("/api/compras/lista.pdf")
    def bajar_lista(request: Request):
        return _respuesta_pdf(pdf(lista(bd), _nombre_negocio(request)))

    @rutas.get("/api/solicitudes")
    def ver_solicitudes(limite: int = Query(50, ge=1, le=500)):
        return {"solicitudes": S.mas_solicitados(bd, limite=limite)}

    @rutas.post("/api/solicitudes")
    def anotar(s: Solicitud):
        return _anotar(bd, s, "pantalla")

    @rutas.post("/api/solicitudes/atender")
    def atender(a: Atender):
        S.atender(bd, a.clave)
        return {"solicitudes": S.mas_solicitados(bd)}

    return rutas


def crear_rutas_celular(bd: BaseDatos, exigir_llave: Callable[[Request], None], llave: Callable[[], str]) -> APIRouter:
    """Las mismas dos cosas desde el celular (con la llave del QR)."""
    rutas = APIRouter()

    @rutas.post("/api/celular/solicitudes")
    def anotar(s: Solicitud, request: Request):
        exigir_llave(request)
        return _anotar(bd, s, "celular")

    @rutas.get("/api/celular/lista-compras.pdf")
    def bajar_lista(request: Request, k: str = Query("", max_length=200)):
        # El navegador del celular abre el PDF como enlace normal: la llave viene en la dirección (?k=).
        if not (k and secrets.compare_digest(k.encode(), llave().encode())):
            exigir_llave(request)
        return _respuesta_pdf(pdf(lista(bd), _nombre_negocio(request)))

    return rutas
