"""Ventana para comparar el detector con tablas de selección de Raven Pro."""

from __future__ import annotations

from pathlib import Path
from typing import Callable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QAbstractItemView, QDialog, QDialogButtonBox, QFileDialog,
                               QFormLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
                               QProgressBar, QPushButton, QTableWidget, QTableWidgetItem,
                               QVBoxLayout, QWidget)

from ..core.config import Parametros
from ..core.raven import ComparacionRaven, ErrorRaven, comparar_carpeta
from .estilos import texto_categoria, tooltip
from .trabajador import TrabajadorFuncion, lanzar

COLUMNAS = ["Grabación", "Marcados", "Encontrados", "Perdidos", "Falsos", "Decisión"]
MAX_TIEMPOS = 30  # tiempos que se listan en el tooltip de perdidos/falsos


def _pct(x: float | None) -> str:
    return "—" if x is None else f"{x:.0%}"


class _Carpeta(QWidget):
    """Campo de texto con botón «Examinar…»."""

    def __init__(self, titulo: str, texto: str = "") -> None:
        super().__init__()
        self._titulo = titulo
        self.campo = QLineEdit(texto)
        boton = QPushButton("Examinar…")
        boton.clicked.connect(self._examinar)
        capa = QHBoxLayout(self)
        capa.setContentsMargins(0, 0, 0, 0)
        capa.addWidget(self.campo, 1)
        capa.addWidget(boton)

    def ruta(self) -> Path | None:
        t = self.campo.text().strip().strip('"')
        return Path(t) if t else None

    def _examinar(self) -> None:
        r = QFileDialog.getExistingDirectory(self, self._titulo, str(self.ruta() or ""))
        if r:
            self.campo.setText(str(Path(r)))


class DialogoRaven(QDialog):
    """Compara los pulsos válidos del detector (con los parámetros del panel)
    con los recuadros marcados en Raven."""

    def __init__(self, tablas: str, grabaciones: str,
                 parametros: Callable[[], Parametros], parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Comparar con tablas de Raven")
        self.resize(820, 640)
        self._parametros = parametros
        self._trabajador: TrabajadorFuncion | None = None
        self._hilo = None
        self.resultado: ComparacionRaven | None = None

        intro = QLabel(
            "En Raven Pro marca con un recuadro <b>todos</b> los pulsos de murciélago de "
            "algunas grabaciones y guarda cada tabla (<i>File → Save Selection Table</i>) en "
            "una carpeta. Aquí se vuelven a analizar esas grabaciones con los parámetros del "
            "panel y se cuenta cuántos recuadros encuentra el detector, cuántos pierde y "
            "cuántos pulsos marca fuera de los recuadros. Cambia los parámetros y vuelve a "
            "comparar para ver el efecto.")
        intro.setWordWrap(True)

        self.sel_tablas = _Carpeta("Carpeta con las tablas de Raven", tablas)
        self.sel_tablas.campo.setPlaceholderText("Carpeta con los .txt de Raven")
        self.sel_grabaciones = _Carpeta("Carpeta de grabaciones", grabaciones)
        self.sel_grabaciones.campo.setPlaceholderText("Donde están los WAV (incluye subcarpetas)")
        formulario = QFormLayout()
        formulario.addRow("Tablas:", self.sel_tablas)
        formulario.addRow("Grabaciones:", self.sel_grabaciones)

        self.boton = QPushButton("Comparar con los parámetros actuales")
        self.boton.clicked.connect(self.comparar)
        self.barra = QProgressBar()
        self.barra.setVisible(False)
        fila = QHBoxLayout()
        fila.addWidget(self.boton)
        fila.addWidget(self.barra, 1)

        self.resumen = QLabel()
        self.resumen.setWordWrap(True)
        self.resumen.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.tabla = QTableWidget(0, len(COLUMNAS))
        self.tabla.setHorizontalHeaderLabels(COLUMNAS)
        for j, ayuda in ((1, "Recuadros (pulsos) marcados en la tabla de Raven"),
                         (2, "Recuadros que coinciden con algún pulso válido del detector"),
                         (3, "Recuadros sin ningún pulso válido (pasa el ratón por la celda "
                             "para ver sus tiempos)"),
                         (4, "Pulsos válidos del detector fuera de todo recuadro (pasa el "
                             "ratón por la celda para ver sus tiempos)"),
                         (5, "Clasificación del archivo con los parámetros actuales")):
            self.tabla.horizontalHeaderItem(j).setToolTip(tooltip(ayuda))
        self.tabla.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tabla.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tabla.verticalHeader().setVisible(False)
        cab = self.tabla.horizontalHeader()
        cab.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for j in range(1, len(COLUMNAS)):
            cab.setSectionResizeMode(j, QHeaderView.ResizeMode.ResizeToContents)
        self.avisos = QLabel()
        self.avisos.setWordWrap(True)
        self.avisos.setStyleSheet("color: #b45309;")

        botones = QDialogButtonBox()
        botones.addButton("Cerrar", QDialogButtonBox.ButtonRole.RejectRole)
        botones.rejected.connect(self.close)

        capa = QVBoxLayout(self)
        capa.addWidget(intro)
        capa.addLayout(formulario)
        capa.addLayout(fila)
        capa.addWidget(self.resumen)
        capa.addWidget(self.tabla, 1)
        capa.addWidget(self.avisos)
        capa.addWidget(botones)

    # ------------------------------------------------------------------ comparación

    def comparar(self) -> None:
        if self._trabajador is not None:
            return
        tablas, grabaciones = self.sel_tablas.ruta(), self.sel_grabaciones.ruta()
        if tablas is None or grabaciones is None:
            self.avisos.setText("Elige la carpeta de tablas y la de grabaciones.")
            return
        p = self._parametros()
        problemas = p.validar()
        if problemas:
            self.avisos.setText("Parámetros no válidos: " + " ".join(problemas))
            return
        self.boton.setEnabled(False)
        self.barra.setVisible(True)
        self.barra.setRange(0, 0)
        self.avisos.setText("")
        self.resumen.setText("Analizando las grabaciones marcadas…")
        self._trabajador = TrabajadorFuncion(
            lambda progreso, cancelado: comparar_carpeta(tablas, grabaciones, p, progreso,
                                                         cancelado),
            errores_esperados=(ErrorRaven, OSError))
        self._trabajador.progreso.connect(self._al_progresar)
        self._trabajador.terminado.connect(self._al_terminar)
        self._trabajador.fallo.connect(self._al_fallar)
        self._hilo = lanzar(self._trabajador)

    def _al_progresar(self, hechos: int, total: int) -> None:
        self.barra.setRange(0, total)
        self.barra.setValue(hechos)

    def _fin(self) -> None:
        self._trabajador = None
        self.barra.setVisible(False)
        self.boton.setEnabled(True)

    def _al_fallar(self, mensaje: str) -> None:
        self._fin()
        self.resumen.setText("")
        self.avisos.setText(mensaje)

    def _al_terminar(self, c: ComparacionRaven) -> None:
        self._fin()
        self.resultado = c
        self.resumen.setText(
            f"Pulsos marcados: <b>{c.marcados}</b> · encontrados: <b>{c.encontrados}</b> "
            f"({_pct(c.sensibilidad())}) · perdidos: <b>{c.perdidos}</b> · pulsos "
            f"válidos fuera de los recuadros: <b>{c.falsos}</b><br>"
            f"De los pulsos válidos del detector, <b>{_pct(c.precision())}</b> caen en un "
            "recuadro.")
        self.tabla.setRowCount(len(c.archivos))
        for i, a in enumerate(c.archivos):
            celdas = [a.nombre, str(a.marcados)]
            if a.error:
                celdas += ["", "", "", a.error]
            else:
                celdas += [str(a.encontrados), str(a.perdidos), str(a.falsos),
                           texto_categoria(a.decision)]
            for j, texto in enumerate(celdas):
                item = QTableWidgetItem(texto)
                if 1 <= j <= 4:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignRight
                                          | Qt.AlignmentFlag.AlignVCenter)
                self.tabla.setItem(i, j, item)
            self.tabla.item(i, 0).setToolTip(str(a.wav or a.tabla))
            for j, tiempos, que in ((3, a.perdidos_s, "Recuadros perdidos"),
                                    (4, a.falsos_s, "Pulsos fuera de recuadros")):
                if tiempos:
                    lista = ", ".join(f"{t:.2f}" for t in tiempos[:MAX_TIEMPOS])
                    if len(tiempos) > MAX_TIEMPOS:
                        lista += ", …"
                    self.tabla.item(i, j).setToolTip(f"{que} (s): {lista}")
            if a.motivo:
                self.tabla.item(i, 5).setToolTip(tooltip(a.motivo))
        self.avisos.setText("\n".join(f"⚠ {x}" for x in c.avisos))

    # ------------------------------------------------------------------ cierre

    def _detener(self) -> None:
        if self._trabajador is not None:
            self._trabajador.cancelar()
        if self._hilo is not None:
            self._hilo.wait()

    def closeEvent(self, evento) -> None:  # noqa: N802
        self._detener()
        super().closeEvent(evento)

    def done(self, r: int) -> None:
        self._detener()
        super().done(r)
