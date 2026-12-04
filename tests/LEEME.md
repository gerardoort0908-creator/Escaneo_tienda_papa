# tests — pruebas automáticas

Revisan cada parte del programa en segundos. Si algo se rompe al hacer un cambio, aquí se nota.
Hoy pasan **237**: 203 de Python y 34 de JavaScript.

Para correrlas (desde la carpeta TiendaPapa, en la Terminal):

```
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python -m pytest
node --test tests/*.test.js
```

| Pruebas de… | Archivos |
|---|---|
| Reglas del dinero y la base de datos | `test_tienda_*.py` |
| Pantallas Vender, Productos, Préstamos, Caja, Reportes | `test_vender.py`, `test_inventario.py`, `test_fiado_caja.py`, `test_reportes_rutas.py` |
| App del celular | `test_vender_celular.py` |
| Escáner y conexión | `test_api.py`, `test_escaneos.py`, `test_codigos.py`, `test_certificados.py`, `test_red.py`, `test_puertos.py` |
| Cuentas de las pantallas (JavaScript) | `*.test.js` |
| Preparación común | `conftest.py` |
