"""Lanzador de la interfaz.

Es el punto de entrada del ejecutable de PyInstaller y también se puede abrir
con doble clic: si Windows lo abre con un Python que no tiene las bibliotecas
(por ejemplo, el Python del sistema), se vuelve a lanzar con el del entorno
virtual ``.venv`` del proyecto, sin ventana de consola. Si algo falla, el error
se muestra en una ventana en lugar de perderse en una consola que se cierra.
"""

import multiprocessing
import os
import subprocess
import sys
import traceback
from pathlib import Path

PROYECTO = Path(__file__).resolve().parent
PYTHON_VENV = PROYECTO / ".venv" / "Scripts" / "pythonw.exe"


def mostrar_error(mensaje: str) -> None:
    """Ventana de error de Windows (no necesita Qt)."""
    try:
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, mensaje, "Tzinacan", 0x10)
    except Exception:
        print(mensaje, file=sys.stderr)


def en_entorno_del_proyecto() -> bool:
    """True si este Python es el del entorno virtual del proyecto."""
    try:
        return Path(sys.prefix).resolve() == (PROYECTO / ".venv").resolve()
    except OSError:
        return False


def relanzar_con_venv() -> bool:
    """Si corresponde, abre de nuevo este archivo con el Python de .venv. Devuelve
    True si lo relanzó."""
    if getattr(sys, "frozen", False) or en_entorno_del_proyecto() or not PYTHON_VENV.is_file():
        return False
    subprocess.Popen([str(PYTHON_VENV), str(Path(__file__).resolve()), *sys.argv[1:]],
                     cwd=str(PROYECTO), creationflags=getattr(subprocess, "DETACHED_PROCESS", 0))
    return True


if __name__ == "__main__":
    # debe ir antes que todo: en el ejecutable, los procesos hijos del análisis
    # en paralelo vuelven a ejecutar este archivo
    multiprocessing.freeze_support()
    if relanzar_con_venv():
        sys.exit(0)
    try:
        from tzinacan.app import main
    except ImportError as e:
        if getattr(sys, "frozen", False):
            detalle = "El ejecutable está incompleto: vuelve a generarlo con build.bat."
        elif not PYTHON_VENV.is_file():
            detalle = ("No existe el entorno virtual .venv del proyecto.\n"
                       "Ejecuta build.bat una vez para crearlo, o abre el programa ya "
                       "compilado en dist\\Tzinacan\\.")
        else:
            detalle = ("Faltan bibliotecas en el entorno .venv. Ejecuta build.bat para "
                       "reinstalarlas.")
        mostrar_error(f"No se pudo iniciar el programa.\n\n{detalle}\n\n"
                      f"Python usado: {sys.executable} ({sys.version.split()[0]})\n"
                      f"Error: {e}")
        sys.exit(1)
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except Exception:
        mostrar_error("Error inesperado:\n\n" + traceback.format_exc())
        sys.exit(1)
