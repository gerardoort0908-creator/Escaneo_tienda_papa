# static — lo que se ve en pantalla

Cada pantalla tiene tres archivos: `.html` (qué hay), `.css` (cómo se ve) y `.js` (qué hace al tocarla).
Los archivos que terminan en `-logica.js` son las cuentas sin pantalla; tienen sus pruebas en `tests/`.

| Pantalla | Archivos |
|---|---|
| Vender y cobrar | `vender.html`, `vender.css`, `vender.js`, `venta.js` (cuentas del cobro y el cambio) |
| Productos | `productos.html`, `productos.js` |
| Llegó mercancía | `mercancia.html`, `mercancia.js` |
| Productos y mercancía (comparten) | `inventario.css`, `inventario-logica.js` |
| Préstamos | `fiado.html`, `fiado.js` |
| Corte de caja | `caja.html`, `caja.js` |
| Préstamos y caja (comparten) | `cuentas.css`, `cuentas-logica.js` |
| Reportes | `reportes.html`, `reportes.css`, `reportes.js`, `reportes-logica.js` |
| App del celular | `celular.html`, `celular.css`, `celular.js`, `lector.js` (la cámara), `celular-sw.js` (que abra sin PC), `celular-icono.png` |
| Todas las pantallas | `base.css` (colores, letra, fondo), `comun.js` (barra de arriba, menú, buscar, conectar celular, avisos) |
| Prueba del escáner (la primera) | `pantalla.html`, `pantalla.js`, `logica.js`, `estilos.css` |
| Quitar el aviso del celular | `sello.html` |

## vendor/

Piezas hechas por otros, guardadas aquí para no necesitar internet. Cada una trae su licencia.

| Archivo | Qué es |
|---|---|
| `zxing-0.21.3.min.js` | Lee códigos de barras con la cámara (lo usa el iPhone). |
| `chart-4.4.1.min.js` | Dibuja las gráficas de Reportes (Chart.js). |
| `hanken-grotesk.woff2` | La letra de todo el programa. |
