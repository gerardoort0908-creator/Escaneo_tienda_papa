# app — el servidor y las pantallas

Aquí está lo que conecta las pantallas y el celular con las reglas de la tienda (`tienda/`).
Lo que se ve en pantalla está en `static/`.

| Archivo | Qué hace |
|---|---|
| `main.py` | El servidor: abre cada pantalla y recibe los escaneos del celular. |
| `vender.py` | Lo que usa la pantalla **Vender y cobrar**. |
| `inventario.py` | Lo que usan **Productos** y **Llegó mercancía**. |
| `fiado_caja.py` | Lo que usan **Préstamos** y **Corte de caja**. |
| `reportes_rutas.py` | Lo que usa **Reportes**: cuentas, gráficas y el archivo de Excel. |
| `vender_celular.py` | La **app del celular**: vender sin la PC y pasar las ventas cuando la encuentra. |
| `escaneos.py` | Recibe cada escaneo una sola vez y avisa a la pantalla. |
| `codigos.py` | Revisa que el código de barras esté bien leído. |
| `certificados.py` | Hace el "sello" para que el celular pueda usar la cámara con conexión segura. |
| `red.py` | Averigua la dirección de la computadora en el WiFi (la que va en el QR). |
| `puertos.py` | Al arrancar, cierra una copia vieja del programa si quedó abierta. |
| `ejemplo.py` | Productos y clientes de práctica (modo `probar-ejemplo`). |
