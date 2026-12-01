"""Ejecución de la depuración en un hilo aparte (la ventana nunca se congela).

El hilo solo coordina: el análisis en sí corre en varios procesos
(``ProcessPoolExecutor`` dentro de ``depurar``) para usar todos los núcleos.
"""

from __future__ import annotations

import threading
import traceback
from pathlib import Path

from PySide6.QtCore import QCoreApplication, QObject, QThread, Signal, Slot

from ..core.config import Parametros
from ..core.lote import ErrorLote, Progreso, depurar


class Trabajador(QObject):
    """Corre ``depurar`` y emite señales de avance."""

    progreso = Signal(int, int, object)   # hechos, total, fila
    terminado = Signal(object)            # Resumen
    fallo = Signal(str)                   # mensaje para el usuario

    def __init__(self, entrada: Path, salida: Path, p: Parametros, procesos: int) -> None:
        super().__init__()
        self._args = (entrada, salida, p, procesos)
        self._cancelar = threading.Event()

    def cancelar(self) -> None:
        """Pide detener el lote; los archivos en curso terminan y se guardan."""
        self._cancelar.set()

    @property
    def cancelando(self) -> bool:
        return self._cancelar.is_set()

    def _avance(self, pr: Progreso) -> None:
        self.progreso.emit(pr.hechos, pr.total, pr.fila)

    @Slot()
    def ejecutar(self) -> None:
        entrada, salida, p, procesos = self._args
        try:
            resumen = depurar(entrada, salida, p, progreso=self._avance, cancelado=self._cancelar.is_set,
                              procesos=procesos)
        except ErrorLote as e:
            self.fallo.emit(str(e))
        except Exception:  # error inesperado: se muestra completo para poder reportarlo
            self.fallo.emit("Error inesperado:\n" + traceback.format_exc())
        else:
            self.terminado.emit(resumen)
        finally:
            hilo = QThread.currentThread()
            # Devolver el objeto al hilo principal: así se destruye ahí y no queda
            # ligado a un hilo terminado (eso provocaba cierres abruptos al salir).
            app = QCoreApplication.instance()
            if app is not None:
                self.moveToThread(app.thread())
            # El propio hilo pide terminar su ciclo de eventos. (Si se conectara
            # `terminado` a `hilo.quit`, la llamada iría en cola al hilo principal
            # y un `hilo.wait()` en el hilo principal nunca terminaría.)
            hilo.quit()


class TrabajadorFuncion(QObject):
    """Corre ``funcion(progreso, cancelado)`` en otro hilo (p. ej. la calibración).

    ``progreso(hechos, total)`` emite la señal del mismo nombre; las excepciones
    de los tipos en ``errores_esperados`` se entregan como mensaje simple.
    """

    progreso = Signal(int, int)
    terminado = Signal(object)
    fallo = Signal(str)

    def __init__(self, funcion, errores_esperados: tuple = ()) -> None:
        super().__init__()
        self._funcion = funcion
        self._esperados = errores_esperados
        self._cancelar = threading.Event()

    def cancelar(self) -> None:
        self._cancelar.set()

    @Slot()
    def ejecutar(self) -> None:
        try:
            resultado = self._funcion(lambda h, t: self.progreso.emit(h, t),
                                      self._cancelar.is_set)
        except self._esperados as e:
            self.fallo.emit(str(e))
        except Exception:
            self.fallo.emit("Error inesperado:\n" + traceback.format_exc())
        else:
            self.terminado.emit(resultado)
        finally:
            app = QCoreApplication.instance()
            if app is not None:
                self.moveToThread(app.thread())
            QThread.currentThread().quit()


def lanzar(trabajador: QObject) -> QThread:
    """Crea el hilo, mueve el trabajador a él y lo inicia. El hilo termina solo
    cuando ``ejecutar`` acaba (con éxito, error o cancelación)."""
    hilo = QThread()
    trabajador.moveToThread(hilo)
    hilo.started.connect(trabajador.ejecutar)
    hilo.start()
    return hilo
