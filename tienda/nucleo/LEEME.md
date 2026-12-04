# nucleo — lo que comparten todos los módulos

| Archivo | Qué hace |
|---|---|
| `base_datos.py` | Abre el archivo `datos/tienda.sqlite` y guarda todo-o-nada. |
| `esquema.py` | Las tablas, qué módulo es dueño de cada una, y los candados para que nada se borre. |
| `dinero.py` | Todo el dinero en centavos enteros ($22 = 2200). |
| `respaldos.py` | Copia diaria (últimas 30) y mensual (para siempre), revisadas. |
| `registro.py` | Un archivo de registro por módulo (`ventas.log`, `fiado.log`…). |
| `errores.py` | Mensajes de error en palabras sencillas. |
| `reloj.py` | La hora de la tienda, para que los reportes por día cuadren. |
