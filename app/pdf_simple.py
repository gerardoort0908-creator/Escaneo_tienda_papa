"""Un PDF sencillo (texto, renglones y casillas) sin instalar nada más.

Lo usa la lista de compras: tamaño carta, letra Helvetica, acentos y ñ en español.
"""

from __future__ import annotations

ANCHO, ALTO = 612, 792  # carta, en puntos
MARGEN = 48


def _texto_pdf(texto: str) -> str:
    crudo = texto.encode("cp1252", errors="replace").decode("latin-1")
    return crudo.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


class Documento:
    def __init__(self) -> None:
        self._paginas: list[list[str]] = []
        self.y = 0.0
        self.nueva_pagina()

    def nueva_pagina(self) -> None:
        self._paginas.append([])
        self.y = ALTO - MARGEN

    def cabe(self, alto: float) -> None:
        if self.y - alto < MARGEN:
            self.nueva_pagina()

    def texto(self, x: float, texto: str, tamano: float = 11, negrita: bool = False, gris: bool = False,
              derecha: bool = False) -> None:
        if derecha:  # aproximado: Helvetica mide ~0.5 del tamaño por letra
            x -= len(texto) * tamano * 0.5
        color = "0.45 g " if gris else "0 g "
        letra = "F2" if negrita else "F1"
        self._paginas[-1].append(f"BT {color}/{letra} {tamano} Tf {x:.1f} {self.y:.1f} Td ({_texto_pdf(texto)}) Tj ET")

    def linea(self, grosor: float = 0.5) -> None:
        self._paginas[-1].append(f"0.7 G {grosor} w {MARGEN} {self.y:.1f} m {ANCHO - MARGEN} {self.y:.1f} l S")

    def casilla(self, x: float, lado: float = 10) -> None:
        self._paginas[-1].append(f"0 G 0.8 w {x:.1f} {self.y - 1:.1f} {lado} {lado} re S")

    def bajar(self, cuanto: float) -> None:
        self.y -= cuanto

    def bytes(self) -> bytes:
        objetos: list[bytes] = []

        def agregar(contenido: bytes) -> int:
            objetos.append(contenido)
            return len(objetos)

        catalogo = agregar(b"")  # se llena al final
        paginas_id = agregar(b"")
        f1 = agregar(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")
        f2 = agregar(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>")
        hijos = []
        total = len(self._paginas)
        for n, ops in enumerate(self._paginas, 1):
            pie = f"BT 0.45 g /F1 9 Tf {ANCHO / 2 - 20:.1f} 28 Td (Hoja {n} de {total}) Tj ET"
            flujo = "\n".join(ops + [pie]).encode("latin-1")
            contenido = agregar(b"<< /Length %d >>\nstream\n" % len(flujo) + flujo + b"\nendstream")
            hijos.append(agregar(
                f"<< /Type /Page /Parent {paginas_id} 0 R /MediaBox [0 0 {ANCHO} {ALTO}] "
                f"/Resources << /Font << /F1 {f1} 0 R /F2 {f2} 0 R >> >> /Contents {contenido} 0 R >>".encode()))
        objetos[catalogo - 1] = f"<< /Type /Catalog /Pages {paginas_id} 0 R >>".encode()
        objetos[paginas_id - 1] = (f"<< /Type /Pages /Kids [{' '.join(f'{h} 0 R' for h in hijos)}] "
                                   f"/Count {len(hijos)} >>").encode()
        salida = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
        posiciones = []
        for i, obj in enumerate(objetos, 1):
            posiciones.append(len(salida))
            salida += b"%d 0 obj\n" % i + obj + b"\nendobj\n"
        xref = len(salida)
        salida += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objetos) + 1)
        for p in posiciones:
            salida += b"%010d 00000 n \n" % p
        salida += b"trailer\n<< /Size %d /Root %d 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objetos) + 1, catalogo, xref)
        return bytes(salida)
