"""Crea el ZIP para instalar el programa en otras computadoras.

Uso (después de generar el ejecutable con PyInstaller):
    .venv\\Scripts\\python.exe herramientas\\empaquetar.py

Resultado: ``dist/Tzinacan_<versión>_Windows.zip`` con la
carpeta del programa, LEEME.txt (requisitos e instalación), README.md y la
licencia (LICENSE.txt).
"""

from __future__ import annotations

import sys
import zipfile
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
from tzinacan import __version__  # noqa: E402

CARPETA = "Tzinacan"


def empaquetar() -> Path:
    programa = RAIZ / "dist" / CARPETA
    exe = programa / f"{CARPETA}.exe"
    if not exe.is_file():
        raise SystemExit(f"No existe {exe}. Genera primero el ejecutable (build.bat).")
    destino = RAIZ / "dist" / f"Tzinacan_{__version__}_Windows.zip"
    leeme = (RAIZ / "herramientas" / "LEEME.txt").read_text(encoding="utf-8")
    leeme = leeme.replace("{version}", __version__).replace("\n", "\r\n")
    with zipfile.ZipFile(destino, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for ruta in sorted(programa.rglob("*")):
            if ruta.is_file():
                nombre = ruta.relative_to(programa.parent).as_posix()
                if not nombre.isascii():
                    raise SystemExit(f"Nombre con caracteres no ASCII (se estropearía al "
                                     f"descomprimir en Windows): {nombre}")
                z.write(ruta, nombre)
        # LEEME en UTF-8 con BOM para que el Bloc de notas muestre bien los acentos
        z.writestr(f"{CARPETA}/LEEME.txt", "﻿" + leeme)
        z.write(RAIZ / "README.md", f"{CARPETA}/README.md")
        z.write(RAIZ / "LICENSE", f"{CARPETA}/LICENSE.txt")
    return destino


if __name__ == "__main__":
    ruta = empaquetar()
    print(f"Paquete creado: {ruta} ({ruta.stat().st_size / 1e6:.0f} MB)")
