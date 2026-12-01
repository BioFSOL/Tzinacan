"""Punto de entrada de la interfaz gráfica.

Uso:  python -m tzinacan.app
      python -m tzinacan.app --autoprueba ENTRADA SALIDA INFORME.txt

El modo ``--autoprueba`` (sin ventana visible) depura ENTRADA en SALIDA con la
interfaz real, abre un archivo en el visor, prepara su audio y escribe un
informe; sirve para verificar el ejecutable empaquetado.
"""

from __future__ import annotations

import multiprocessing
import sys
from pathlib import Path

RECURSOS = Path(__file__).resolve().parent / "recursos"


ID_APLICACION = "UNAM.Tzinacan"


def identificar_en_windows() -> None:
    """Da al proceso una identidad propia en la barra de tareas de Windows.

    Sin esto, Windows agrupa la ventana con el ejecutable que la lanzó
    (pythonw.exe al abrirlo con «Abrir Tzinacan.bat») o con un acceso directo
    anclado antiguo, y puede mostrar un icono genérico en lugar del de Tzinacan.
    """
    if sys.platform != "win32":
        return
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(ID_APLICACION)
    except (AttributeError, OSError):
        pass


def crear_aplicacion(argv: list[str]):
    """Crea la QApplication con nombre e icono."""
    from PySide6.QtGui import QIcon
    from PySide6.QtWidgets import QApplication

    from .ui.ventana_principal import TITULO

    identificar_en_windows()
    app = QApplication(argv)
    app.setApplicationName(TITULO)
    app.setOrganizationName("Tzinacan")
    icono = RECURSOS / "icono.ico"
    if icono.is_file():
        app.setWindowIcon(QIcon(str(icono)))
    return app


# Nombres con los que las versiones anteriores (hasta 0.6.0) guardaban sus ajustes
_AJUSTES_ANTERIORES = ("Depurador de murcielagos", "Depurador de murciélagos")


def migrar_ajustes(nuevos, anteriores) -> bool:
    """Copia los ajustes del nombre anterior del programa si los nuevos están vacíos.

    Así, quien ya usaba el programa conserva sus carpetas, parámetros y
    preferencias del visor. Los ajustes anteriores no se borran.
    """
    if nuevos.allKeys() or not anteriores.allKeys():
        return False
    for clave in anteriores.allKeys():
        nuevos.setValue(clave, anteriores.value(clave))
    nuevos.sync()
    return True


def cerrar_ventana(ventana) -> None:
    """Destruye la ventana desde Qt mientras la aplicación existe.

    Dejar que Python la destruya (``del`` o al salir) provocaba cierres
    abruptos ocasionales: los modelos y la selección emiten señales hacia
    métodos de una ventana a medio destruir.
    """
    from PySide6.QtCore import QCoreApplication, QEvent

    ventana.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def main(argv: list[str] | None = None) -> int:
    """Abre la ventana principal."""
    argv = sys.argv if argv is None else argv
    if len(argv) >= 5 and argv[1] == "--autoprueba":
        return autoprueba(Path(argv[2]), Path(argv[3]), Path(argv[4]))

    from .ui.ventana_principal import VentanaPrincipal

    from PySide6.QtCore import QSettings

    app = crear_aplicacion(argv)
    migrar_ajustes(QSettings(), QSettings(*_AJUSTES_ANTERIORES))
    ventana = VentanaPrincipal()
    ventana.show()
    codigo = app.exec()
    cerrar_ventana(ventana)
    return codigo


def autoprueba(entrada: Path, salida: Path, informe: Path) -> int:
    """Recorre el flujo completo sin mostrar ventanas y escribe un informe."""
    import os
    import platform
    import tempfile
    import time
    import traceback

    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    lineas = [f"Python {platform.python_version()} · empaquetado: {getattr(sys, 'frozen', False)}",
              f"Ejecutable: {sys.executable}", f"Entrada: {entrada}", f"Salida: {salida}"]
    codigo = 1
    try:
        from PySide6.QtCore import QSettings
        from .ui.ventana_principal import VentanaPrincipal

        app = crear_aplicacion([sys.argv[0]])

        def esperar(condicion, limite: float = 300) -> None:
            t0 = time.monotonic()
            while not condicion():
                app.processEvents()
                time.sleep(0.02)
                if time.monotonic() - t0 > limite:
                    raise TimeoutError("tiempo de espera agotado")

        ajustes = QSettings(str(Path(tempfile.mkdtemp()) / "autoprueba.ini"),
                            QSettings.Format.IniFormat)
        v = VentanaPrincipal(ajustes)
        v.show()
        v.sel_entrada.establecer(entrada)
        v.sel_salida.establecer(salida)
        v.combo_png.setCurrentIndex(v.combo_png.findData("todos"))
        v.spin_procesos.setValue(2)  # prueba también los procesos en paralelo
        t0 = time.monotonic()
        v.depurar()
        esperar(lambda: v.ultimo_resumen is not None)
        r = v.ultimo_resumen
        lineas.append(f"Depuración: {r.procesados} de {r.total} archivos en "
                      f"{time.monotonic() - t0:.1f} s; conteos {r.conteos}")
        lineas.append(f"PNG generados: {len(list((salida / 'espectrogramas').rglob('*.png')))}")

        con_pulsos = next(f for f in v.revision.filas if (f.get("n_pulsos_validos") or 0) > 0)
        v.seleccionar(con_pulsos["ruta_relativa"])
        esperar(lambda: v.visor.imagen.image is not None and not v.visor._calculando)
        lineas.append(f"Visor: {con_pulsos['ruta_relativa']} con {v.visor.tabla.rowCount()} "
                      f"eventos; imagen {v.visor.imagen.image.shape}")
        ruta, _, factor = v.visor.preparar_audio()
        lineas.append(f"Audio: {ruta.name} ({ruta.stat().st_size} bytes, factor 1/{factor})")
        v.visor._crear_reproductor()
        lineas.append("QtMultimedia: reproductor creado")
        # lectura de FLAC (soundfile y libsndfile incluidos en el ejecutable)
        import numpy as np
        import soundfile
        from .core.wav_guano import leer_audio
        prueba_flac = Path(tempfile.mkdtemp()) / "prueba.flac"
        soundfile.write(str(prueba_flac), np.zeros(4096), 256000, subtype="PCM_16")
        lineas.append(f"FLAC: {leer_audio(prueba_flac).n_muestras} muestras leídas")
        v.visor.chk_avanzar.setChecked(False)
        v.aplicar_decision("revisar")
        lineas.append(f"Decisión manual guardada: "
                      f"{v.revision.fila(con_pulsos['ruta_relativa'])['decision_manual']}")
        v.close()
        cerrar_ventana(v)
        lineas.append("RESULTADO: OK")
        codigo = 0
    except Exception:
        lineas.append("RESULTADO: FALLÓ\n" + traceback.format_exc())
    informe.write_text("\n".join(lineas) + "\n", encoding="utf-8")
    return codigo


if __name__ == "__main__":
    # necesario para los procesos en paralelo en el ejecutable de PyInstaller
    multiprocessing.freeze_support()
    sys.exit(main())
