"""Rutas de la pantalla de Reportes: cuentas del periodo, gráficas y el archivo de Excel."""

from __future__ import annotations

import io
import json
from collections.abc import Callable
from datetime import date, timedelta

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import Response

from tienda import fiado, reportes, solicitudes
from tienda import productos as P
from tienda.nucleo.base_datos import BaseDatos
from tienda.nucleo.errores import DatoInvalido

from .inventario import nivel

MAX_DIAS = 400  # poco más de un año por reporte


def _fechas(desde: str, hasta: str) -> tuple[date, date]:
    try:
        d, h = date.fromisoformat(desde), date.fromisoformat(hasta)
    except ValueError:
        raise DatoInvalido("Fecha no válida") from None
    if h < d:
        d, h = h, d
    if (h - d).days > MAX_DIAS:
        raise DatoInvalido("El periodo es muy largo; elige un año o menos")
    return d, h


def _faltantes(bd: BaseDatos, activos: list[P.Producto] | None = None) -> list[dict]:
    lista = []
    for p in activos if activos is not None else P.buscar(bd, limite=1_000_000):
        n = nivel(p)
        if n != "bien":
            lista.append({"id": p.id, "nombre": p.nombre, "unidad": p.unidad, "existencia": p.existencia,
                          "minimo": p.minimo, "nivel": n, "costo": p.costo_promedio})
    lista.sort(key=lambda x: (x["nivel"] != "acabado", x["existencia"] - x["minimo"]))
    return lista


def _sin_moverse(bd: BaseDatos, vendidos: set[int], activos: list[P.Producto] | None = None) -> list[dict]:
    """Lo que hay en existencia y no se vendió nada en el periodo, empezando por lo que más dinero tiene parado."""
    lista = []
    for p in activos if activos is not None else P.buscar(bd, limite=1_000_000):
        if p.id in vendidos or p.existencia <= 0:
            continue
        parado = p.costo_promedio * p.existencia // (1000 if p.unidad == "kg" else 1)
        lista.append({"id": p.id, "nombre": p.nombre, "unidad": p.unidad, "existencia": p.existencia, "parado": parado})
    lista.sort(key=lambda x: -x["parado"])
    return lista[:8]


def armar(bd: BaseDatos, d: date, h: date, *, con_lista: bool = True) -> dict:
    g = reportes.ganancia(bd, d, h)
    activos = P.buscar(bd, limite=1_000_000)
    todos = reportes.mas_vendidos(bd, d, h, cuantos=100_000)
    deudores = fiado.deudores(bd)
    un_dia = d == h
    # Para comparar: el periodo anterior del mismo largo
    largo = (h - d).days + 1
    antes = reportes.ganancia(bd, d - timedelta(days=largo), d - timedelta(days=1))
    return {
        "desde": d.isoformat(), "hasta": h.isoformat(),
        "resumen": {"vendido": g.ventas, "costo": g.costo, "ganancia": g.ganancia, "ventas": g.numero_ventas,
                    **reportes.formas_de_pago(bd, d, h)},
        "anterior": {"vendido": antes.ventas, "ganancia": antes.ganancia, "ventas": antes.numero_ventas},
        "grafica": {"por": "hora", "puntos": reportes.por_hora(bd, d)} if un_dia
                   else {"por": "dia", "puntos": reportes.por_dia(bd, d, h)},
        "mas_vendidos": todos[:10],
        "mas_ganancia": sorted(todos, key=lambda x: -x["ganancia"])[:10],
        "faltantes": _faltantes(bd, activos),
        "sin_moverse": _sin_moverse(bd, {x["producto_id"] for x in todos}, activos),
        "prestamos": {"deben": sum(c.saldo for c in deudores), "personas": len(deudores),
                      "deudores": [{"nombre": c.nombre, "saldo": c.saldo} for c in deudores[:6]]},
        "cortes": reportes.cortes_entre(bd, d, h),
        "lista_ventas": reportes.lista_de_ventas(bd, d, h) if con_lista else None,
        "numero_ventas_lista": reportes.cuantas_ventas(bd, d, h),
        # Lo que piden y no hay (lo pendiente hoy, no solo del periodo): para decidir qué comprar.
        "solicitados": solicitudes.mas_solicitados(bd, limite=10),
    }


def _json(datos) -> Response:
    """Más rápido que la conversión automática de FastAPI: con un año de ventas, segundos menos."""
    return Response(json.dumps(datos, ensure_ascii=False, separators=(",", ":")), media_type="application/json")


def excel(bd: BaseDatos, d: date, h: date) -> bytes:
    """El reporte en Excel. Se escribe renglón por renglón ("solo escritura"): un año de
    ventas sale en segundos en lugar de casi un minuto en una computadora lenta."""
    from openpyxl import Workbook
    from openpyxl.cell import WriteOnlyCell
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    datos = armar(bd, d, h, con_lista=False)
    libro = Workbook(write_only=True)
    pesos = '"$"#,##0.00'
    negrita = Font(bold=True, color="FFFFFF")
    fondo = PatternFill("solid", fgColor="3A3530")
    centro = Alignment(horizontal="center")

    def hoja(nombre: str, encabezados: list[str], filas, dinero: set[int] = frozenset(),
             titulo: str | None = None) -> None:
        filas = list(filas)
        ws = libro.create_sheet(nombre)
        for i, enc in enumerate(encabezados, 1):  # el ancho se calcula con los primeros 500 renglones
            largo = max([len(str(enc))] + [len(str(f[i - 1])) for f in filas[:500]
                                           if i - 1 < len(f) and f[i - 1] is not None])
            ws.column_dimensions[get_column_letter(i)].width = min(48, largo + 3)
        ws.freeze_panes = "A4" if titulo else "A2"
        if titulo:
            celda = WriteOnlyCell(ws, value=titulo)
            celda.font = Font(bold=True, size=14)
            ws.append([celda])
            ws.append([])
        encabezado = []
        for enc in encabezados:
            c = WriteOnlyCell(ws, value=enc)
            c.font, c.fill, c.alignment = negrita, fondo, centro
            encabezado.append(c)
        ws.append(encabezado)
        for f in filas:
            if dinero:
                f = list(f)
                for col in dinero:
                    if col - 1 < len(f) and isinstance(f[col - 1], float):  # el dinero siempre llega en pesos con decimales
                        c = WriteOnlyCell(ws, value=f[col - 1])
                        c.number_format = pesos
                        f[col - 1] = c
            ws.append(f)

    def cant(cantidad: int, unidad: str):
        return cantidad / 1000 if unidad == "kg" else cantidad

    r = datos["resumen"]
    hoja("Resumen", ["Concepto", "Cantidad"], [
        ["Vendiste", r["vendido"] / 100], ["Costo de esa mercancía", r["costo"] / 100],
        ["Ganancia", r["ganancia"] / 100], ["Número de ventas", r["ventas"]],
        ["Cobrado en efectivo", r["efectivo"] / 100], ["Vendido a crédito", r["prestado"] / 100],
        ["Pagos recibidos de crédito", r["pagos_de_prestamos"] / 100], ["Ventas canceladas", r["canceladas"]],
        ["Saldo pendiente de crédito (todos)", datos["prestamos"]["deben"] / 100],
    ], {2}, titulo=f"Reporte · {d:%d/%m/%Y}" + ("" if d == h else f" al {h:%d/%m/%Y}"))

    cobrado = reportes.cobrado_por_dia(bd, d, h)
    hoja("Para el contador", ["Día", "Ventas de contado", "Cobrado en ventas", "Pagos de crédito recibidos",
                              "Total cobrado", "Vendido a crédito (aún no cobrado)"],
         [[date.fromisoformat(x["dia"]).strftime("%d/%m/%Y"), x["ventas_contado"], x["contado"] / 100,
           x["pagos_credito"] / 100, x["cobrado"] / 100, x["vendido_a_credito"] / 100] for x in cobrado]
         + [["Total", sum(x["ventas_contado"] for x in cobrado), sum(x["contado"] for x in cobrado) / 100,
             sum(x["pagos_credito"] for x in cobrado) / 100, sum(x["cobrado"] for x in cobrado) / 100,
             sum(x["vendido_a_credito"] for x in cobrado) / 100]],
         {3, 4, 5, 6},
         titulo="Ingresos cobrados por día (precios con impuestos incluidos) · para la factura global")

    g = datos["grafica"]
    if g["por"] == "hora":
        hoja("Por hora", ["Hora", "Ventas", "Vendiste", "Ganancia"],
             [[f"{p['hora']}:00", p["ventas"], p["vendido"] / 100, p["ganancia"] / 100] for p in g["puntos"] if p["ventas"]],
             {3, 4})
    else:
        hoja("Por día", ["Día", "Ventas", "Vendiste", "Ganancia"],
             [[date.fromisoformat(p["dia"]).strftime("%d/%m/%Y"), p["ventas"], p["vendido"] / 100, p["ganancia"] / 100]
              for p in g["puntos"]], {3, 4})
    hoja("Más vendidos", ["Producto", "Cantidad", "Unidad", "Vendiste", "Ganancia"],
         [[x["nombre"], cant(x["cantidad"], x["unidad"]), "kg" if x["unidad"] == "kg" else "pzas",
           x["vendido"] / 100, x["ganancia"] / 100] for x in reportes.mas_vendidos(bd, d, h, cuantos=100_000)], {4, 5})
    hoja("Ventas", ["Venta", "Fecha y hora", "Forma de pago", "Cliente", "Producto", "Cantidad", "Unidad",
                    "Precio", "Subtotal", "Costo"],
         ([v["venta"], v["cuando"], "Crédito" if v["forma_pago"] == "fiado" else "Efectivo", v["cliente"] or "",
           v["producto"], cant(v["cantidad"], v["unidad"]), "kg" if v["unidad"] == "kg" else "pza",
           v["precio_unitario"] / 100, v["subtotal"] / 100, v["costo"] / 100]
          for v in reportes.ventas_detalle(bd, d, h)), {8, 9, 10})
    hoja("Por acabarse", ["Producto", "Hay", "Mínimo", "Unidad", "Cómo va"],
         [[x["nombre"], cant(x["existencia"], x["unidad"]), cant(x["minimo"], x["unidad"]),
           "kg" if x["unidad"] == "kg" else "pzas", "Se acabó" if x["nivel"] == "acabado" else "Se está acabando"]
          for x in datos["faltantes"]])
    hoja("Crédito", ["Cliente", "Saldo pendiente"], [[c.nombre, c.saldo / 100] for c in fiado.deudores(bd)], {2})
    if datos["solicitados"]:
        hoja("Más solicitados", ["Producto", "Veces que lo pidieron", "Primera vez", "Última vez"],
             [[s["nombre"], s["veces"], s["primera"], s["ultima"]] for s in solicitudes.mas_solicitados(bd, limite=500)])
    if datos["cortes"]:
        hoja("Cierres de caja", ["Abrió", "Cerró", "Fondo", "Debía haber", "Contó", "Diferencia", "Nota"],
             [[k["abierto"], k["cerrado"], k["fondo"] / 100, k["esperado"] / 100, k["contado"] / 100,
               k["diferencia"] / 100, k["nota"] or ""] for k in datos["cortes"]], {3, 4, 5, 6})
    salida = io.BytesIO()
    libro.save(salida)
    return salida.getvalue()


def crear_rutas(bd: BaseDatos, exigir_local: Callable[[Request], None]) -> APIRouter:
    rutas = APIRouter(dependencies=[Depends(exigir_local)])

    @rutas.get("/api/reportes")
    def ver(desde: str, hasta: str, lista: bool = True):
        """lista=false: sin la lista de cada venta (la pantalla la pide por páginas)."""
        return _json(armar(bd, *_fechas(desde, hasta), con_lista=lista))

    @rutas.get("/api/reportes/ventas")
    def ventas_por_pagina(desde: str, hasta: str, saltar: int = Query(0, ge=0),
                          cuantas: int = Query(200, ge=1, le=1000)):
        """Las ventas del periodo de la más reciente a la más vieja, de a `cuantas`."""
        d, h = _fechas(desde, hasta)
        lista = reportes.lista_de_ventas(bd, d, h, recientes_primero=True, saltar=saltar, cuantas=cuantas)
        total = reportes.cuantas_ventas(bd, d, h)
        siguiente = saltar + len(lista)
        return _json({"ventas": lista, "total": total, "siguiente": siguiente if siguiente < total else None})

    @rutas.get("/api/reportes/excel")
    def bajar(desde: str, hasta: str):
        d, h = _fechas(desde, hasta)
        nombre = f"reporte-tienda-{d:%Y-%m-%d}" + ("" if d == h else f"-al-{h:%Y-%m-%d}") + ".xlsx"
        return Response(excel(bd, d, h), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": f'attachment; filename="{nombre}"'})

    return rutas
