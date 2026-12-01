"""Visor de espectrograma interactivo, reproducción con expansión temporal y
botones de revisión manual."""

from __future__ import annotations

import atexit
import itertools
import math
import os
import shutil
import tempfile
from pathlib import Path

os.environ.setdefault("PYQTGRAPH_QT_LIB", "PySide6")

import numpy as np  # noqa: E402
import pyqtgraph as pg  # noqa: E402
from PySide6.QtCore import (QAbstractTableModel, QModelIndex, QObject,  # noqa: E402
                            QRunnable, Qt, QThreadPool, QTimer, QUrl, Signal)
from PySide6.QtGui import QColor  # noqa: E402
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox,  # noqa: E402
                               QDoubleSpinBox, QGridLayout, QHBoxLayout, QHeaderView, QLabel,
                               QPushButton, QScrollBar, QSizePolicy, QSplitter, QTableView,
                               QToolButton, QVBoxLayout, QWidget)

from ..core.deteccion import Espectrograma, Evento  # noqa: E402
from ..core.graficos import quitar_fondo  # noqa: E402
from ..core.revision import (FACTORES_EXPANSION, Cancelado, audio_expandido,  # noqa: E402
                             escribir_wav_simple, espectrograma_vista, fondo_vista)
from ..core.wav_guano import leer_audio  # noqa: E402
from .estilos import ajustar_columnas, texto_categoria, tooltip  # noqa: E402

pg.setConfigOptions(antialias=True, imageAxisOrder="col-major")

COLUMNAS_MAX = 4000    # tope de columnas del espectrograma (además, ~1.5 por píxel)
# múltiplo de la ventana corta (≈0.5 ms): más larga = más resolución en frecuencia
RESOLUCIONES = {
    "Tiempo": 1,
    "Equilibrada": 2,
    "Frecuencia": 4,
    "Frecuencia alta": 8,
    "Frecuencia muy alta": 16,
}
# relleno con ceros de la FFT (más puntos en frecuencia: imagen más suave)
SUAVIZADOS = {"Sin suavizar": 1, "Suavizado ×2": 2, "Suavizado ×4": 4}
def _reducida(nombre: str, posiciones: list[float]) -> pg.ColorMap:
    """Paleta de matplotlib con pocos selectores. Las originales traen 256 colores
    (un selector por color en la barra de contraste); con 8 bien ubicados (donde
    más se curva la paleta) el color difiere menos de un 4 % del original."""
    original = pg.colormap.get(nombre)
    return pg.ColorMap(posiciones, original.map(np.array(posiciones), mode="byte"))


MAPAS = {
    "Gris": pg.ColorMap([0, 0.5, 1], [(255, 255, 255), (128, 128, 128), (0, 0, 0)]),
    # azul oscuro → azul → cian → amarillo → rojo → rojo intenso (tipo «jet»)
    "Rainbow": pg.ColorMap(
        [0.0, 0.11, 0.36, 0.62, 0.87, 1.0],
        [(0, 0, 131), (0, 0, 255), (0, 255, 255), (255, 255, 0), (255, 0, 0), (128, 0, 0)]),
    "Inferno": _reducida("inferno", [0.0, 0.157, 0.251, 0.412, 0.572, 0.788, 0.883, 1.0]),
    "Viridis": _reducida("viridis", [0.0, 0.117, 0.228, 0.49, 0.6, 0.756, 0.941, 1.0]),
}
PASOS_BARRA = 10000  # resolución de las barras de desplazamiento
ROJO, AZUL = QColor(220, 30, 30), QColor(30, 144, 255)

# carpeta temporal para los WAV de reproducción (se borra al salir)
_CARPETA_AUDIO = Path(tempfile.mkdtemp(prefix="tzinacan_audio_"))
atexit.register(shutil.rmtree, _CARPETA_AUDIO, ignore_errors=True)
_CONTADOR = itertools.count()


def _contraste(e) -> float:
    """El mayor de los dos contrastes del detector «espectrograma» (NaN si no hay)."""
    valores = [v for v in (e.contraste_db, e.contraste_fm_db) if not math.isnan(v)]
    return max(valores) if valores else math.nan


# (encabezado, formato, ayuda) de cada columna de la tabla de eventos
COLUMNAS_EVENTOS = [
    ("", "{}", ""),
    ("t pico (s)", "{:.4f}", ""),
    ("Dur. (ms)", "{:.2f}", ""),
    ("SNR (dB)", "{:.1f}", "Exceso sobre el fondo de su frecuencia (dB)"),
    ("F. pico", "{:.1f}", "kHz"),
    ("F. mín", "{:.1f}", "kHz"),
    ("F. máx", "{:.1f}", "kHz"),
    ("Planitud", "{:.3f}", "Planitud espectral (0 = tono puro, 1 = ruido blanco)"),
    ("Fc", "{:.1f}", "Frecuencia característica (kHz): final del tramo más plano"),
    ("Ancho", "{:.1f}", "Ancho de banda (kHz) de las tramas fuertes"),
    ("Pend.", "{:.2f}", "Pendiente media del barrido (kHz/ms; positiva = descendente)"),
    ("Tipo", "{}", "FM, FM-QCF (barrido que termina casi plano) o CF/QCF (banda estrecha)"),
    ("Contr.", "{:.1f}", "Contraste (dB): cuánto sobresale del fondo y de las frecuencias vecinas "
                         "(en barridos FM, el mayor de los dos contrastes)"),
    ("Desc.", "{:.2f}", "Descenso de la frecuencia (kHz/ms) de la recta ajustada"),
    ("Vecina", "{:.2f}", "Actividad vecina: fracción del espectrograma activa a ±10 ms, fuera del "
                         "evento"),
    ("Válido", "{}", ""),
]


def _valores_evento(i: int, e) -> list:
    return [i + 1, e.t_pico_s, e.dur_ms, e.snr_db, e.f_pico_khz, e.f_min_khz, e.f_max_khz,
            e.planitud, e.fc_khz, e.ancho_banda_khz, e.pendiente_khz_ms, e.tipo, _contraste(e),
            e.descenso_khz_ms, e.actividad_vecina, "sí" if e.valido else "no"]


class _ModeloEventos(QAbstractTableModel):
    """Eventos de un archivo. Los textos se calculan al dibujar cada celda, así
    que abrir un archivo con miles de eventos es instantáneo."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.eventos: list = []

    def establecer(self, eventos: list) -> None:
        self.beginResetModel()
        self.eventos = list(eventos)
        self.endResetModel()

    def rowCount(self, padre=QModelIndex()) -> int:  # noqa: N802
        return 0 if padre.isValid() else len(self.eventos)

    def columnCount(self, padre=QModelIndex()) -> int:  # noqa: N802
        return 0 if padre.isValid() else len(COLUMNAS_EVENTOS)

    def headerData(self, seccion, orientacion, rol=Qt.ItemDataRole.DisplayRole):  # noqa: N802
        if orientacion != Qt.Orientation.Horizontal:
            return None
        if rol == Qt.ItemDataRole.DisplayRole:
            return COLUMNAS_EVENTOS[seccion][0]
        if rol == Qt.ItemDataRole.ToolTipRole:
            return COLUMNAS_EVENTOS[seccion][2] or None
        return None

    def data(self, indice, rol=Qt.ItemDataRole.DisplayRole):
        if not indice.isValid():
            return None
        i, j = indice.row(), indice.column()
        e = self.eventos[i]
        if rol == Qt.ItemDataRole.DisplayRole:
            v = _valores_evento(i, e)[j]
            if j == 0:
                return ("○ " if e.valido else "× ") + str(v)
            if isinstance(v, float) and math.isnan(v):
                return ""
            return COLUMNAS_EVENTOS[j][1].format(v)
        if rol == Qt.ItemDataRole.ForegroundRole and j == 0:
            return ROJO if e.valido else AZUL
        if rol == Qt.ItemDataRole.TextAlignmentRole and j not in (11, 15):
            return int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        return None


class _TablaEventos(QTableView):
    """Vista de la tabla de eventos."""

    def rowCount(self) -> int:  # noqa: N802 (como QTableWidget)
        return self.model().rowCount()

    def columnCount(self) -> int:  # noqa: N802
        return self.model().columnCount()

    def texto(self, fila: int, columna: int) -> str:
        return self.model().index(fila, columna).data() or ""

    def encabezado(self, columna: int) -> str:
        return self.model().headerData(columna, Qt.Orientation.Horizontal)


class _Senales(QObject):
    listo = Signal(int, object)  # id de la petición, Espectrograma o Exception


class _VistaConModificadores(pg.ViewBox):
    """ViewBox cuya rueda hace zoom en ambos ejes; con Ctrl solo en el tiempo
    y con Mayús solo en la frecuencia."""

    def wheelEvent(self, ev, axis=None):  # noqa: N802 (nombre de pyqtgraph)
        mods = ev.modifiers()
        if mods & Qt.KeyboardModifier.ControlModifier:
            axis = 0
        elif mods & Qt.KeyboardModifier.ShiftModifier:
            axis = 1
        super().wheelEvent(ev, axis=axis)


class _TareaEspectrograma(QRunnable):
    """Calcula el espectrograma en un hilo del grupo (la ventana no se congela)."""

    def __init__(self, ident: int, wav, t0: float, t1: float, multiplo: int, relleno: int,
                 banda: tuple[float, float], columnas: int, senales: _Senales, fondos: dict,
                 vigente) -> None:
        super().__init__()
        self.ident, self.wav, self.t0, self.t1 = ident, wav, t0, t1
        self.multiplo, self.relleno, self.banda, self.columnas = multiplo, relleno, banda, columnas
        self.senales, self.fondos, self.vigente = senales, fondos, vigente

    def run(self) -> None:
        if not self.vigente(self.ident):
            return  # el usuario ya pidió otra vista
        try:
            esp = espectrograma_vista(self.wav, self.t0, self.t1, self.columnas, self.multiplo,
                                      self.relleno, self.banda,
                                      cancelado=lambda: not self.vigente(self.ident))
            # fondo del archivo completo (se reutiliza entre zooms parecidos)
            clave = (self.multiplo, self.relleno, esp.salto, esp.grupo_fondo)
            if clave not in self.fondos:
                self.fondos[clave] = fondo_vista(self.wav, self.multiplo, esp.grupo_fondo,
                                                 relleno=self.relleno, salto=esp.salto)
        except Cancelado:
            return
        except Exception as e:  # se informa en la ventana
            esp = e
        self.senales.listo.emit(self.ident, esp)


class Visor(QWidget):
    """Espectrograma con zoom (rueda) y desplazamiento (arrastrar), eventos
    marcados, tabla de medidas, reproducción y botones de decisión."""

    decision_pedida = Signal(str)   # "murcielago", "ruido", "revisar" o "" (quitar)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._wav = None
        self._fondos: dict[tuple[int, int], np.ndarray] = {}
        self._fila: dict | None = None
        self._eventos: list[Evento] = []
        self._duracion = 0.0
        self._nyquist_khz = 1.0
        self._peticion = 0
        self._niveles_usuario = False
        self._calculando = False
        self._inicio_audio = 0.0
        self._factor_audio = 10
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(1)
        self._senales = _Senales()
        self._senales.listo.connect(self._espectrograma_listo)
        self._temporizador = QTimer(self, singleShot=True, interval=200)
        self._temporizador.timeout.connect(self._recalcular_vista)

        self._construir()
        self._reproductor = None  # se crea al reproducir por primera vez
        self.limpiar()

    # ------------------------------------------------------------------ armado

    def _construir(self) -> None:
        self.titulo = QLabel()
        self.titulo.setWordWrap(True)
        self.titulo.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)

        # --- gráfico
        self.grafico = pg.PlotWidget(viewBox=_VistaConModificadores())
        self.grafico.setBackground(None)
        self.grafico.setLabel("bottom", "Tiempo (s)")
        self.grafico.setLabel("left", "Frecuencia (kHz)")
        self.grafico.showGrid(x=False, y=True, alpha=0.15)
        self.vista = self.grafico.getViewBox()
        self.vista.setMouseMode(pg.ViewBox.PanMode)
        self.imagen = pg.ImageItem()
        self.grafico.addItem(self.imagen)
        self.lineas_banda = [pg.InfiniteLine(angle=0, movable=False,
                                             pen=pg.mkPen((0, 160, 0), width=1,
                                                          style=Qt.PenStyle.DashLine))
                             for _ in range(2)]
        for linea in self.lineas_banda:
            self.grafico.addItem(linea)
        self.puntos_validos = pg.ScatterPlotItem(symbol="o", size=14, brush=None,
                                                 pen=pg.mkPen(ROJO, width=2))
        self.puntos_descartados = pg.ScatterPlotItem(symbol="x", size=11, brush=AZUL,
                                                     pen=pg.mkPen(AZUL, width=1))
        self.puntos_descartados.setVisible(False)  # por defecto solo los pulsos válidos
        self.marco_evento = pg.PlotDataItem(pen=pg.mkPen((255, 140, 0), width=2))
        for item in (self.puntos_validos, self.puntos_descartados, self.marco_evento):
            self.grafico.addItem(item)
        self.region = pg.LinearRegionItem(orientation="vertical",
                                          brush=pg.mkBrush(255, 165, 0, 40))
        self.region.setZValue(10)
        self.region.setVisible(False)
        self.grafico.addItem(self.region)
        self.cabezal = pg.InfiniteLine(angle=90, movable=False, pen=pg.mkPen((255, 120, 0), width=2))
        self.cabezal.setVisible(False)
        self.grafico.addItem(self.cabezal)
        self.vista.sigXRangeChanged.connect(lambda *_: self._temporizador.start())
        self.vista.sigYRangeChanged.connect(lambda *_: self._temporizador.start())
        self.vista.sigRangeChanged.connect(lambda *_: self._actualizar_barras())

        # --- barras de desplazamiento y zoom por eje
        self.barra_tiempo = QScrollBar(Qt.Orientation.Horizontal)
        self.barra_tiempo.setToolTip("Desplazar en el tiempo")
        self.barra_tiempo.valueChanged.connect(lambda v: self._barra_movida(0, v))
        self.barra_frecuencia = QScrollBar(Qt.Orientation.Vertical)
        self.barra_frecuencia.setInvertedAppearance(True)  # arriba = frecuencias altas
        self.barra_frecuencia.setToolTip("Desplazar en la frecuencia")
        self.barra_frecuencia.valueChanged.connect(lambda v: self._barra_movida(1, v))

        def boton_zoom(texto: str, ayuda: str, eje: int, factor: float) -> QToolButton:
            b = QToolButton(text=texto)
            b.setToolTip(ayuda)
            b.setAutoRepeat(True)
            b.clicked.connect(lambda: self.zoom_eje(eje, factor))
            return b

        self.zoom_tiempo = [boton_zoom("−", "Alejar en el tiempo (Ctrl + rueda)", 0, 2.0),
                            boton_zoom("+", "Acercar en el tiempo (Ctrl + rueda)", 0, 0.5)]
        self.zoom_frecuencia = [boton_zoom("+", "Acercar en frecuencia (Mayús + rueda)", 1, 0.5),
                                boton_zoom("−", "Alejar en frecuencia (Mayús + rueda)", 1, 2.0)]

        self.histograma = pg.HistogramLUTWidget()
        self.histograma.setImageItem(self.imagen)
        self.histograma.setMaximumWidth(120)
        self.histograma.setToolTip(tooltip("Contraste: arrastra los bordes del área "
                                           "sombreada para cambiar los límites en dB."))
        self.histograma.item.sigLevelsChanged.connect(self._niveles_cambiados)

        # --- tabla de eventos
        self.modelo_eventos = _ModeloEventos(self)
        self.tabla = _TablaEventos()
        self.tabla.setModel(self.modelo_eventos)
        self.tabla.verticalHeader().setVisible(False)
        self.tabla.verticalHeader().setDefaultSectionSize(22)
        self.tabla.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tabla.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tabla.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        cab = self.tabla.horizontalHeader()
        cab.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        cab.setStretchLastSection(False)
        cab.setMinimumSectionSize(30)
        self._columnas_ajustadas = False  # se ajustan con el primer archivo (luego, a mano)
        self.tabla.selectionModel().selectionChanged.connect(lambda *_: self._evento_elegido())
        self.etiqueta_eventos = QLabel()

        caja_eventos = QWidget()
        ce = QVBoxLayout(caja_eventos)
        ce.setContentsMargins(0, 0, 0, 0)
        ce.addWidget(self.etiqueta_eventos)
        ce.addWidget(self.tabla, 1)

        grafico_y_hist = QWidget()
        gh = QGridLayout(grafico_y_hist)
        gh.setContentsMargins(0, 0, 0, 0)
        gh.setSpacing(2)
        columna_f = QVBoxLayout()
        columna_f.setSpacing(2)
        columna_f.addWidget(self.zoom_frecuencia[0])
        columna_f.addWidget(self.barra_frecuencia, 1)
        columna_f.addWidget(self.zoom_frecuencia[1])
        fila_t = QHBoxLayout()
        fila_t.setSpacing(2)
        fila_t.addWidget(self.zoom_tiempo[0])
        fila_t.addWidget(self.barra_tiempo, 1)
        fila_t.addWidget(self.zoom_tiempo[1])
        gh.addWidget(self.grafico, 0, 0)
        gh.addLayout(columna_f, 0, 1)
        gh.addWidget(self.histograma, 0, 2)
        gh.addLayout(fila_t, 1, 0)
        gh.setColumnStretch(0, 1)
        gh.setRowStretch(0, 1)
        divisor = QSplitter()
        divisor.addWidget(grafico_y_hist)
        divisor.addWidget(caja_eventos)
        divisor.setStretchFactor(0, 3)
        divisor.setSizes([900, 380])

        # --- controles de vista
        self.boton_todo = QPushButton("Ver todo")
        self.boton_todo.setToolTip("Muestra el archivo completo (tecla Inicio)")
        self.boton_todo.clicked.connect(self.ver_todo)
        self.combo_resolucion = QComboBox()
        self.combo_resolucion.addItems(list(RESOLUCIONES))
        self.combo_resolucion.setCurrentText("Equilibrada")
        self.combo_resolucion.setToolTip(tooltip(
            "Duración de la ventana de la FFT. Corta = mejor resolución en tiempo; larga = "
            "mejor en frecuencia (cada paso la duplica: la resolución en frecuencia se duplica "
            "y la de tiempo se reduce a la mitad). «Frecuencia muy alta» separa frecuencias "
            "a ~0.1 kHz, pero emborrona los barridos FM rápidos. Abajo a la derecha se "
            "muestran la ventana y los kHz por fila."))
        self.combo_resolucion.currentIndexChanged.connect(lambda _: self._recalcular_vista())
        self.combo_suavizado = QComboBox()
        self.combo_suavizado.addItems(list(SUAVIZADOS))
        self.combo_suavizado.setToolTip(tooltip(
            "Relleno con ceros de la FFT: dibuja el espectro con 2 o 4 veces más puntos en "
            "frecuencia. La imagen se ve más fina y los picos mejor ubicados, pero no separa "
            "dos frecuencias más cercanas que la resolución de la ventana. Es más lento."))
        self.combo_suavizado.currentIndexChanged.connect(lambda _: self._recalcular_vista())
        self.etiqueta_resolucion = QLabel()
        self.etiqueta_resolucion.setStyleSheet("color: palette(placeholder-text);")
        self.etiqueta_resolucion.setSizePolicy(QSizePolicy.Policy.Ignored,
                                               QSizePolicy.Policy.Preferred)
        self.etiqueta_resolucion.setMinimumWidth(80)
        self.chk_fondo = QCheckBox("Quitar fondo")
        self.chk_fondo.setChecked(True)
        self.chk_fondo.setToolTip(tooltip("Resta a cada frecuencia su nivel típico: las bandas de "
                                          "ruido constante (insectos, electrónica) desaparecen."))
        self.chk_fondo.toggled.connect(lambda _: self._recalcular_vista(auto_contraste=True))
        self.combo_mapa = QComboBox()
        self.combo_mapa.addItems(list(MAPAS))
        self.combo_mapa.currentTextChanged.connect(self._aplicar_mapa)
        self.boton_contraste = QPushButton("Contraste automático")
        self.boton_contraste.setToolTip(tooltip(
            "El contraste se ajusta solo cada vez que cambias de archivo o haces zoom (el "
            "rango de colores va del fondo al pulso más fuerte visible). Si lo cambias a "
            "mano arrastrando la barra de colores de la derecha, se conserva al moverte; "
            "este botón vuelve al ajuste automático (solo se activa en ese caso)."))
        self.boton_contraste.clicked.connect(self.contraste_automatico)
        self.chk_descartados = QCheckBox("Mostrar descartados")
        self.chk_descartados.setToolTip(tooltip(
            "Marca también los eventos que no cumplen los criterios de pulso (× azul). Por "
            "defecto solo se marcan los pulsos válidos (○ rojo)."))
        self.chk_descartados.toggled.connect(self.puntos_descartados_visibles)

        vista = QHBoxLayout()
        vista.addWidget(self.boton_todo)
        vista.addWidget(QLabel("Resolución:"))
        vista.addWidget(self.combo_resolucion)
        vista.addWidget(self.combo_suavizado)
        vista.addWidget(self.chk_fondo)
        vista.addWidget(QLabel("Colores:"))
        vista.addWidget(self.combo_mapa)
        vista.addWidget(self.boton_contraste)
        vista.addWidget(self.chk_descartados)
        vista.addWidget(self.etiqueta_resolucion, 1)

        # --- reproducción
        self.combo_factor = QComboBox()
        for f in FACTORES_EXPANSION:
            self.combo_factor.addItem("1/1 (tiempo real)" if f == 1 else f"1/{f}", f)
        self.combo_factor.setCurrentIndex(FACTORES_EXPANSION.index(10))
        self.combo_factor.setToolTip(tooltip(
            "Expansión temporal: el sonido se reproduce más lento y más grave (40 kHz a 1/10 "
            "suenan a 4 kHz). A 1/1 se oye a velocidad real: los ultrasonidos no se oyen, "
            "solo los sonidos audibles (voces, insectos graves). Para oír pulsos de 20–30 kHz "
            "basta 1/2–1/5; para pulsos de 40 kHz o más, 1/8–1/20."))
        self.chk_seleccion = QCheckBox("Solo la selección")
        self.chk_seleccion.setToolTip(tooltip(
            "Aparece un intervalo naranja sobre el espectrograma: arrástralo o ajusta sus "
            "bordes y al reproducir se oye solo ese tramo (por ejemplo, un pulso o una "
            "secuencia). Sin marcar, se reproduce el archivo completo."))
        self.chk_seleccion.toggled.connect(self._seleccion_activada)
        self.chk_filtro = QCheckBox("Pasa-banda")
        self.chk_filtro.setToolTip(tooltip(
            "Al reproducir, deja pasar solo las frecuencias entre los dos valores (kHz reales "
            "de la grabación, antes de la expansión) y quita el resto: así se oyen los "
            "pulsos sin el ruido grave (viento, voces) ni el de otras bandas (insectos). "
            "No cambia el análisis ni el espectrograma."))
        self.spin_f_lo = QDoubleSpinBox(decimals=1, minimum=0.5, maximum=250, value=9, suffix=" kHz")
        self.spin_f_hi = QDoubleSpinBox(decimals=1, minimum=1, maximum=250, value=125, suffix=" kHz")
        self.boton_reproducir = QPushButton("▶ Reproducir")
        self.boton_reproducir.setToolTip("Reproducir o detener (barra espaciadora)")
        self.boton_reproducir.clicked.connect(self.alternar_reproduccion)

        audio = QHBoxLayout()
        audio.addWidget(self.boton_reproducir)
        audio.addWidget(QLabel("Expansión:"))
        audio.addWidget(self.combo_factor)
        audio.addWidget(self.chk_seleccion)
        audio.addWidget(self.chk_filtro)
        audio.addWidget(self.spin_f_lo)
        audio.addWidget(QLabel("a"))
        audio.addWidget(self.spin_f_hi)
        audio.addStretch(1)
        self.etiqueta_audio = QLabel()
        self.etiqueta_audio.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        audio.addWidget(self.etiqueta_audio, 1)

        # --- decisiones
        self.botones_decision = {}
        decision = QHBoxLayout()
        etiqueta_revision = QLabel("<b>Revisión manual:</b>")
        etiqueta_revision.setToolTip("Tu decisión sobre este archivo; se guarda al instante y "
                                     "aparece en la columna «Revisión»")
        decision.addWidget(etiqueta_revision)
        for tecla, valor, texto in (("1", "murcielago", texto_categoria("murcielago")),
                                    ("2", "ruido", texto_categoria("ruido")),
                                    ("3", "revisar", texto_categoria("revisar")),
                                    ("0", "", "Quitar revisión manual")):
            b = QPushButton(f"{texto}  [{tecla}]")
            b.setToolTip(f"Tecla {tecla}")
            b.clicked.connect(lambda _=False, v=valor: self.decision_pedida.emit(v))
            decision.addWidget(b)
            self.botones_decision[valor] = b
        self.chk_avanzar = QCheckBox("Avanzar al siguiente archivo")
        self.chk_avanzar.setChecked(True)
        decision.addWidget(self.chk_avanzar)
        decision.addSpacing(12)
        ayuda = QLabel("Rueda: zoom · Ctrl+rueda: tiempo · Mayús+rueda: frecuencia · "
                       "arrastrar: desplazar")
        ayuda.setStyleSheet("color: palette(placeholder-text);")
        ayuda.setToolTip("Rueda: zoom en tiempo y frecuencia · Ctrl + rueda: solo en el tiempo "
                         "· Mayús + rueda: solo en la frecuencia · arrastrar: desplazar · "
                         "clic derecho: más opciones de vista")
        ayuda.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        ayuda.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        decision.addWidget(ayuda, 1)

        capa = QVBoxLayout(self)
        capa.setContentsMargins(0, 0, 0, 0)
        capa.addWidget(self.titulo)
        capa.addWidget(divisor, 1)
        capa.addLayout(vista)
        capa.addLayout(audio)
        capa.addLayout(decision)
        self._aplicar_mapa(self.combo_mapa.currentText())

    # ------------------------------------------------------------------ archivo

    def limpiar(self, mensaje: str = "Selecciona un archivo de la tabla para revisarlo.") -> None:
        """Deja el visor vacío."""
        self.detener()
        self._wav, self._fila, self._eventos = None, None, []
        self._peticion += 1
        self.titulo.setText(mensaje)
        self.imagen.clear()
        self.puntos_validos.clear()
        self.puntos_descartados.clear()
        self.marco_evento.clear()
        self.modelo_eventos.establecer([])
        self.etiqueta_eventos.setText("")
        self._habilitar(False)
        self.boton_contraste.setEnabled(False)

    def _habilitar(self, si: bool) -> None:
        for w in (self.boton_todo, self.boton_reproducir,
                  self.barra_tiempo, self.barra_frecuencia, *self.zoom_tiempo,
                  *self.zoom_frecuencia, *self.botones_decision.values()):
            w.setEnabled(si)
        self._actualizar_barras()

    def mostrar(self, fila: dict, ruta_audio: Path | None, eventos: list[Evento],
                banda_khz: tuple[float, float], expansion: float = 0) -> None:
        """Abre un archivo en el visor (``expansion``: factor de expansión
        temporal con que se depuró; 0 = automático)."""
        self.detener()
        self._fila, self._eventos = fila, eventos
        self._mostrar_titulo()
        self._llenar_tabla()
        if ruta_audio is None:
            self._wav = None
            self.imagen.clear()
            self.titulo.setText(self.titulo.text() + "<br><i>No se encontró el WAV (ni el "
                                                     "original ni una copia).</i>")
            self._habilitar(False)
            for b in self.botones_decision.values():
                b.setEnabled(True)
            return
        self._fondos = {}  # nuevo dict: las tareas del archivo anterior no lo tocan
        try:
            self._wav = leer_audio(ruta_audio, expansion)
        except Exception as e:
            self._wav = None
            self.imagen.clear()
            self.titulo.setText(self.titulo.text() + f"<br><i>No se pudo abrir: {e}</i>")
            self._habilitar(False)
            for b in self.botones_decision.values():
                b.setEnabled(True)
            return
        self._habilitar(True)
        self._duracion = self._wav.duracion_s
        self._nyquist_khz = self._wav.fs / 2000
        for linea, f in zip(self.lineas_banda, banda_khz):
            linea.setPos(min(f, self._nyquist_khz))
        if not self.chk_filtro.isChecked():
            self.spin_f_lo.setValue(banda_khz[0])
            self.spin_f_hi.setValue(min(banda_khz[1], self._nyquist_khz))
        self.vista.setLimits(xMin=0, xMax=self._duracion, yMin=0, yMax=self._nyquist_khz,
                             minXRange=0.002, minYRange=1)
        self._dibujar_eventos()
        self._niveles_usuario = False
        # (no bloquear señales de la vista: los ejes dependen de ellas)
        self.vista.setRange(xRange=(0, self._duracion), yRange=(0, self._nyquist_khz), padding=0)
        self._temporizador.stop()  # se pide el cálculo una sola vez, aquí mismo
        if self.chk_seleccion.isChecked():
            self._seleccion_activada(True)
        self._recalcular_vista(auto_contraste=True)

    def actualizar_fila(self, fila: dict) -> None:
        """Refresca el título tras una decisión manual."""
        if self._fila is not None and fila.get("ruta_relativa") == self._fila.get("ruta_relativa"):
            self._fila = fila
            self._mostrar_titulo()

    def _mostrar_titulo(self) -> None:
        f = self._fila
        manual = f.get("decision_manual")
        texto = (f"<b>{f['ruta_relativa']}</b> — automática: {texto_categoria(f['decision'])}"
                 + (f" · <b>revisión manual: {texto_categoria(manual)}</b>" if manual
                    else " · <i>sin revisar (teclas 1, 2, 3)</i>")
                 + f"<br>{f.get('motivo') or ''}")
        self.titulo.setText(texto)

    # ------------------------------------------------------------------ eventos

    def _llenar_tabla(self) -> None:
        ev = self._eventos
        self.modelo_eventos.establecer(ev)
        if ev and not self._columnas_ajustadas:
            ajustar_columnas(self.tabla, maximo=140, filas_muestra=100)
            self._columnas_ajustadas = True
        n_val = sum(e.valido for e in ev)
        self.etiqueta_eventos.setText(f"Eventos: {len(ev)} · pulsos válidos (○ rojo): {n_val} · "
                                      f"descartados (× azul): {len(ev) - n_val}")

    def _dibujar_eventos(self) -> None:
        val = [e for e in self._eventos if e.valido]
        des = [e for e in self._eventos if not e.valido]
        self.puntos_validos.setData([e.t_pico_s for e in val], [e.f_pico_khz for e in val])
        self.puntos_descartados.setData([e.t_pico_s for e in des], [e.f_pico_khz for e in des])
        self.marco_evento.clear()

    def _evento_elegido(self) -> None:
        filas = self.tabla.selectionModel().selectedRows()
        if not filas or self._wav is None:
            return
        e = self._eventos[filas[0].row()]
        # marco naranja alrededor del evento y zoom con algo de contexto
        f_lo, f_hi = max(0.0, e.f_min_khz - 3), min(self._nyquist_khz, e.f_max_khz + 3)
        self.marco_evento.setData([e.t_inicio_s, e.t_fin_s, e.t_fin_s, e.t_inicio_s, e.t_inicio_s],
                                  [f_lo, f_lo, f_hi, f_hi, f_lo])
        margen = max(0.02, 4 * (e.t_fin_s - e.t_inicio_s))
        self.vista.setXRange(max(0, e.t_inicio_s - margen), min(self._duracion, e.t_fin_s + margen),
                             padding=0)
        if self.chk_seleccion.isChecked():
            self.region.setRegion((max(0, e.t_inicio_s - margen / 2),
                                   min(self._duracion, e.t_fin_s + margen / 2)))

    # ------------------------------------------------------------------ espectrograma

    def ver_todo(self) -> None:
        if self._wav is not None:
            self.vista.setRange(xRange=(0, self._duracion), yRange=(0, self._nyquist_khz),
                                padding=0)

    # --- barras y zoom por eje

    def _total_eje(self, eje: int) -> float:
        return self._duracion if eje == 0 else self._nyquist_khz

    def _actualizar_barras(self) -> None:
        """Ajusta las barras de desplazamiento al tramo visible."""
        hay = self._wav is not None
        self._sincronizando = True
        try:
            for eje, barra in ((0, self.barra_tiempo), (1, self.barra_frecuencia)):
                total = self._total_eje(eje)
                if not hay or total <= 0:
                    barra.setRange(0, 0)
                    continue
                a, b = self.vista.viewRange()[eje]
                a, b = max(0.0, a), min(total, b)
                pagina = int(round(max(0.0, b - a) / total * PASOS_BARRA))
                barra.setPageStep(max(1, pagina))
                barra.setSingleStep(max(1, pagina // 10))
                barra.setRange(0, max(0, PASOS_BARRA - pagina))
                barra.setValue(int(round(a / total * PASOS_BARRA)))
        finally:
            self._sincronizando = False

    def _barra_movida(self, eje: int, valor: int) -> None:
        if getattr(self, "_sincronizando", False) or self._wav is None:
            return
        total = self._total_eje(eje)
        a, b = self.vista.viewRange()[eje]
        ancho = min(total, b - a)
        inicio = min(valor / PASOS_BARRA * total, total - ancho)
        if eje == 0:
            self.vista.setXRange(inicio, inicio + ancho, padding=0)
        else:
            self.vista.setYRange(inicio, inicio + ancho, padding=0)

    def zoom_eje(self, eje: int, factor: float) -> None:
        """Acerca (factor < 1) o aleja (factor > 1) solo en el tiempo (eje 0) o
        en la frecuencia (eje 1), alrededor del centro de la vista."""
        if self._wav is None:
            return
        total = self._total_eje(eje)
        minimo = 0.002 if eje == 0 else 1.0
        a, b = self.vista.viewRange()[eje]
        centro = (a + b) / 2
        ancho = min(total, max(minimo, (b - a) * factor))
        a = min(max(0.0, centro - ancho / 2), total - ancho)
        if eje == 0:
            self.vista.setXRange(a, a + ancho, padding=0)
        else:
            self.vista.setYRange(a, a + ancho, padding=0)

    def _recalcular_vista(self, auto_contraste: bool = False) -> None:
        """Pide en segundo plano el espectrograma del tramo visible."""
        if self._wav is None:
            return
        if auto_contraste:
            self._niveles_usuario = False
        (x0, x1), _ = self.vista.viewRange()
        x0, x1 = max(0.0, x0), min(self._duracion, x1)
        if x1 <= x0:
            return
        # banda visible con margen (al desplazar no aparece un hueco antes de recalcular)
        _, (y0, y1) = self.vista.viewRange()
        margen = (y1 - y0) * 0.25
        banda = (max(0.0, y0 - margen), min(self._nyquist_khz, y1 + margen))
        # columnas: ~1.5 por píxel del gráfico (más no se ve y solo hace lento el dibujo)
        columnas = int(min(COLUMNAS_MAX, max(600, 1.5 * self.vista.width())))
        self._peticion += 1
        self._calculando = True
        multiplo = RESOLUCIONES[self.combo_resolucion.currentText()]
        relleno = SUAVIZADOS[self.combo_suavizado.currentText()]
        self._pool.clear()  # las peticiones en cola ya no hacen falta
        self._pool.start(_TareaEspectrograma(self._peticion, self._wav, x0, x1, multiplo,
                                             relleno, banda, columnas, self._senales,
                                             self._fondos, self._es_vigente))

    def _es_vigente(self, ident: int) -> bool:
        """True si ``ident`` es la última vista pedida (se consulta desde el hilo)."""
        return ident == self._peticion

    def _espectrograma_listo(self, ident: int, esp) -> None:
        if ident != self._peticion:
            return  # respuesta vieja (el usuario ya se movió)
        self._calculando = False
        if isinstance(esp, Exception):
            self.imagen.clear()
            return
        self.ultimo_espectrograma: Espectrograma = esp
        fondo = self._fondos.get((RESOLUCIONES[self.combo_resolucion.currentText()],
                                  SUAVIZADOS[self.combo_suavizado.currentText()],
                                  esp.salto, esp.grupo_fondo))
        if fondo is not None:
            fondo = fondo[esp.bin0:esp.bin0 + esp.db.shape[1]]
        if not self.chk_fondo.isChecked():
            db = esp.db
        elif fondo is not None and fondo.shape[0] == esp.db.shape[1]:
            db = esp.db - fondo[None, :]
        else:
            db = quitar_fondo(esp.db)
        dt = (esp.t_s[1] - esp.t_s[0]) if len(esp.t_s) > 1 else 0.001
        df = esp.f_khz[1] - esp.f_khz[0]
        # más filas que ~2 por píxel no se ven: se juntan (máximo) para dibujar rápido
        filas_max = max(200, int(2 * self.vista.height()))
        if db.shape[1] > filas_max:
            junta = math.ceil(db.shape[1] / filas_max)
            completas = db.shape[1] // junta * junta
            db = db[:, :completas].reshape(db.shape[0], -1, junta).max(axis=2)
            df *= junta
        # ancho a −6 dB del lóbulo principal de la ventana de Hann: 2 / duración
        resolucion_f = 2 / esp.ventana_ms if esp.ventana_ms else df
        self.etiqueta_resolucion.setText(
            f"Ventana {esp.ventana_ms:.2g} ms · resolución ≈{resolucion_f:.2g} kHz · "
            f"{df:.2g} kHz por fila")
        niveles = self.imagen.getLevels() if self._niveles_usuario else None
        self.imagen.setImage(db, autoLevels=False)
        self.imagen.setRect(pg.QtCore.QRectF(esp.t_s[0] - dt / 2, esp.f_khz[0] - df / 2,
                                             dt * db.shape[0], df * db.shape[1]))
        if niveles is not None:
            self.imagen.setLevels(niveles)
        else:
            self.contraste_automatico()

    def contraste_automatico(self) -> None:
        """Límites de color a partir de los percentiles de la imagen visible."""
        datos = self.imagen.image
        if datos is None:
            return
        if self.chk_fondo.isChecked():
            lo, hi = 3.0, max(13.0, float(np.percentile(datos, 99.9)))
        else:
            lo, hi = (float(v) for v in np.percentile(datos, [50, 99.9]))
            hi = max(hi, lo + 10)
        self._ajustando = True
        self.histograma.item.setLevels(lo, hi)
        self._ajustando = False
        self._niveles_usuario = False
        self.boton_contraste.setEnabled(False)

    def _niveles_cambiados(self, *_) -> None:
        if not getattr(self, "_ajustando", False):
            self._niveles_usuario = True
            self.boton_contraste.setEnabled(self._wav is not None)

    def puntos_descartados_visibles(self, visibles: bool) -> None:
        self.puntos_descartados.setVisible(visibles)

    def _aplicar_mapa(self, nombre: str) -> None:
        self.histograma.gradient.setColorMap(MAPAS[nombre])

    # ------------------------------------------------------------------ audio

    def _seleccion_activada(self, activa: bool) -> None:
        self.region.setVisible(activa and self._wav is not None)
        if activa and self._wav is not None:
            (x0, x1), _ = self.vista.viewRange()
            x0, x1 = max(0.0, x0), min(self._duracion, x1)
            ancho = (x1 - x0) / 5
            centro = (x0 + x1) / 2
            self.region.setRegion((centro - ancho / 2, centro + ancho / 2))
            self.region.setBounds((0, self._duracion))

    def tramo_a_reproducir(self) -> tuple[float, float]:
        if self.chk_seleccion.isChecked():
            a, b = self.region.getRegion()
            return max(0.0, a), min(self._duracion, b)
        return 0.0, self._duracion

    def _crear_reproductor(self) -> None:
        from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
        self._salida_audio = QAudioOutput(self)
        self._reproductor = QMediaPlayer(self)
        self._reproductor.setAudioOutput(self._salida_audio)
        self._reproductor.positionChanged.connect(self._posicion)
        self._reproductor.playbackStateChanged.connect(self._estado_reproduccion)
        self._reproductor.errorOccurred.connect(
            lambda _e, msg: self.etiqueta_audio.setText(f"Error de audio: {msg}"))

    def alternar_reproduccion(self) -> None:
        if self._reproductor is not None and \
                self._reproductor.playbackState() == self._reproductor.PlaybackState.PlayingState:
            self.detener()
        else:
            self.reproducir()

    def preparar_audio(self) -> tuple[Path, float, int]:
        """Escribe el WAV temporal a reproducir. Devuelve (ruta, inicio_s, factor)."""
        t0, t1 = self.tramo_a_reproducir()
        factor = int(self.combo_factor.currentData())
        banda = (self.spin_f_lo.value(), self.spin_f_hi.value()) if self.chk_filtro.isChecked() \
            else None
        muestras, fs_rep = audio_expandido(self._wav, t0, t1, factor, banda)
        ruta = _CARPETA_AUDIO / f"reproduccion_{next(_CONTADOR)}.wav"
        escribir_wav_simple(ruta, muestras, fs_rep)
        return ruta, t0, factor

    def reproducir(self) -> None:
        if self._wav is None:
            return
        try:
            ruta, t0, factor = self.preparar_audio()
        except ValueError as e:
            self.etiqueta_audio.setText(str(e))
            return
        if self._reproductor is None:
            self._crear_reproductor()
        self._reproductor.stop()
        self._inicio_audio, self._factor_audio = t0, factor
        self._reproductor.setSource(QUrl.fromLocalFile(str(ruta)))
        self._reproductor.play()
        t1 = self.tramo_a_reproducir()[1]
        self.etiqueta_audio.setText(f"{t1 - t0:.2f} s de grabación → {(t1 - t0) * factor:.1f} s "
                                    f"de audio")

    def detener(self) -> None:
        if self._reproductor is not None:
            self._reproductor.stop()
        self.cabezal.setVisible(False)

    def _posicion(self, ms: int) -> None:
        self.cabezal.setPos(self._inicio_audio + ms / 1000 / self._factor_audio)
        self.cabezal.setVisible(True)

    def _estado_reproduccion(self, estado) -> None:
        reproduciendo = estado == self._reproductor.PlaybackState.PlayingState
        self.boton_reproducir.setText("■ Detener" if reproduciendo else "▶ Reproducir")
        if not reproduciendo:
            self.cabezal.setVisible(False)
