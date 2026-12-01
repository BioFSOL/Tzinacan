@echo off
rem Abre Tzinacan usando el entorno virtual .venv del proyecto
rem (sin dejar una consola abierta). Si prefieres no usar Python, abre el
rem ejecutable compilado: dist\Tzinacan\*.exe
cd /d "%~dp0"
if not exist ".venv\Scripts\pythonw.exe" (
    echo No existe el entorno virtual .venv.
    echo Ejecuta build.bat una vez para crearlo, o abre el programa compilado en la carpeta dist\
    pause
    exit /b 1
)
start "" ".venv\Scripts\pythonw.exe" "lanzador.py"
