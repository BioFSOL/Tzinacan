"""Ventana de evaluación (decisiones manuales vs. automáticas) y calibración."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (QAbstractItemView, QDialog, QDialogButtonBox, QGroupBox,
                               QHBoxLayout, QHeaderView, QLabel, QProgressBar, QPushButton,
                               QTableWidget, QTableWidgetItem, QVBoxLayout)

from ..core.config import Parametros
from ..core.evaluacion import (AUTOMATICAS, COSTO_FALSO, COSTO_PERDIDO, COSTO_REVISAR,
                               MANUALES, Calibracion, Combinacion, ErrorEvaluacion, calibrar,
                               evaluar_carpeta, porcentaje)
from .estilos import texto_categoria, tooltip
from .trabajador import TrabajadorFuncion, lanzar

FILAS_MOSTRADAS = 15
PARAMETROS_CALIBRADOS = ("contraste_min_db", "actividad_vecina_max", "pulsos_min",
                         "pulsos_revisar")


def _celda(texto: str, numero: bool = False, negrita: bool = False) -> QTableWidgetItem:
    item = QTableWidgetItem(texto)
    if numero:
        item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
    if negrita:
        f = QFont()
        f.setBold(True)
        item.setFont(f)
    return item


class DialogoCalibracion(QDialog):
    """Muestra la matriz de confusión de una carpeta de salida y busca los
    parámetros que menos fallan con las decisiones manuales."""

    parametros_elegidos = Signal(object)  # Parametros con los valores calibrados

    def __init__(self, salida: Path, base: Parametros, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Evaluar y calibrar")
        self.resize(760, 680)
        self.salida = Path(salida)
        self.base = base
        self.calibracion: Calibracion | None = None
        self._trabajador: TrabajadorFuncion | None = None
        self._hilo = None

        intro = QLabel(
            "Compara la clasificación automática con tus decisiones manuales (teclas 1, 2 y "
            "3). Solo cuentan los archivos que ya revisaste; si revisaste sobre todo los de "
            "«revisar», el resultado no representa a todo el lote.")
        intro.setWordWrap(True)

        # --- evaluación
        self.matriz = QTableWidget(len(MANUALES), len(AUTOMATICAS))
        self.matriz.setHorizontalHeaderLabels([f"auto: {texto_categoria(a)}" for a in AUTOMATICAS])
        self.matriz.setVerticalHeaderLabels([f"tú: {texto_categoria(m)}" for m in MANUALES])
        self.matriz.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.matriz.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.matriz.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.matriz.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.matriz.setFixedHeight(self.matriz.horizontalHeader().sizeHint().height()
                                   + 3 * self.matriz.verticalHeader().defaultSectionSize() + 6)
        self.resumen = QLabel()
        self.resumen.setWordWrap(True)
        self.resumen.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        caja_eval = QGroupBox("Evaluación de la última depuración")
        ce = QVBoxLayout(caja_eval)
        ce.addWidget(self.matriz)
        ce.addWidget(self.resumen)

        # --- calibración
        self.boton_buscar = QPushButton("Buscar los parámetros que menos fallan")
        self.boton_buscar.setToolTip(tooltip(
            "Vuelve a decidir cada archivo revisado con muchas combinaciones de contraste "
            "mínimo, actividad vecina máxima y número de pulsos, usando los pulsos ya medidos (no relee el "
            "audio). Los parámetros de detección (umbral, banda, ventana) no se cambian."))
        self.boton_buscar.clicked.connect(self.buscar)
        self.barra = QProgressBar()
        self.barra.setVisible(False)
        explicacion = QLabel(
            f"Costo = murciélagos perdidos × {COSTO_PERDIDO:g} + falsos murciélagos × "
            f"{COSTO_FALSO:g} + archivos mandados a revisar × {COSTO_REVISAR:g}. "
            "En negritas, los parámetros actuales.")
        explicacion.setWordWrap(True)
        self.tabla = QTableWidget(0, 5)
        self.tabla.setHorizontalHeaderLabels(["Costo", "Perdidos", "Falsos", "A revisar",
                                              "Cambios respecto a los actuales"])
        for j, ayuda in ((1, "Archivos que marcaste murciélago y saldrían como ruido"),
                         (2, "Archivos que marcaste ruido y saldrían como murciélago"),
                         (3, "Archivos de referencia que saldrían como «revisar»")):
            self.tabla.horizontalHeaderItem(j).setToolTip(ayuda)
        self.tabla.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tabla.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tabla.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.tabla.verticalHeader().setVisible(False)
        cab = self.tabla.horizontalHeader()
        for j in range(4):
            cab.setSectionResizeMode(j, QHeaderView.ResizeMode.ResizeToContents)
        cab.setStretchLastSection(True)
        self.tabla.itemSelectionChanged.connect(self._actualizar_botones)
        self.tabla.itemDoubleClicked.connect(lambda _: self.usar())
        self.avisos = QLabel()
        self.avisos.setWordWrap(True)
        self.avisos.setStyleSheet("color: #b45309;")
        self.boton_usar = QPushButton("Usar la combinación elegida")
        self.boton_usar.setToolTip(tooltip(
            "Pone esos valores en el panel de parámetros. Para que cambien las "
            "clasificaciones hay que volver a depurar."))
        self.boton_usar.clicked.connect(self.usar)
        caja_cal = QGroupBox("Calibración")
        cc = QVBoxLayout(caja_cal)
        fila = QHBoxLayout()
        fila.addWidget(self.boton_buscar)
        fila.addWidget(self.barra, 1)
        cc.addLayout(fila)
        cc.addWidget(explicacion)
        cc.addWidget(self.tabla, 1)
        cc.addWidget(self.avisos)
        cc.addWidget(self.boton_usar, 0, Qt.AlignmentFlag.AlignRight)

        botones = QDialogButtonBox()
        botones.addButton("Cerrar", QDialogButtonBox.ButtonRole.RejectRole)
        botones.rejected.connect(self.close)

        capa = QVBoxLayout(self)
        capa.addWidget(intro)
        capa.addWidget(caja_eval)
        capa.addWidget(caja_cal, 1)
        capa.addWidget(botones)
        self.actualizar_evaluacion()
        self._actualizar_botones()

    # ------------------------------------------------------------------ evaluación

    def actualizar_evaluacion(self) -> None:
        """Lee la carpeta y muestra la matriz de confusión."""
        try:
            ev = evaluar_carpeta(self.salida)
        except ErrorEvaluacion as e:
            for i in range(len(MANUALES)):
                for j in range(len(AUTOMATICAS)):
                    self.matriz.setItem(i, j, _celda("", True))
            self.resumen.setText(str(e))
            self.boton_buscar.setEnabled(False)
            return
        for i, m in enumerate(MANUALES):
            for j, a in enumerate(AUTOMATICAS):
                n = ev.celda(m, a)
                acierto = (m == a)
                self.matriz.setItem(i, j, _celda(str(n), True, negrita=acierto and n > 0))
        self.resumen.setText(
            f"Revisados a mano: <b>{ev.revisados}</b> (de referencia, murciélago o ruido: "
            f"<b>{ev.referencias}</b>).<br>"
            f"Murciélagos reconocidos: <b>{porcentaje(ev.sensibilidad())}</b> · "
            f"ruido reconocido: <b>{porcentaje(ev.especificidad())}</b> · "
            f"murciélagos perdidos (→ ruido): <b>{ev.perdidos}</b> · "
            f"falsos murciélagos: <b>{ev.falsos}</b>")
        self.boton_buscar.setEnabled(ev.referencias > 0)

    # ------------------------------------------------------------------ calibración

    def buscar(self) -> None:
        if self._trabajador is not None:
            return
        self.boton_buscar.setEnabled(False)
        self.barra.setVisible(True)
        self.barra.setRange(0, 0)
        self.tabla.setRowCount(0)
        self.avisos.setText("")
        salida, base = self.salida, self.base
        self._trabajador = TrabajadorFuncion(
            lambda progreso, cancelado: calibrar(salida, base, progreso, cancelado),
            errores_esperados=(ErrorEvaluacion, OSError))
        self._trabajador.progreso.connect(self._al_progresar)
        self._trabajador.terminado.connect(self._al_terminar)
        self._trabajador.fallo.connect(self._al_fallar)
        self._hilo = lanzar(self._trabajador)

    def _al_progresar(self, hechos: int, total: int) -> None:
        self.barra.setRange(0, total)
        self.barra.setValue(hechos)

    def _fin_trabajo(self) -> None:
        self._trabajador = None
        self.barra.setVisible(False)
        self.boton_buscar.setEnabled(True)

    def _al_fallar(self, mensaje: str) -> None:
        self._fin_trabajo()
        self.avisos.setText(mensaje)

    def _al_terminar(self, cal: Calibracion) -> None:
        self._fin_trabajo()
        self.calibracion = cal
        mostradas = cal.combinaciones[:FILAS_MOSTRADAS]
        if cal.actual not in mostradas:
            mostradas.append(cal.actual)
        self._mostradas: list[Combinacion] = mostradas
        self.tabla.setRowCount(len(mostradas))
        for i, c in enumerate(mostradas):
            e = c.evaluacion
            valores = [f"{e.costo:.1f}", str(e.perdidos), str(e.falsos), str(e.a_revisar)]
            for j, v in enumerate(valores):
                self.tabla.setItem(i, j, _celda(v, True, negrita=c.actual))
            self.tabla.setItem(i, 4, _celda(c.descripcion(), negrita=c.actual))
        self.tabla.selectRow(0)
        self.avisos.setText("\n".join(f"⚠ {a}" for a in cal.avisos))
        self._actualizar_botones()

    def combinacion_elegida(self) -> Combinacion | None:
        filas = self.tabla.selectionModel().selectedRows()
        if not filas or self.calibracion is None:
            return None
        return self._mostradas[filas[0].row()]

    def _actualizar_botones(self) -> None:
        c = self.combinacion_elegida()
        self.boton_usar.setEnabled(c is not None and not c.actual)

    def usar(self) -> None:
        c = self.combinacion_elegida()
        if c is None or c.actual:
            return
        self.parametros_elegidos.emit({k: getattr(c.parametros, k) for k in PARAMETROS_CALIBRADOS})

    # ------------------------------------------------------------------ cierre

    def closeEvent(self, evento) -> None:  # noqa: N802
        if self._trabajador is not None:
            self._trabajador.cancelar()
        if self._hilo is not None:
            self._hilo.wait()
        super().closeEvent(evento)

    def done(self, r: int) -> None:
        if self._trabajador is not None:
            self._trabajador.cancelar()
        if self._hilo is not None:
            self._hilo.wait()
        super().done(r)
