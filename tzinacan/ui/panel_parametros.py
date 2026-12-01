"""Panel de parámetros de detección, generado a partir de ``Parametros``."""

from __future__ import annotations

from dataclasses import fields
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog, QFormLayout,
                               QHBoxLayout, QLabel, QMessageBox, QPushButton, QSpinBox,
                               QToolButton, QVBoxLayout, QWidget)

from ..core.config import Parametros
from .estilos import tooltip

# Campos que se editan en otro lugar de la ventana (opciones de salida)
_FUERA_DEL_PANEL = {"copiar_archivos", "espectrogramas"}


class _SinRuedaMixin:
    """Evita que la rueda del ratón cambie el valor al desplazar el panel:
    solo responde si el control tiene el foco."""

    def wheelEvent(self, evento):  # noqa: N802 (nombre de Qt)
        if self.hasFocus():
            super().wheelEvent(evento)
        else:
            evento.ignore()


class CampoDecimal(_SinRuedaMixin, QDoubleSpinBox):
    pass


class CampoEntero(_SinRuedaMixin, QSpinBox):
    pass


class ListaOpciones(_SinRuedaMixin, QComboBox):
    pass


class PanelParametros(QWidget):
    """Controles numéricos con tooltips, restauración de valores por defecto y
    guardar/cargar configuración en JSON."""

    cambiado = Signal()
    configuracion_cargada = Signal(object)  # Parametros leídos de un JSON

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._controles: dict[str, QWidget] = {}
        # opciones que no están en este panel, pero se guardan en el JSON
        self._extra = Parametros()

        basicos = QFormLayout()
        avanzados = QFormLayout()
        for f in fields(Parametros):
            if f.name in _FUERA_DEL_PANEL:
                continue
            control = self._crear_control(f)
            etiqueta = QLabel(f.metadata["etiqueta"])
            etiqueta.setToolTip(tooltip(f.metadata["ayuda"]))
            control.setToolTip(tooltip(f.metadata["ayuda"]))
            etiqueta.setBuddy(control)
            (avanzados if f.metadata["avanzado"] else basicos).addRow(etiqueta, control)
            self._controles[f.name] = control

        self._caja_avanzados = QWidget()
        self._caja_avanzados.setLayout(avanzados)
        self._caja_avanzados.setVisible(False)
        boton_avanzados = QToolButton(text="Parámetros avanzados", checkable=True)
        boton_avanzados.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        boton_avanzados.setArrowType(Qt.ArrowType.RightArrow)
        boton_avanzados.setAutoRaise(True)
        boton_avanzados.toggled.connect(self._mostrar_avanzados)
        self._boton_avanzados = boton_avanzados

        b_restaurar = QPushButton("Restaurar valores por defecto")
        b_restaurar.clicked.connect(self.restaurar)
        b_cargar = QPushButton("Cargar…")
        b_cargar.setToolTip("Carga parámetros desde un JSON (también configuracion_usada.json)")
        b_cargar.clicked.connect(self._cargar)
        b_guardar = QPushButton("Guardar…")
        b_guardar.setToolTip("Guarda estos parámetros en un JSON")
        b_guardar.clicked.connect(self._guardar)
        botones = QHBoxLayout()
        botones.addWidget(b_cargar)
        botones.addWidget(b_guardar)

        capa = QVBoxLayout(self)
        capa.setContentsMargins(0, 0, 0, 0)
        capa.addLayout(basicos)
        capa.addWidget(boton_avanzados)
        capa.addWidget(self._caja_avanzados)
        capa.addWidget(b_restaurar)
        capa.addLayout(botones)
        self.establecer(Parametros())

    # --- construcción -------------------------------------------------------

    def _crear_control(self, f) -> QWidget:
        """Crea el control adecuado al tipo del campo."""
        m = f.metadata
        if f.type == "float":
            c = CampoDecimal()
            paso = m["paso"] or 0.1
            c.setDecimals(2 if paso < 0.1 else 1)
            c.setRange(m["min"], m["max"])
            c.setSingleStep(paso)
            if m.get("especial"):
                c.setSpecialValueText(m["especial"])
            c.valueChanged.connect(self.cambiado)
        elif f.type == "int":
            c = CampoEntero()
            c.setRange(int(m["min"]), int(m["max"]))
            c.valueChanged.connect(self.cambiado)
        elif f.type == "bool":
            c = QCheckBox()
            c.toggled.connect(self.cambiado)
        else:
            raise TypeError(f"tipo de parámetro no soportado: {f.name}")
        c.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        return c

    def ancho_con_avanzados(self) -> int:
        """Ancho que necesita el panel con los parámetros avanzados visibles."""
        return max(self.sizeHint().width(), self._caja_avanzados.sizeHint().width())

    def _mostrar_avanzados(self, visible: bool) -> None:
        self._caja_avanzados.setVisible(visible)
        self._boton_avanzados.setArrowType(Qt.ArrowType.DownArrow if visible
                                           else Qt.ArrowType.RightArrow)

    # --- lectura y escritura ------------------------------------------------

    def parametros(self) -> Parametros:
        """Parámetros actuales (incluye las opciones de salida guardadas aparte)."""
        datos = self._extra.a_dict()
        for nombre, c in self._controles.items():
            if isinstance(c, QComboBox):
                datos[nombre] = c.currentData()
            elif isinstance(c, QCheckBox):
                datos[nombre] = c.isChecked()
            else:
                datos[nombre] = c.value()
        return Parametros.desde_dict(datos)

    def establecer(self, p: Parametros) -> None:
        """Muestra los parámetros ``p`` en los controles."""
        self._extra = Parametros.desde_dict(p.a_dict())  # copia: no modificar el objeto recibido
        for nombre, c in self._controles.items():
            valor = getattr(p, nombre)
            c.blockSignals(True)
            if isinstance(c, QComboBox):
                c.setCurrentIndex(max(0, c.findData(valor)))
            elif isinstance(c, QCheckBox):
                c.setChecked(bool(valor))
            else:
                c.setValue(valor)
            c.blockSignals(False)
        self.cambiado.emit()

    def restaurar(self) -> None:
        """Vuelve a los valores por defecto (conserva las opciones de salida)."""
        defecto = Parametros()
        defecto.copiar_archivos = self._extra.copiar_archivos
        defecto.espectrogramas = self._extra.espectrogramas
        self.establecer(defecto)

    def establecer_opciones_salida(self, copiar: bool, espectrogramas: str) -> None:
        """Actualiza las opciones de salida que se editan fuera del panel."""
        self._extra.copiar_archivos = copiar
        self._extra.espectrogramas = espectrogramas

    def _cargar(self) -> None:
        ruta, _ = QFileDialog.getOpenFileName(self, "Cargar configuración", "",
                                              "Configuración (*.json)")
        if not ruta:
            return
        try:
            p = Parametros.cargar_json(ruta)
        except (OSError, ValueError, TypeError) as e:
            QMessageBox.warning(self, "No se pudo cargar", f"No se pudo leer {Path(ruta).name}:\n{e}")
            return
        self.establecer(p)
        self.configuracion_cargada.emit(p)

    def _guardar(self) -> None:
        ruta, _ = QFileDialog.getSaveFileName(self, "Guardar configuración",
                                              "configuracion_tzinacan.json",
                                              "Configuración (*.json)")
        if ruta:
            try:
                self.parametros().guardar_json(ruta)
            except OSError as e:
                QMessageBox.warning(self, "No se pudo guardar", str(e))
