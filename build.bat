@echo off
rem ==========================================================================
rem  Compila Tzinacan para Windows.
rem   1. Crea el entorno virtual .venv (Python 3.14) si no existe.
rem   2. Instala las dependencias de requirements.txt.
rem   3. Corre las pruebas (si alguna falla, no se compila).
rem   4. Genera el ejecutable con PyInstaller en dist\
rem   5. Crea el .zip para instalarlo en otras computadoras (con LEEME.txt)
rem  Uso: doble clic o "build.bat" desde una terminal en esta carpeta.
rem ==========================================================================
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo [1/5] Creando el entorno virtual .venv ...
    py -3.14 -m venv .venv || goto :error
) else (
    echo [1/5] Usando el entorno virtual existente .venv
)

echo [2/5] Instalando dependencias ...
".venv\Scripts\python.exe" -m pip install --upgrade pip --quiet || goto :error
".venv\Scripts\python.exe" -m pip install -r requirements.txt --quiet || goto :error

echo [3/5] Corriendo las pruebas ...
".venv\Scripts\python.exe" -m pytest -q -p no:cacheprovider || goto :error

echo [4/5] Generando el ejecutable ...
if exist "dist\Tzinacan" rmdir /s /q "dist\Tzinacan"
".venv\Scripts\python.exe" -m PyInstaller --noconfirm --clean tzinacan.spec || goto :error
if exist build rmdir /s /q build

echo [5/5] Creando el paquete para otras computadoras ...
".venv\Scripts\python.exe" herramientas\empaquetar.py || goto :error

echo.
echo Listo. El programa quedo en dist\Tzinacan\ (abre el .exe).
echo Para instalarlo en otra computadora, copia el .zip de dist\ y sigue LEEME.txt.
if not defined NO_PAUSA pause
exit /b 0

:error
echo.
echo *** La compilacion se detuvo por un error (ver mensajes arriba). ***
if not defined NO_PAUSA pause
exit /b 1
