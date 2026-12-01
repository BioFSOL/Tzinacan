"""Ventana principal: selección de carpetas, parámetros, depuración y tabla de resultados."""

from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import QByteArray, QSettings, Qt, QUrl, Signal
from PySide6.QtGui import QAction, QDesktopServices, QGuiApplication, QKeySequence, QShortcut
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QFileDialog, QFormLayout,
                               QGroupBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
                               QMainWindow, QMessageBox, QProgressBar, QPushButton, QScrollArea,
                               QSplitter, QTableView, QVBoxLayout, QWidget)

from .. import __version__
from ..core.config import Parametros, migrar
from ..core.lote import (ARCHIVO_CONFIG, ARCHIVO_RESULTADOS, CATEGORIAS, ErrorLote, Resumen,
                         procesos_por_defecto)
from ..core.revision import Revision
from .dialogo_calibracion import DialogoCalibracion
from .dialogo_raven import DialogoRaven
from .estilos import OPCIONES_PNG, ajustar_columnas, texto_categoria, tooltip
from .modelo_resultados import (COLUMNAS, FILTROS_OTROS, ROL_FILA, FiltroResultados,
                                ModeloResultados)
from .panel_parametros import CampoEntero, ListaOpciones, PanelParametros
from .trabajador import Trabajador, lanzar
from .visor import Visor

TITULO = "Tzinacan"
SUBTITULO = "Depurador de grabaciones ultrasónicas de murciélagos"
DESLINDE = ("Raven Pro es software del K. Lisa Yang Center for Conservation Bioacoustics "
            "del Cornell Lab of Ornithology (Cornell University). Tzinacan no está afiliado "
            "ni respaldado por ellos; solo lee el formato de texto de sus tablas de "
            "selección. Los demás nombres de detectores y programas son marcas de sus "
            "respectivos dueños.")

# Opciones del filtro de decisión: texto -> categorías (None = todas)
FILTROS_DECISION = {
    "Todas": None,
    texto_categoria("murcielago"): {"murcielago"},
    texto_categoria("revisar"): {"revisar"},
    texto_categoria("ruido"): {"ruido"},
    texto_categoria("error"): {"error"},
    "Revisar y ruido": {"revisar", "ruido"},
}


class SelectorRuta(QWidget):
    """Campo de texto con botón «Examinar…» para una carpeta o un archivo."""

    cambiada = Signal(str)

    def __init__(self, titulo: str, carpeta: bool, filtro: str = "", opcional: bool = False) -> None:
        super().__init__()
        self._titulo, self._carpeta, self._filtro = titulo, carpeta, filtro
        self.campo = QLineEdit()
        self.campo.setClearButtonEnabled(opcional)
        self.campo.textChanged.connect(self.cambiada)
        boton = QPushButton("Examinar…")
        boton.clicked.connect(self._examinar)
        capa = QHBoxLayout(self)
        capa.setContentsMargins(0, 0, 0, 0)
        capa.addWidget(self.campo, 1)
        capa.addWidget(boton)

    def ruta(self) -> Path | None:
        texto = self.campo.text().strip().strip('"')
        return Path(texto) if texto else None

    def establecer(self, ruta: Path | str | None) -> None:
        self.campo.setText(str(ruta) if ruta else "")

    def _examinar(self) -> None:
        inicio = str(self.ruta() or "")
        if self._carpeta:
            ruta = QFileDialog.getExistingDirectory(self, self._titulo, inicio)
        else:
            ruta, _ = QFileDialog.getOpenFileName(self, self._titulo, inicio, self._filtro)
        if ruta:
            self.establecer(Path(ruta))


class VentanaPrincipal(QMainWindow):
    """Ventana principal de la aplicación."""

    archivo_seleccionado = Signal(object)  # dict de la fila elegida (o None)

    def __init__(self, ajustes: QSettings | None = None) -> None:
        super().__init__()
        self.setWindowTitle(f"{TITULO} · {SUBTITULO}")
        self.ajustes = ajustes or QSettings()
        self._trabajador: Trabajador | None = None
        self._hilo = None
        self._en_curso = False
        self._salida_resultados: Path | None = None  # carpeta de la tabla mostrada
        self.revision: Revision | None = None         # resultados abiertos para revisión
        self.ultimo_resumen: Resumen | None = None
        self.dialogo_calibracion: DialogoCalibracion | None = None
        self.dialogo_raven: DialogoRaven | None = None

        izquierda = self._construir_panel_izquierdo()
        derecha = self._construir_panel_derecho()
        self._construir_menu()
        self.divisor = QSplitter()
        self.divisor.addWidget(izquierda)
        self.divisor.addWidget(derecha)
        self.divisor.setStretchFactor(1, 1)
        self.divisor.setSizes([self._ancho_izquierdo, 1000])
        self.setCentralWidget(self.divisor)
        self._construir_atajos()
        self.etiqueta_revisados = QLabel()
        self.statusBar().addPermanentWidget(self.etiqueta_revisados)
        self.statusBar().showMessage("Elige la carpeta de grabaciones y la de salida.")
        self._cargar_ajustes()
        self._actualizar_estado()

    # ------------------------------------------------------------------ armado

    def _construir_menu(self) -> None:
        menu = self.menuBar().addMenu("&Archivo")
        abrir = QAction("&Abrir resultados existentes…", self, shortcut=QKeySequence.StandardKey.Open)
        abrir.triggered.connect(self.abrir_resultados)
        self.accion_carpeta = QAction("Abrir carpeta de &salida en el Explorador", self)
        self.accion_carpeta.triggered.connect(self.abrir_carpeta_salida)
        self.accion_exportar = QAction("&Exportar decisiones…", self)
        self.accion_exportar.setToolTip("Guarda la tabla con la columna decision_final")
        self.accion_exportar.triggered.connect(self.exportar_decisiones)
        salir = QAction("&Salir", self, shortcut=QKeySequence.StandardKey.Quit)
        salir.triggered.connect(self.close)
        menu.addActions([abrir, self.accion_carpeta, self.accion_exportar])
        menu.addSeparator()
        menu.addAction(salir)
        ver = self.menuBar().addMenu("&Ver")
        self.accion_panel = QAction("Panel de &configuración", self, checkable=True, checked=True,
                                    shortcut=QKeySequence("Ctrl+H"))
        self.accion_panel.toggled.connect(lambda v: self.divisor.widget(0).setVisible(v))
        ver.addAction(self.accion_panel)
        herramientas = self.menuBar().addMenu("&Herramientas")
        self.accion_calibrar = QAction("&Evaluar y calibrar…", self, shortcut=QKeySequence("Ctrl+E"))
        self.accion_calibrar.setToolTip("Compara tus decisiones manuales con las automáticas y "
                                        "busca los parámetros que menos fallan")
        self.accion_calibrar.triggered.connect(self.evaluar_y_calibrar)
        herramientas.addAction(self.accion_calibrar)
        self.accion_raven = QAction("Comparar con tablas de &Raven…", self,
                                    shortcut=QKeySequence("Ctrl+R"))
        self.accion_raven.setToolTip("Compara el detector con pulsos marcados a mano en Raven Pro")
        self.accion_raven.triggered.connect(self.comparar_con_raven)
        herramientas.addAction(self.accion_raven)
        ayuda = self.menuBar().addMenu("A&yuda")
        acerca = QAction("&Acerca de…", self)
        acerca.triggered.connect(self._acerca_de)
        ayuda.addAction(acerca)

    def _construir_panel_izquierdo(self) -> QWidget:
        # --- archivos
        self.sel_entrada = SelectorRuta("Carpeta de grabaciones", carpeta=True)
        self.sel_entrada.campo.setPlaceholderText("Carpeta con los .wav o .flac (incluye subcarpetas)")
        self.sel_salida = SelectorRuta("Carpeta de salida", carpeta=True)
        self.sel_salida.campo.setPlaceholderText("Donde se guardan tablas, copias y espectrogramas")
        self.sel_entrada.cambiada.connect(self._entrada_cambiada)
        for s in (self.sel_entrada, self.sel_salida):
            s.cambiada.connect(self._actualizar_estado)
        caja_archivos = QGroupBox("Archivos")
        f = QFormLayout(caja_archivos)
        f.addRow("Grabaciones:", self.sel_entrada)
        f.addRow("Salida:", self.sel_salida)
        nota = QLabel("Los archivos originales nunca se mueven ni se modifican.")
        nota.setWordWrap(True)
        nota.setStyleSheet("color: palette(placeholder-text);")
        f.addRow(nota)

        # --- parámetros
        self.panel = PanelParametros()
        self.panel.configuracion_cargada.connect(self._aplicar_opciones_salida)
        caja_param = QGroupBox("Parámetros de detección")
        QVBoxLayout(caja_param).addWidget(self.panel)

        # --- opciones de salida
        self.chk_copiar = QCheckBox("Copiar las grabaciones a carpetas por categoría")
        self.chk_copiar.setToolTip(tooltip(
            "Crea murcielago/, revisar/, ruido/ y error/ en la carpeta de salida con copias "
            "de los archivos, conservando las subcarpetas de origen."))
        self.combo_png = ListaOpciones()
        for valor, texto in OPCIONES_PNG.items():
            self.combo_png.addItem(texto, valor)
        self.combo_png.setToolTip(tooltip("Para qué categorías se guardan espectrogramas PNG "
                                          "en la carpeta espectrogramas/."))
        self.spin_procesos = CampoEntero()
        self.spin_procesos.setRange(1, 64)
        self.spin_procesos.setToolTip(tooltip(
            "Cuántos archivos se analizan a la vez. Por defecto, todos los núcleos menos uno."))
        caja_opciones = QGroupBox("Opciones de salida")
        fo = QFormLayout(caja_opciones)
        fo.addRow(self.chk_copiar)
        fo.addRow("Espectrogramas:", self.combo_png)
        fo.addRow("Núcleos a usar:", self.spin_procesos)

        # --- ejecución
        self.boton_depurar = QPushButton("Depurar")
        self.boton_depurar.setDefault(True)
        self.boton_depurar.setMinimumHeight(36)
        fuente = self.boton_depurar.font()
        fuente.setBold(True)
        self.boton_depurar.setFont(fuente)
        self.boton_depurar.clicked.connect(self.depurar)
        self.boton_cancelar = QPushButton("Cancelar")
        self.boton_cancelar.setMinimumHeight(36)
        self.boton_cancelar.clicked.connect(self.cancelar)
        botones = QHBoxLayout()
        botones.addWidget(self.boton_depurar, 2)
        botones.addWidget(self.boton_cancelar, 1)
        self.barra = QProgressBar()
        self.barra.setFormat("")  # «X de N» aparece al depurar
        self.barra.setValue(0)
        self.etiqueta_avance = QLabel("")
        self.etiqueta_avance.setWordWrap(True)
        self.etiqueta_avance.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)

        contenido = QWidget()
        capa = QVBoxLayout(contenido)
        for w in (caja_archivos, caja_param, caja_opciones):
            capa.addWidget(w)
        capa.addLayout(botones)
        capa.addWidget(self.barra)
        capa.addWidget(self.etiqueta_avance)
        capa.addStretch(1)
        self._controles_bloqueables = [caja_archivos, caja_param, caja_opciones]

        desplazable = QScrollArea()
        desplazable.setWidgetResizable(True)
        desplazable.setWidget(contenido)
        desplazable.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        # ancho suficiente para el contenido más la barra de desplazamiento vertical
        # (los parámetros avanzados están ocultos al inicio: también se cuentan)
        ancho_contenido = max(contenido.sizeHint().width(),
                              self.panel.ancho_con_avanzados() + 40)
        ancho = ancho_contenido + desplazable.verticalScrollBar().sizeHint().width() + 8
        desplazable.setMinimumWidth(ancho)
        self._ancho_izquierdo = ancho
        return desplazable

    def _construir_panel_derecho(self) -> QWidget:
        self.modelo = ModeloResultados(self)
        self.filtro = FiltroResultados(self)
        self.filtro.setSourceModel(self.modelo)

        self.combo_decision = QComboBox()
        self.combo_decision.addItems(list(FILTROS_DECISION))
        self.combo_decision.currentTextChanged.connect(
            lambda t: self.filtro.filtrar_categorias(FILTROS_DECISION[t]))
        self.combo_otros = QComboBox()
        for valor, texto in FILTROS_OTROS.items():
            self.combo_otros.addItem(texto, valor)
        self.combo_otros.currentIndexChanged.connect(
            lambda _: self.filtro.filtrar_otros(self.combo_otros.currentData()))
        self.campo_buscar = QLineEdit()
        self.campo_buscar.setPlaceholderText("Buscar archivo o carpeta…")
        self.campo_buscar.setClearButtonEnabled(True)
        self.campo_buscar.textChanged.connect(self.filtro.filtrar_texto)
        self.etiqueta_conteo = QLabel()
        for senal in (self.filtro.rowsInserted, self.filtro.rowsRemoved, self.filtro.modelReset,
                      self.filtro.layoutChanged):
            senal.connect(self._actualizar_conteo)

        filtros = QHBoxLayout()
        filtros.addWidget(QLabel("Decisión:"))
        filtros.addWidget(self.combo_decision)
        filtros.addWidget(self.combo_otros)
        filtros.addWidget(self.campo_buscar, 1)
        filtros.addWidget(self.etiqueta_conteo)

        self.tabla = QTableView()
        self.tabla.setModel(self.filtro)
        self.tabla.setSortingEnabled(True)
        self.tabla.sortByColumn(-1, Qt.SortOrder.AscendingOrder)
        self.tabla.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tabla.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.tabla.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tabla.verticalHeader().setVisible(False)
        self.tabla.verticalHeader().setDefaultSectionSize(24)
        cab = self.tabla.horizontalHeader()
        cab.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        cab.setStretchLastSection(True)
        cab.setMinimumSectionSize(36)
        ajustar_columnas(self.tabla)  # (sin filas: el ancho de los encabezados)
        self.tabla.selectionModel().currentRowChanged.connect(self._fila_elegida)

        # visor interactivo y revisión manual
        self.visor = Visor()
        self.visor.decision_pedida.connect(self.aplicar_decision)

        arriba = QWidget()
        ca = QVBoxLayout(arriba)
        ca.setContentsMargins(0, 0, 0, 0)
        ca.addLayout(filtros)
        ca.addWidget(self.tabla, 1)
        self.divisor_derecho = QSplitter(Qt.Orientation.Vertical)
        self.divisor_derecho.addWidget(arriba)
        self.divisor_derecho.addWidget(self.visor)
        self.divisor_derecho.setStretchFactor(1, 2)
        self.divisor_derecho.setSizes([300, 600])
        self._actualizar_conteo()
        # márgenes como los del panel izquierdo, para que se distinga dónde termina
        contenedor = QWidget()
        capa = QVBoxLayout(contenedor)
        margen = self.style().pixelMetric(self.style().PixelMetric.PM_LayoutRightMargin)
        capa.setContentsMargins(4, 4, max(margen, 9) + 3, 4)
        capa.addWidget(self.divisor_derecho)
        return contenedor

    # ------------------------------------------------------------------ estado

    def _ejecutando(self) -> bool:
        """True mientras el trabajador no haya entregado su resultado."""
        return self._en_curso

    def _actualizar_estado(self) -> None:
        corriendo = self._ejecutando()
        listo = self.sel_entrada.ruta() is not None and self.sel_salida.ruta() is not None
        self.boton_depurar.setEnabled(listo and not corriendo)
        self.boton_cancelar.setEnabled(corriendo and not (self._trabajador and
                                                          self._trabajador.cancelando))
        for w in self._controles_bloqueables:
            w.setEnabled(not corriendo)
        self.accion_carpeta.setEnabled(self.sel_salida.ruta() is not None)
        if hasattr(self, "accion_exportar"):
            self.accion_exportar.setEnabled(self.revision is not None and not corriendo)
            self.accion_calibrar.setEnabled(self.revision is not None and not corriendo)

    def _actualizar_conteo(self, *_) -> None:
        self.etiqueta_conteo.setText(f"{self.filtro.rowCount()} de {self.modelo.rowCount()} archivos")

    def _entrada_cambiada(self, _texto: str) -> None:
        """Sugiere la carpeta de salida al elegir la carpeta de grabaciones."""
        entrada = self.sel_entrada.ruta()
        if entrada is None or not entrada.is_dir():
            return
        if self.sel_salida.ruta() is None:
            self.sel_salida.establecer(entrada.parent / f"{entrada.name}_depuracion")

    def _aplicar_opciones_salida(self, p: Parametros) -> None:
        self.chk_copiar.setChecked(p.copiar_archivos)
        self.combo_png.setCurrentIndex(max(0, self.combo_png.findData(p.espectrogramas)))

    def parametros(self) -> Parametros:
        """Parámetros actuales del panel más las opciones de salida."""
        self.panel.establecer_opciones_salida(self.chk_copiar.isChecked(),
                                              self.combo_png.currentData())
        return self.panel.parametros()

    # ------------------------------------------------------------------ depuración

    def depurar(self) -> None:
        """Valida los datos y lanza la depuración en segundo plano."""
        if self._ejecutando():
            return
        entrada, salida = self.sel_entrada.ruta(), self.sel_salida.ruta()
        p = self.parametros()
        problemas = p.validar()
        if entrada is None or not entrada.is_dir():
            problemas.insert(0, "La carpeta de grabaciones no existe.")
        if problemas:
            QMessageBox.warning(self, "Revisa los datos", "\n".join(problemas))
            return
        self._guardar_ajustes()
        if self._hilo is not None:
            self._hilo.wait()  # el hilo de la corrida anterior puede estar cerrándose

        self.visor.limpiar("Depurando…")
        self.revision = None
        self._actualizar_revisados()
        self.modelo.establecer_filas([])
        self._salida_resultados = salida
        self.barra.setFormat("%v de %m")
        self.barra.setRange(0, 0)  # indeterminada mientras se buscan archivos
        self.etiqueta_avance.setText("Buscando archivos…")
        self.statusBar().showMessage("Depurando…")
        self._trabajador = Trabajador(entrada, salida, p, self.spin_procesos.value())
        self._trabajador.progreso.connect(self._al_progresar)
        self._trabajador.terminado.connect(self._al_terminar)
        self._trabajador.fallo.connect(self._al_fallar)
        self._en_curso = True
        self._hilo = lanzar(self._trabajador)
        self._actualizar_estado()

    def cancelar(self) -> None:
        if self._trabajador is not None and self._ejecutando():
            self._trabajador.cancelar()
            self.etiqueta_avance.setText("Cancelando: se terminan los archivos en curso…")
            self._actualizar_estado()

    def _al_progresar(self, hechos: int, total: int, fila: dict) -> None:
        if self.barra.maximum() != total:
            self.barra.setRange(0, total)
        self.barra.setValue(hechos)
        self.etiqueta_avance.setText(
            f"Archivo {hechos} de {total}: {fila['ruta_relativa']} → "
            f"{texto_categoria(fila['decision'])}")
        self.modelo.agregar_o_actualizar(fila)
        if hechos in (1, 25):  # ajuste provisional mientras se llena la tabla
            ajustar_columnas(self.tabla)

    def _al_terminar(self, resumen: Resumen) -> None:
        self._en_curso = False
        self._actualizar_estado()
        self.ultimo_resumen = resumen
        self.barra.setRange(0, max(1, resumen.total))
        self.barra.setValue(resumen.procesados)
        self.cargar_tabla(resumen.salida)
        estado = "Depuración cancelada" if resumen.cancelado else "Depuración terminada"
        self.etiqueta_avance.setText(f"{estado}: {resumen.procesados} de {resumen.total} "
                                     f"archivos en {resumen.segundos:.0f} s.")
        self.statusBar().showMessage(estado, 10000)
        self._mostrar_resumen(resumen)

    def _al_fallar(self, mensaje: str) -> None:
        self._en_curso = False
        self._actualizar_estado()
        self.barra.setRange(0, 1)
        self.barra.setValue(0)
        self.etiqueta_avance.setText("No se pudo completar la depuración.")
        self.statusBar().showMessage("Error", 10000)
        caja = QMessageBox(QMessageBox.Icon.Critical, "Error", mensaje, parent=self)
        caja.open()
        self.ultimo_mensaje = caja

    def _mostrar_resumen(self, r: Resumen) -> None:
        """Resumen con conteos por categoría (ventana no bloqueante)."""
        filas = "".join(
            f"<tr><td>{texto_categoria(c)}</td><td align='right'><b>{r.conteos.get(c, 0)}</b></td></tr>"
            for c in CATEGORIAS)
        avisos = "".join(f"<li>{a}</li>" for a in r.avisos)
        html = (f"<p>{'Se canceló la depuración. ' if r.cancelado else ''}"
                f"Archivos procesados: <b>{r.procesados}</b> de {r.total} "
                f"({r.segundos:.0f} s).</p><table cellspacing='6'>{filas}</table>"
                "<p>Revisa en el visor los archivos «revisar» y una muestra de «ruido» "
                "(teclas 1, 2 y 3); tu decisión queda en la columna «Revisión».</p>"
                + (f"<p>Avisos:</p><ul>{avisos}</ul>" if avisos else ""))
        caja = QMessageBox(QMessageBox.Icon.Information, "Resumen de la depuración", html,
                           parent=self)
        caja.setTextFormat(Qt.TextFormat.RichText)
        abrir = caja.addButton("Abrir carpeta de salida", QMessageBox.ButtonRole.ActionRole)
        abrir.clicked.connect(self.abrir_carpeta_salida)
        caja.addButton(QMessageBox.StandardButton.Ok)
        caja.open()
        self.ultimo_mensaje = caja

    # ------------------------------------------------------------------ resultados

    def cargar_tabla(self, salida: Path) -> None:
        """Muestra los resultados guardados en una carpeta de salida y los deja
        listos para la revisión manual."""
        self._salida_resultados = Path(salida)
        self.visor.limpiar()
        try:
            self.revision = Revision.abrir(salida)
        except ErrorLote as e:
            self.revision = None
            self.modelo.establecer_filas([])
            QMessageBox.warning(self, "No se pudieron abrir los resultados", str(e))
            return
        # el modelo comparte los mismos diccionarios que la revisión
        self.modelo.establecer_filas(self.revision.filas)
        ajustar_columnas(self.tabla)
        self._actualizar_revisados()
        self._actualizar_estado()

    def abrir_resultados(self, carpeta: Path | None = None) -> None:
        """Reabre una carpeta de salida existente (tabla, parámetros y carpetas)."""
        if self._ejecutando():
            return
        if carpeta is None:
            elegida = QFileDialog.getExistingDirectory(self, "Abrir carpeta de resultados",
                                                       str(self.sel_salida.ruta() or ""))
            if not elegida:
                return
            carpeta = Path(elegida)
        if not (carpeta / ARCHIVO_RESULTADOS).is_file():
            QMessageBox.warning(self, "Sin resultados",
                                f"La carpeta no contiene {ARCHIVO_RESULTADOS}:\n{carpeta}")
            return
        cfg_ruta = carpeta / ARCHIVO_CONFIG
        if cfg_ruta.is_file():
            try:
                cfg = json.loads(cfg_ruta.read_text(encoding="utf-8"))
                p = Parametros.cargar_json(cfg_ruta)
                self.panel.establecer(p)
                self._aplicar_opciones_salida(p)
                self.sel_entrada.establecer(cfg.get("carpeta_grabaciones"))
            except (OSError, ValueError, TypeError):
                pass
        self.sel_salida.establecer(carpeta)
        self.cargar_tabla(carpeta)
        self.statusBar().showMessage(f"Resultados abiertos: {carpeta}", 10000)

    def abrir_carpeta_salida(self) -> None:
        salida = self._salida_resultados or self.sel_salida.ruta()
        if salida is not None and salida.is_dir():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(salida)))

    def _fila_elegida(self, actual, _anterior) -> None:
        fila = actual.data(ROL_FILA) if actual.isValid() else None
        self.archivo_seleccionado.emit(fila)
        if fila is None:
            self.visor.limpiar()
        elif self.revision is None:
            self.visor.limpiar("El visor y la revisión estarán disponibles al terminar la "
                               "depuración.")
        else:
            rel = fila["ruta_relativa"]
            p = self.panel.parametros()
            self.visor.mostrar(fila, self.revision.ruta_audio(rel), self.revision.eventos(rel),
                               (p.f_min_khz, p.f_max_khz), expansion=self.revision.expansion)

    # ------------------------------------------------------------------ revisión manual

    def _construir_atajos(self) -> None:
        """Teclas 1/2/3/0 para decidir, espacio para reproducir, Inicio para ver todo.
        (En campos de texto o numéricos las teclas escriben normalmente.)"""
        for tecla, valor in (("1", "murcielago"), ("2", "ruido"), ("3", "revisar"), ("0", "")):
            QShortcut(QKeySequence(tecla), self, activated=lambda v=valor: self.aplicar_decision(v))
        QShortcut(QKeySequence(Qt.Key.Key_Space), self, activated=self.visor.alternar_reproduccion)
        QShortcut(QKeySequence(Qt.Key.Key_Home), self, activated=self.visor.ver_todo)

    def _fila_actual(self):
        """Índice (en el filtro) del archivo seleccionado, o None."""
        indice = self.tabla.selectionModel().currentIndex()
        return indice if indice.isValid() else None

    def aplicar_decision(self, decision: str) -> None:
        """Guarda la decisión manual del archivo seleccionado y, si se pidió,
        avanza al siguiente de la tabla (con el filtro y orden actuales)."""
        if self.revision is None or self._ejecutando():
            return
        actual = self._fila_actual()
        if actual is None:
            return
        fila = actual.data(ROL_FILA)
        # el siguiente se busca antes: al cambiar la decisión la fila puede salir del filtro
        siguiente = None
        if actual.row() + 1 < self.filtro.rowCount():
            siguiente = self.filtro.index(actual.row() + 1, 0).data(ROL_FILA)["ruta_relativa"]
        try:
            fila = self.revision.establecer_decision(fila["ruta_relativa"], decision)
        except (ErrorLote, OSError) as e:
            QMessageBox.warning(self, "No se guardó la decisión", str(e))
            return
        self.modelo.agregar_o_actualizar(fila)
        self.visor.actualizar_fila(fila)
        self._actualizar_revisados()
        texto = texto_categoria(decision) if decision else "sin decisión manual"
        self.statusBar().showMessage(f"{fila['ruta_relativa']}: {texto}", 4000)
        if self.visor.chk_avanzar.isChecked() and siguiente is not None:
            self.seleccionar(siguiente)

    def seleccionar(self, ruta_relativa: str) -> bool:
        """Selecciona un archivo en la tabla (si es visible con el filtro actual)."""
        fila_origen = self.modelo.fila_de(ruta_relativa)
        if fila_origen is None:
            return False
        indice = self.filtro.mapFromSource(self.modelo.index(fila_origen, 0))
        if not indice.isValid():
            return False
        self.tabla.selectRow(indice.row())
        self.tabla.scrollTo(indice)
        return True

    def _actualizar_revisados(self) -> None:
        if self.revision is None:
            self.etiqueta_revisados.setText("")
            return
        c = self.revision.conteos()
        self.etiqueta_revisados.setText(f"Revisados a mano: {c['revisados']} de "
                                        f"{len(self.revision.filas)}")

    def exportar_decisiones(self) -> None:
        if self.revision is None:
            return
        destino, _ = QFileDialog.getSaveFileName(
            self, "Exportar decisiones", str(self.revision.salida / "decisiones_revisadas.csv"),
            "Tabla CSV (*.csv)")
        if not destino:
            return
        try:
            self.revision.exportar(destino)
        except OSError as e:
            QMessageBox.warning(self, "No se pudo exportar", str(e))
            return
        self.statusBar().showMessage(f"Decisiones exportadas a {destino}", 8000)

    # ------------------------------------------------------------------ calibración

    def evaluar_y_calibrar(self) -> None:
        """Abre la ventana de evaluación y calibración de los resultados mostrados."""
        if self.revision is None or self._ejecutando():
            return
        # la calibración parte de los parámetros con que se generó esa carpeta
        cfg = self.revision.salida / ARCHIVO_CONFIG
        try:
            base = Parametros.cargar_json(cfg) if cfg.is_file() else self.parametros()
        except (OSError, ValueError, TypeError):
            base = self.parametros()
        if getattr(self, "dialogo_calibracion", None) is not None:
            self.dialogo_calibracion.close()
        self.dialogo_calibracion = DialogoCalibracion(self.revision.salida, base, self)
        self.dialogo_calibracion.parametros_elegidos.connect(self._usar_calibracion)
        self.dialogo_calibracion.show()

    def _usar_calibracion(self, valores: dict) -> None:
        datos = self.parametros().a_dict()
        datos.update(valores)
        p = Parametros.desde_dict(datos)
        self.panel.establecer(p)
        cambios = ", ".join(f"{k} = {v:g}" for k, v in valores.items())
        self.statusBar().showMessage(f"Parámetros aplicados ({cambios}). Vuelve a depurar para "
                                     "actualizar las clasificaciones.", 15000)
        caja = QMessageBox(QMessageBox.Icon.Information, "Parámetros aplicados",
                           f"Se pusieron en el panel: {cambios}.\n\nPara que cambien las "
                           "clasificaciones, vuelve a depurar (las decisiones manuales se "
                           "conservan).", parent=self.dialogo_calibracion)
        caja.open()
        self.ultimo_mensaje = caja

    # ------------------------------------------------------------------ Raven

    def comparar_con_raven(self) -> None:
        """Abre la ventana de comparación con tablas de Raven (usa los
        parámetros que haya en el panel cada vez que se compara)."""
        if self.dialogo_raven is not None:
            self.dialogo_raven.raise_()
            self.dialogo_raven.activateWindow()
            return
        self.dialogo_raven = DialogoRaven(
            str(self.ajustes.value("tablas_raven", "") or ""),
            str(self.sel_entrada.ruta() or ""), self.parametros, self)
        self.dialogo_raven.finished.connect(self._raven_cerrado)
        self.dialogo_raven.show()

    def _raven_cerrado(self, *_) -> None:
        if self.dialogo_raven is not None:
            ruta = self.dialogo_raven.sel_tablas.ruta()
            if ruta is not None:
                self.ajustes.setValue("tablas_raven", str(ruta))
            self.dialogo_raven.deleteLater()
        self.dialogo_raven = None

    # ------------------------------------------------------------------ ajustes

    def _cargar_ajustes(self) -> None:
        a = self.ajustes
        self.sel_entrada.establecer(a.value("entrada", ""))
        self.sel_salida.establecer(a.value("salida", ""))
        try:
            datos = json.loads(a.value("parametros", "{}"))
            p = Parametros.desde_dict(migrar(datos))  # ajustes de versiones anteriores
        except (ValueError, TypeError, AttributeError):
            p = Parametros()
        self.panel.establecer(p)
        self._aplicar_opciones_salida(p)
        self.spin_procesos.setValue(int(a.value("procesos", procesos_por_defecto())))
        renombrados = {"Azul a rojo (como Raven)": "Rainbow", "Gris (blanco = silencio)": "Gris",
                       "Tiempo (ventana corta)": "Tiempo"}  # nombres de versiones anteriores
        for clave, combo in self._combos_visor().items():
            texto = str(a.value(clave, "") or "")
            i = combo.findText(renombrados.get(texto, texto))
            if i >= 0:
                combo.setCurrentIndex(i)
        self.visor.chk_descartados.setChecked(
            str(a.value("visor/descartados", "false")).lower() == "true")
        geometria = a.value("geometria")
        if isinstance(geometria, QByteArray):
            self.restoreGeometry(geometria)
        else:
            self.resize(1400, 860)
        self._ajustar_a_pantalla()

    def _ajustar_a_pantalla(self) -> None:
        """Hace que la ventana quepa en la pantalla (laptops de 1366 × 768, escala
        de Windows al 125–150 %) y la trae de vuelta si quedó guardada en un
        monitor que ya no está conectado."""
        pantalla = self.screen() or QGuiApplication.primaryScreen()
        if pantalla is None:
            return
        disponible = pantalla.availableGeometry()
        ancho = min(self.width(), int(disponible.width() * 0.96))
        alto = min(self.height(), int(disponible.height() * 0.92))
        if (ancho, alto) != (self.width(), self.height()):
            self.resize(ancho, alto)
        if not disponible.intersects(self.frameGeometry()) or not disponible.contains(
                self.frameGeometry().topLeft()):
            marco = self.frameGeometry()
            marco.moveCenter(disponible.center())
            self.move(marco.topLeft())

    def _guardar_ajustes(self) -> None:
        a = self.ajustes
        a.setValue("entrada", str(self.sel_entrada.ruta() or ""))
        a.setValue("salida", str(self.sel_salida.ruta() or ""))
        a.setValue("parametros", json.dumps(self.parametros().a_dict()))
        a.setValue("procesos", self.spin_procesos.value())
        a.setValue("geometria", self.saveGeometry())
        for clave, combo in self._combos_visor().items():
            a.setValue(clave, combo.currentText())
        a.setValue("visor/descartados", self.visor.chk_descartados.isChecked())

    def _combos_visor(self) -> dict:
        """Opciones del visor que se recuerdan entre sesiones."""
        v = self.visor
        return {"visor/colores": v.combo_mapa, "visor/resolucion": v.combo_resolucion,
                "visor/suavizado": v.combo_suavizado, "visor/expansion": v.combo_factor}

    def closeEvent(self, evento) -> None:  # noqa: N802
        if self._ejecutando():
            r = QMessageBox.question(self, "Depuración en curso",
                                     "Hay una depuración en curso. ¿Cancelarla y salir?\n"
                                     "Se guardarán los resultados de los archivos ya procesados.")
            if r != QMessageBox.StandardButton.Yes:
                evento.ignore()
                return
            self.statusBar().showMessage("Cancelando…")
            self._trabajador.cancelar()
        if self._hilo is not None:
            self._hilo.wait()
        if self.dialogo_calibracion is not None:
            self.dialogo_calibracion.close()
        if self.dialogo_raven is not None:
            self.dialogo_raven.close()
        self._guardar_ajustes()
        super().closeEvent(evento)

    def _acerca_de(self) -> None:
        QMessageBox.about(
            self, f"Acerca de {TITULO}",
            f"<p><b>{TITULO}</b> {__version__}<br>{SUBTITULO}</p>"
            "<p><i>Tzinacan</i> significa «murciélago» en náhuatl.</p>"
            "<p>Filtro de apoyo para separar las grabaciones ultrasónicas con pulsos de "
            "murciélago de las de ruido, antes de la revisión manual en un software de "
            "análisis acústico. Funciona con grabaciones WAV o FLAC de cualquier detector "
            "(tiempo real o expansión temporal).</p>"
            "<p>No es un identificador de especies. Revisa siempre los archivos "
            "«revisar» y una muestra de «ruido».</p>"
            "<p>Software libre bajo la licencia MIT, sin garantía de ningún tipo.</p>"
            f"<p style='color:gray'>{DESLINDE}</p>")
