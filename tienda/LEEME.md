# tienda — las reglas del negocio

Aquí se decide qué pasa con el dinero, el inventario y los clientes. No tiene pantallas.
Cada módulo escribe solo en sus propias tablas y lleva su propio registro en `datos/registros/`.

| Archivo | Qué hace |
|---|---|
| `ventas.py` | Cobrar en efectivo, vender a préstamo y cancelar una venta. |
| `productos.py` | Productos, precios, costo promedio, inventario, llegadas de mercancía y conteos. |
| `fiado.py` | Clientes que se llevan y pagan después (en pantalla: Préstamos). |
| `caja.py` | Abrir la caja con un fondo, sacar dinero y hacer el corte. |
| `reportes.py` | Solo lee: cuánto se vendió, se ganó, qué se vende más. Nunca cambia nada. |
| `nucleo/` | Lo que comparten todos (ver su LEEME). |
