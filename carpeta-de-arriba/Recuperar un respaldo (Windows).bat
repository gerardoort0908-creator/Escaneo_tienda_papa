@echo off
REM Doble clic para regresar los datos a un respaldo anterior (solo si algo salio mal).
cd /d "%~dp0programa"
if exist ".venv\Scripts\python.exe" (".venv\Scripts\python.exe" recuperar.py) else (py -3 recuperar.py)
