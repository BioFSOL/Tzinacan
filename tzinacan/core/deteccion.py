"""Detección de pulsos de ecolocalización y decisión por archivo.

El detector busca manchas en el espectrograma en lugar de tramas con energía:

1. STFT con ventana de ~2 ms (``ventana_ms``) y salto de ¼ de ventana,
   suavizada en el tiempo (3 tramas).
2. Exceso sobre el fondo de cada frecuencia (mediana de todo el archivo) y
   contraste con las frecuencias vecinas (mediana en ``contraste_khz``). El
   estadístico es el menor de los dos: el ruido de banda ancha (golpes, voces,
   lluvia) tiene exceso pero no contraste.
3. Componentes conexas por encima de ``umbral_extension_db`` (el pulso sale
   completo); son eventos las que llegan a ``umbral_db``.
4. Medidas por evento: contraste, duración, descenso de la frecuencia (recta
   ajustada a la frecuencia de máxima energía) y actividad vecina (fracción
   del espectrograma activa a ±10 ms sin ser parte del evento).
5. Pulso válido: duración, contraste, descenso y aislamiento.
6. Decisión por archivo.

Los umbrales se ajustaron con 449 pulsos marcados a mano en Raven Pro
(molósidos y *Tadarida*, Tulancingo, 2026). El programa empezó como versión en
Python del script ``depurar_grabaciones.R``, cuyo detector (energía de toda la
banda por trama) se retiró porque perdía los pulsos angostos y aceptaba el
ruido de banda ancha.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view
from scipy import ndimage, signal

from .config import Parametros
from .wav_guano import Wav

EPS = 1e-20              # evita log(0), igual que en R
TRAMAS_POR_BLOQUE = 8192  # tramas por bloque de FFT (controla la memoria)
COLUMNAS_ESPECTROGRAMA = 3000  # columnas máximas del espectrograma reducido
MUESTRAS_FONDO = 20000    # tramas muestreadas para el fondo por frecuencia
DB_FUERTES = 15.0         # tramas "fuertes" de un evento: a menos de 15 dB del máximo
FRACCION_FC = 0.4         # Fc: final del tramo más plano que abarca el 40 % del pulso
PENDIENTE_PLANA = 1.0     # kHz/ms: por debajo, el tramo final es casi constante (QCF)
INTERVALO_MAX_MS = 1000.0  # intervalos mayores son pausas entre pasadas, no se usan

# detector «espectrograma»
SUAVIZADO_TRAMAS = 3       # promedio móvil en el tiempo de la potencia
VECINDAD_S = 0.010         # ventana (±) para medir la actividad vecina
DB_ACTIVIDAD_VECINA = 6.0  # un punto está "activo" si supera su fondo en 6 dB
DB_TRAZO = 10.0            # tramas a menos de 10 dB del máximo: recta del descenso
MARGEN_BLOQUE_S = 0.15     # solape entre bloques (eventos más largos son inválidos)
# Un barrido FM rápido ocupa muchos kHz dentro de una ventana de 2 ms y no
# sobresale de sus vecinas cercanas: para él se usa una vecindad más ancha,
# pero solo cuenta si la frecuencia baja rápido (el ruido de banda media no).
CONTRASTE_FM_KHZ = 40.0
DESCENSO_FM_KHZ_MS = 1.0

DECISIONES = ("murcielago", "revisar", "ruido", "error")
TIPOS_PULSO = ("FM", "FM-QCF", "CF/QCF")


class ErrorAnalisis(Exception):
    """La señal no se puede analizar con los parámetros dados."""


@dataclass
class Evento:
    """Medidas de un evento (grupo de tramas activas)."""

    t_inicio_s: float
    t_fin_s: float
    t_pico_s: float
    dur_ms: float
    snr_db: float
    f_pico_khz: float
    f_max_khz: float
    f_min_khz: float
    planitud: float
    valido: bool = False
    # forma del pulso (frecuencia de máxima energía interpolada en las tramas fuertes)
    f_inicio_khz: float = math.nan
    f_final_khz: float = math.nan
    ancho_banda_khz: float = math.nan
    fc_khz: float = math.nan            # frecuencia característica
    pendiente_khz_ms: float = math.nan  # barrido medio (positivo = descendente)
    tipo: str = ""                      # FM, FM-QCF o CF/QCF
    # detector «espectrograma»
    contraste_db: float = math.nan      # sobre el fondo y sobre las frecuencias vecinas
    contraste_fm_db: float = math.nan   # ídem, con la vecindad ancha (barridos FM)
    descenso_khz_ms: float = math.nan   # pendiente de la recta (positivo = baja)
    actividad_vecina: float = math.nan  # fracción activa a ±10 ms, fuera del evento

    def a_dict(self) -> dict:
        """Diccionario con las medidas (para CSV)."""
        return asdict(self)


@dataclass
class Espectrograma:
    """Espectrograma reducido para graficar (dB, tramas × frecuencias)."""

    db: np.ndarray       # float32, forma (columnas, frecuencias)
    t_s: np.ndarray      # tiempo del centro de cada columna
    f_khz: np.ndarray    # frecuencia de cada fila
    grupo: int = 1       # tramas por columna (cada columna es su máximo)
    bin0: int = 0        # índice de la primera frecuencia (si se recortó la banda)
    ventana_ms: float = 0.0  # duración de la ventana de la FFT
    grupo_fondo: int = 1     # agrupación del fondo que corresponde (ver revision.fondo_vista)
    salto: int = 0           # salto entre tramas (muestras)


@dataclass
class ResultadoAnalisis:
    """Resultado del análisis de una señal."""

    eventos: list[Evento]
    fraccion_activa: float
    planitud_fondo: float
    fraccion_saturada: float
    duracion_s: float
    fs: float
    nfft: int
    salto: int
    piso_db: float
    espectrograma: Espectrograma | None = None

    @property
    def validos(self) -> list[Evento]:
        """Eventos que cumplen los criterios de pulso."""
        return [e for e in self.eventos if e.valido]


@dataclass
class Decision:
    """Clasificación de un archivo."""

    decision: str
    motivo: str
    detalles: dict = field(default_factory=dict)


@dataclass
class Tren:
    """Resumen de los pulsos válidos de un archivo (medianas y regularidad)."""

    n: int = 0
    n_llamadas: int = 0                    # pulsos válidos agrupados en llamadas
    dur_llamada_ms: float | None = None    # mediana
    fraccion_en_largos: float | None = None  # pulsos dentro de sonidos > dur_max_ms
    f_pico_khz: float | None = None
    fc_khz: float | None = None
    ancho_banda_khz: float | None = None
    pendiente_khz_ms: float | None = None
    dur_ms: float | None = None
    intervalo_ms: float | None = None      # mediana de intervalos ≤ 1 s entre llamadas
    dispersion_intervalo: float | None = None  # rango intercuartílico / mediana
    fraccion_banda_estrecha: float | None = None
    tipo: str = ""                         # tipo de pulso más frecuente
    sospecha_insecto: bool = False
    motivo_insecto: str = ""


# ---------------------------------------------------------------------------
# STFT
# ---------------------------------------------------------------------------

def tamano_ventana(fs: float) -> int:
    """nfft = 2^round(log2(fs × 0.0007)), mínimo 64 (≈0.7 ms)."""
    return max(64, int(2 ** round(math.log2(fs * 0.0007))))


def indices_banda(fs: float, nfft: int, p: Parametros) -> tuple[np.ndarray, np.ndarray]:
    """Índices de las frecuencias de la FFT dentro de la banda y sus valores en Hz."""
    freqs = np.arange(nfft // 2 + 1) * fs / nfft
    f_tope = min(p.f_max_khz * 1000, 0.98 * fs / 2)
    idx = np.nonzero((freqs >= p.f_min_khz * 1000) & (freqs <= f_tope))[0]
    if idx.size < 4:
        raise ErrorAnalisis("la frecuencia de muestreo no cubre la banda de búsqueda")
    return idx, freqs[idx]


def _media_y_saturacion(wav: Wav, bloque: int = 1 << 22) -> tuple[float, float]:
    """Media de la señal y fracción de muestras recortadas, recorriendo por bloques."""
    suma = 0.0
    saturadas = 0
    tope = wav.valor_maximo
    for ini in range(0, wav.n_muestras, bloque):
        crudo = np.asarray(wav.muestras[ini:ini + bloque])
        x = wav.segmento(ini, ini + bloque, np.float64)
        suma += float(x.sum())
        if math.isfinite(tope):
            c = crudo.astype(np.float64) - wav.desplazamiento
            saturadas += int(np.count_nonzero((c >= tope - 1) | (c <= -tope)))
        else:
            saturadas += int(np.count_nonzero(np.abs(x) >= 1.0))
    return suma / wav.n_muestras, saturadas / wav.n_muestras


@dataclass
class Preparacion:
    """Lo necesario para leer tramas: media a restar y filtro pasa-altas opcional."""

    media: float
    sos: np.ndarray | None = None
    calentamiento: int = 0   # muestras previas que se filtran y descartan


def disenar_paso_alto(fs: float, f_min_khz: float) -> np.ndarray | None:
    """Filtro pasa-altas Chebyshev tipo II (secciones de 2.º orden).

    Pierde como mucho 1 dB desde f_min (banda de paso sin rizo) y atenúa
    60 dB por debajo de 0.7 × f_min. Se prefirió a un elíptico más abrupto
    porque "timbra" menos (~0.3 ms): tras un clic, un filtro muy resonante deja
    una cola tonal en f_min que puede parecer un pulso corto.
    """
    f_paso = f_min_khz * 1000
    if f_paso <= 0 or f_paso >= 0.45 * fs:
        return None
    orden, wn = signal.cheb2ord(f_paso, 0.7 * f_paso, 1, 60, fs=fs)
    return signal.cheby2(orden, 60, wn, btype="highpass", fs=fs, output="sos")


def _potencia_bloque(wav: Wav, prep: Preparacion, t0: int, t1: int, nfft: int,
                     salto: int, ventana: np.ndarray, banda: np.ndarray) -> np.ndarray:
    """Potencia (tramas t0..t1-1 × frecuencias de la banda), en float64.

    Si hay filtro, se filtra también un tramo previo de ``calentamiento``
    muestras que luego se descarta, para que el transitorio inicial del filtro
    no aparezca en el bloque (los bloques se pueden leer en cualquier orden).
    """
    s0, s1 = t0 * salto, (t1 - 1) * salto + nfft
    if prep.sos is None:
        x = wav.segmento(s0, s1, np.float64) - prep.media
    else:
        a = max(0, s0 - prep.calentamiento)
        x = wav.segmento(a, s1, np.float64) - prep.media
        faltan = min(prep.calentamiento - (s0 - a), len(x) - 1)
        if faltan > 0:
            # inicio del archivo: reflexión impar para que una señal que ya
            # estaba presente no produzca un escalón (y un transitorio) en t = 0
            x = np.concatenate((2 * x[0] - x[faltan:0:-1], x))
        x = signal.sosfilt(prep.sos, x)[len(x) - (s1 - s0):]
    tramas = sliding_window_view(x, nfft)[::salto] * ventana
    espectro = np.fft.rfft(tramas, axis=1)[:, banda]
    return espectro.real ** 2 + espectro.imag ** 2 + EPS


def _iter_bloques(n_tramas: int, multiplo: int = 1):
    """Genera (t0, t1) de bloques de tramas; el tamaño es múltiplo de ``multiplo``."""
    paso = max(multiplo, (TRAMAS_POR_BLOQUE // multiplo) * multiplo)
    for t0 in range(0, n_tramas, paso):
        yield t0, min(n_tramas, t0 + paso)


# ---------------------------------------------------------------------------
# Análisis
# ---------------------------------------------------------------------------

def analizar(wav: Wav, p: Parametros, con_espectrograma: bool = False) -> ResultadoAnalisis:
    """Analiza una grabación y devuelve sus eventos y estadísticas.

    Procesa la señal por bloques de tramas, de modo que la memoria usada no
    depende de la duración de la grabación (salvo vectores de una cifra por
    trama).
    """
    return _analizar_espectrograma(wav, p, con_espectrograma)


def _preparar_lectura(wav: Wav, p: Parametros) -> tuple[Preparacion, float]:
    """Media, filtro pasa-altas y fracción saturada."""
    media, frac_sat = _media_y_saturacion(wav)
    prep = Preparacion(media=media)
    if p.filtro_paso_alto:
        prep.sos = disenar_paso_alto(wav.fs, p.f_min_khz)
        prep.calentamiento = int(0.02 * wav.fs)
    return prep, frac_sat


def _db_suavizado(P: np.ndarray) -> np.ndarray:
    """Potencia promediada en ``SUAVIZADO_TRAMAS`` tramas, en dB."""
    Ps = ndimage.uniform_filter1d(P, SUAVIZADO_TRAMAS, axis=0, mode="nearest")
    # el promedio móvil puede dejar valores ≤ 0 por redondeo
    return 10 * np.log10(np.maximum(Ps, EPS))


def _mediana_vecinas(db: np.ndarray, k: int) -> np.ndarray:
    """Mediana móvil a lo largo de la frecuencia (ventana de ``k`` bins).

    Se calcula cada ``k // 5`` bins y se interpola linealmente entre ellos; en
    ventanas anchas la mediana se toma de una muestra de ~21 bins repartidos
    en la ventana. El resultado difiere en décimas de dB del filtro exacto y
    es varias veces más rápido (es la parte más costosa del detector)."""
    paso = max(1, k // 5)
    n = db.shape[1]
    centros = np.arange(0, n, paso)
    if len(centros) < 2:
        return ndimage.median_filter(db, size=(1, k), mode="nearest")
    m = k // 2
    relleno = np.pad(db, ((0, 0), (m, m)), mode="edge")
    muestra = max(1, k // 21)
    med = np.median(sliding_window_view(relleno, k, axis=1)[:, ::paso, ::muestra], axis=2)
    j = np.arange(n)
    idx = np.clip(np.searchsorted(centros, j, side="right") - 1, 0, len(centros) - 2)
    w = np.clip((j - centros[idx]) / paso, 0.0, 1.0)
    return med[:, idx] * (1 - w) + med[:, idx + 1] * w


def _fondo_suavizado(wav: Wav, prep: Preparacion, n_tramas: int, nfft: int, salto: int,
                     ventana: np.ndarray, banda: np.ndarray) -> np.ndarray:
    """Mediana (dB) de cada frecuencia de la potencia suavizada, sobre una
    muestra de grupos de tramas contiguas repartidos en todo el archivo."""
    if n_tramas <= MUESTRAS_FONDO:
        tramos = [(a, b) for a, b in _iter_bloques(n_tramas)]
    else:
        grupos = 64
        largo = MUESTRAS_FONDO // grupos
        tramos = [(a, a + largo) for a in np.linspace(0, n_tramas - largo, grupos).astype(int)]
    db = np.concatenate([_db_suavizado(_potencia_bloque(wav, prep, a, b, nfft, salto, ventana,
                                                        banda)) for a, b in tramos])
    return np.median(db, axis=0)


def _analizar_espectrograma(wav: Wav, p: Parametros, con_espectrograma: bool) -> ResultadoAnalisis:
    """Detector «espectrograma»: componentes conexas del contraste (ver el
    docstring del módulo). Se procesa por bloques que se solapan
    ``MARGEN_BLOQUE_S``; cada evento lo mide el bloque donde empieza."""
    fs = wav.fs
    nfft = max(64, int(2 ** round(math.log2(fs * p.ventana_ms / 1000))))
    salto = max(1, nfft // 4)
    n = wav.n_muestras
    if n < nfft * 4:
        raise ErrorAnalisis("grabación demasiado corta")
    banda, f_banda = indices_banda(fs, nfft, p)
    ventana = np.hanning(nfft)
    prep, frac_sat = _preparar_lectura(wav, p)
    n_tramas = (n - nfft) // salto + 1
    fondo = _fondo_suavizado(wav, prep, n_tramas, nfft, salto, ventana, banda)
    df = f_banda[1] - f_banda[0]
    k_contraste = max(3, int(round(p.contraste_khz * 1000 / df)) | 1)
    k_fm = max(k_contraste, int(round(CONTRASTE_FM_KHZ * 1000 / df)) | 1)
    margen = int(math.ceil(MARGEN_BLOQUE_S * fs / salto))
    vecindad = max(1, int(round(VECINDAD_S * fs / salto)))
    dt = salto / fs
    agrupar_bins = max(1, int(round(nfft / tamano_ventana(fs))))

    e_max = np.empty(n_tramas)       # máximo exceso sobre el fondo por trama
    planitud = np.empty(n_tramas)    # planitud espectral cruda por trama
    grupo = max(1, math.ceil(n_tramas / COLUMNAS_ESPECTROGRAMA)) if con_espectrograma else 1
    columnas = []
    eventos: list[Evento] = []

    for t0, t1 in _iter_bloques(n_tramas, grupo):
        a0, a1 = max(0, t0 - margen), min(n_tramas, t1 + margen)
        P = _potencia_bloque(wav, prep, a0, a1, nfft, salto, ventana, banda)
        db = _db_suavizado(P)
        exc = db - fondo
        stat = np.minimum(exc, db - _mediana_vecinas(db, k_contraste))
        stat_fm = np.minimum(exc, db - _mediana_vecinas(db, k_fm))
        nucleo = slice(t0 - a0, t1 - a0)
        e_max[t0:t1] = exc[nucleo].max(axis=1)
        # planitud con la resolución en frecuencia de una ventana corta (~0.5 ms),
        # para que el umbral de «fondo tonal» signifique lo mismo
        if agrupar_bins > 1:
            m_b = P.shape[1] // agrupar_bins * agrupar_bins
            Pg = P[:, :m_b].reshape(P.shape[0], -1, agrupar_bins).sum(axis=2)
        else:
            Pg = P
        plan_bloque = np.exp(np.log(Pg).mean(axis=1)) / Pg.mean(axis=1)
        planitud[t0:t1] = plan_bloque[nucleo]
        Pn = P[nucleo]
        if con_espectrograma:
            dbn = (10 * np.log10(Pn)).astype(np.float32)
            m = dbn.shape[0]
            completos = (m // grupo) * grupo
            if completos:
                columnas.append(dbn[:completos].reshape(-1, grupo, dbn.shape[1]).max(axis=1))
            if completos < m:
                columnas.append(dbn[completos:].max(axis=0, keepdims=True))

        union = np.maximum(stat, stat_fm)
        etiquetas, n_comp = ndimage.label(union > p.umbral_extension_db,
                                          structure=np.ones((3, 3), dtype=bool))
        if n_comp == 0:
            continue
        # componentes que llegan al umbral de actividad
        llegan = np.zeros(n_comp + 1, dtype=bool)
        llegan[np.unique(etiquetas[union >= p.umbral_db])] = True
        llegan[0] = False
        activo = exc > DB_ACTIVIDAD_VECINA
        for i, sl in enumerate(ndimage.find_objects(etiquetas)):
            if sl is None or not llegan[i + 1]:
                continue
            inicio = a0 + sl[0].start
            if not (t0 <= inicio < t1):
                continue  # lo mide el bloque donde empieza
            mascara = etiquetas[sl] == i + 1
            ev = _medir_componente(mascara, sl, exc, stat, activo, a0,
                                   f_banda, nfft=nfft, salto=salto, fs=fs,
                                   vecindad=vecindad, p=p)
            ev.contraste_fm_db = float(np.max(np.where(mascara, stat_fm[sl], -np.inf)))
            ev.planitud = float(np.median(plan_bloque[sl[0]]))
            ev.valido = es_pulso_valido(ev, p)
            if ev.valido:  # forma precisa solo de los pulsos (es lo costoso)
                _forma_fina(wav, prep, ev, f_banda[sl[1].start] / 1000,
                            f_banda[sl[1].stop - 1] / 1000, p)
            eventos.append(ev)
    eventos.sort(key=lambda e: e.t_inicio_s)

    piso = float(np.median(e_max))
    espectrograma = None
    if con_espectrograma:
        dbc = np.concatenate(columnas)
        t = (np.arange(dbc.shape[0]) * grupo + (grupo - 1) / 2) * dt + nfft / (2 * fs)
        espectrograma = Espectrograma(db=dbc, t_s=t, f_khz=f_banda / 1000)
    return ResultadoAnalisis(
        eventos=eventos,
        fraccion_activa=float(np.mean(e_max > piso + p.umbral_db)),
        planitud_fondo=float(np.median(planitud)),
        fraccion_saturada=frac_sat,
        duracion_s=n / fs,
        fs=fs, nfft=nfft, salto=salto, piso_db=piso,
        espectrograma=espectrograma,
    )


def _medir_componente(mascara: np.ndarray, sl: tuple[slice, slice], exc: np.ndarray,
                      stat: np.ndarray, activo: np.ndarray, a0: int, f_banda: np.ndarray,
                      nfft: int, salto: int, fs: float, vecindad: int,
                      p: Parametros) -> Evento:
    """Medidas de una componente conexa (``mascara`` dentro del recuadro ``sl``
    de las matrices del bloque, que empieza en la trama ``a0``)."""
    dt = salto / fs
    e = np.where(mascara, exc[sl], -np.inf)
    k = np.argmax(e, axis=1)                 # frecuencia de máxima energía por trama
    w = e[np.arange(e.shape[0]), k]          # su exceso
    j0 = sl[1].start
    desp = _desplazamiento_pico(exc[sl[0]], j0 + k)
    df = f_banda[1] - f_banda[0]
    f_fino = (f_banda[j0 + k] + df * desp) / 1000
    i_max = int(np.argmax(w))
    tramas = np.arange(sl[0].start, sl[0].stop) + a0
    centro = (tramas * salto + nfft / 2) / fs
    fuertes = w >= w.max() - DB_FUERTES
    ev = Evento(
        t_inicio_s=float(centro[0] - dt / 2),
        t_fin_s=float(centro[-1] + dt / 2),
        t_pico_s=float(centro[i_max]),
        dur_ms=len(tramas) * dt * 1000,
        snr_db=float(w.max()),
        f_pico_khz=float(f_banda[j0 + k[i_max]] / 1000),
        f_max_khz=float(f_fino[fuertes].max()),
        f_min_khz=float(f_fino[fuertes].min()),
        planitud=math.nan,
        contraste_db=float(np.max(np.where(mascara, stat[sl], -np.inf))),
    )
    trazo = w >= w.max() - DB_TRAZO
    if trazo.sum() >= 3:
        ev.descenso_khz_ms = float(-np.polyfit(np.nonzero(trazo)[0] * dt * 1000,
                                               f_fino[trazo], 1)[0])
    else:
        ev.descenso_khz_ms = 0.0
    v0 = max(0, sl[0].start - vecindad)
    v1 = min(activo.shape[0], sl[0].stop + vecindad)
    ventana = activo[v0:v1]
    ev.actividad_vecina = float((ventana.sum() - mascara.sum()) / ventana.size)
    if ev.dur_ms <= max(4 * p.dur_max_ms, 200.0):
        # forma aproximada (ventana larga); la de los pulsos válidos se rehace fina
        idx = np.nonzero(fuertes)[0]
        for clave, valor in forma_pulso(idx * dt * 1000, f_fino[idx], p.banda_estrecha_khz).items():
            setattr(ev, clave, valor)
    return ev


def _forma_fina(wav: Wav, prep: Preparacion, ev: Evento, f_lo_khz: float, f_hi_khz: float,
                p: Parametros) -> None:
    """Mide la forma del pulso con una ventana corta (~0.5 ms; ver tamano_ventana).

    La ventana de 2 ms del detector separa bien las frecuencias, pero en un
    barrido FM rápido mezcla varios kHz en cada trama y recorta el inicio y el
    final. Por eso la forma (frecuencias inicial, final, característica,
    ancho y pendiente) se mide aparte, solo en el tramo y la banda del evento.
    """
    fs = wav.fs
    nf = tamano_ventana(fs)
    hop = nf // 2
    banda, f_banda = indices_banda(fs, nf, p)
    dentro = (f_banda >= (f_lo_khz - 3) * 1000) & (f_banda <= (f_hi_khz + 3) * 1000)
    if dentro.sum() < 3:
        return
    banda, f_banda = banda[dentro], f_banda[dentro]
    n_tramas = (wav.n_muestras - nf) // hop + 1
    t0 = max(0, int(((ev.t_inicio_s - 0.001) * fs - nf / 2) // hop))
    t1 = min(n_tramas, int(((ev.t_fin_s + 0.001) * fs - nf / 2) // hop) + 2)
    if t1 - t0 < 1:
        return
    P = _potencia_bloque(wav, prep, t0, t1, nf, hop, np.hanning(nf), banda)
    logP = 10 * np.log10(P)
    k = np.argmax(logP, axis=1)
    nivel = logP[np.arange(len(k)), k]
    df = f_banda[1] - f_banda[0]
    f_fino = (f_banda[k] + df * _desplazamiento_pico(logP, k)) / 1000
    fuertes = np.nonzero(nivel >= nivel.max() - DB_FUERTES)[0]
    # solo el tramo continuo de tramas fuertes alrededor del máximo
    i_max = int(np.argmax(nivel))
    a = b = int(np.searchsorted(fuertes, i_max))
    while a > 0 and fuertes[a - 1] == fuertes[a] - 1:
        a -= 1
    while b < len(fuertes) - 1 and fuertes[b + 1] == fuertes[b] + 1:
        b += 1
    idx = fuertes[a:b + 1]
    ev.f_max_khz = float(f_fino[idx].max())
    ev.f_min_khz = float(f_fino[idx].min())
    for clave, valor in forma_pulso(idx * hop / fs * 1000, f_fino[idx],
                                    p.banda_estrecha_khz).items():
        setattr(ev, clave, valor)


def _desplazamiento_pico(y: np.ndarray, k: np.ndarray) -> np.ndarray:
    """Interpolación parabólica del máximo de cada fila de ``y`` (escala
    logarítmica) alrededor del índice ``k``: desplazamiento en fracciones de
    bin, entre -0.5 y 0.5. Mejora la resolución en frecuencia de la FFT corta
    (≈2 kHz por bin a 256 kHz) para medir anchos de banda y pendientes."""
    m = y.shape[1]
    filas = np.arange(y.shape[0])
    a = y[filas, np.clip(k - 1, 0, m - 1)]
    b = y[filas, k]
    c = y[filas, np.clip(k + 1, 0, m - 1)]
    den = a - 2 * b + c
    with np.errstate(divide="ignore", invalid="ignore"):
        d = np.where(den < 0, 0.5 * (a - c) / den, 0.0)
    d[(k == 0) | (k == m - 1)] = 0.0
    return np.clip(d, -0.5, 0.5)


def _pendientes_moviles(x: np.ndarray, y: np.ndarray, w: int) -> np.ndarray:
    """Pendiente de la recta de mínimos cuadrados en cada ventana de ``w`` puntos."""
    x = x - x[0]
    c = lambda v: np.concatenate(([0.0], np.cumsum(v)))  # noqa: E731
    sx, sy, sxx, sxy = c(x), c(y), c(x * x), c(x * y)
    Sx, Sy = sx[w:] - sx[:-w], sy[w:] - sy[:-w]
    Sxx, Sxy = sxx[w:] - sxx[:-w], sxy[w:] - sxy[:-w]
    den = w * Sxx - Sx * Sx
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.where(den > 0, (w * Sxy - Sx * Sy) / den, 0.0)


def forma_pulso(t_ms: np.ndarray, f_khz: np.ndarray, banda_estrecha_khz: float) -> dict:
    """Medidas de forma a partir de la frecuencia de máxima energía de las
    tramas fuertes de un evento (tiempos en ms, frecuencias en kHz).

    * ancho de banda = máxima − mínima;
    * pendiente media = (inicial − final) / duración del tramo fuerte;
    * Fc = frecuencia al final del tramo más plano que abarca el 40 % del
      pulso (definición habitual de frecuencia característica);
    * tipo: CF/QCF si el ancho de banda es menor que ``banda_estrecha_khz``;
      FM-QCF si barre pero termina en un tramo casi constante (< 1 kHz/ms);
      FM en otro caso.
    """
    n = len(f_khz)
    ancho = float(f_khz.max() - f_khz.min())
    dur = float(t_ms[-1] - t_ms[0]) if n > 1 else 0.0
    pendiente = float((f_khz[0] - f_khz[-1]) / dur) if dur > 0 else 0.0
    fc, pend_fc = float(f_khz[-1]), abs(pendiente)
    if n >= 5:
        w = max(3, math.ceil(FRACCION_FC * n))
        pend = np.abs(_pendientes_moviles(t_ms, f_khz, w))
        j = len(pend) - 1 - int(np.argmin(pend[::-1]))  # en empate, el tramo más tardío
        fc, pend_fc = float(f_khz[j + w - 1]), float(pend[j])
    if ancho < banda_estrecha_khz:
        tipo = "CF/QCF"
    elif pend_fc < PENDIENTE_PLANA:
        tipo = "FM-QCF"
    else:
        tipo = "FM"
    return dict(f_inicio_khz=float(f_khz[0]), f_final_khz=float(f_khz[-1]),
                ancho_banda_khz=ancho, fc_khz=fc, pendiente_khz_ms=pendiente, tipo=tipo)


def es_pulso_valido(ev: Evento, p: Parametros) -> bool:
    """Criterio de pulso válido: duración, contraste, descenso de frecuencia y
    actividad vecina (un evento sin esas medidas, de una tabla de una versión
    anterior, no es válido)."""
    if not p.dur_min_ms <= ev.dur_ms <= p.dur_max_ms:
        return False
    if not ev.actividad_vecina <= p.actividad_vecina_max:
        return False
    angosto = ev.contraste_db >= p.contraste_min_db and ev.descenso_khz_ms >= p.descenso_min_khz_ms
    fm = (ev.contraste_fm_db >= p.contraste_min_db
          and ev.descenso_khz_ms >= max(p.descenso_min_khz_ms, DESCENSO_FM_KHZ_MS))
    return bool(angosto or fm)


def razones_descarte(eventos: list[Evento], p: Parametros) -> list[str]:
    """Por qué los eventos no son pulsos válidos (sin repetir motivos)."""
    razones = []

    def hay(cond) -> bool:
        return any(cond(e) for e in eventos)

    if hay(lambda e: e.dur_ms > p.dur_max_ms):
        razones.append("eventos demasiado largos (tonos/ruido electrónico)")
    if hay(lambda e: e.dur_ms < p.dur_min_ms):
        razones.append("eventos demasiado cortos")
    if hay(lambda e: e.contraste_db < p.contraste_min_db):
        razones.append("eventos con poco contraste")
    if hay(lambda e: e.descenso_khz_ms < p.descenso_min_khz_ms):
        razones.append("eventos sin descenso de frecuencia (planos o ascendentes)")
    if hay(lambda e: e.actividad_vecina > p.actividad_vecina_max):
        razones.append("eventos rodeados de ruido")
    return razones


def _mediana_o_none(valores) -> float | None:
    v = [x for x in valores if x is not None and not math.isnan(x)]
    return float(np.median(v)) if v else None


@dataclass
class Llamada:
    """Eventos casi contiguos (separados por menos de ``hueco_llamada_ms``) que
    contienen al menos un pulso válido. Un pulso real suele fragmentarse en
    varios eventos cuando su energía fluctúa; agruparlos permite medir el
    intervalo entre llamadas y reconocer sonidos largos."""

    t_inicio_s: float
    t_fin_s: float
    t_pico_s: float
    ancho_banda_khz: float
    validos: int

    @property
    def dur_ms(self) -> float:
        return (self.t_fin_s - self.t_inicio_s) * 1000


def agrupar_llamadas(eventos: list[Evento], hueco_ms: float) -> list[Llamada]:
    """Agrupa los eventos en llamadas y devuelve las que tienen pulsos válidos."""
    grupos: list[list[Evento]] = []
    fin = -math.inf
    for e in sorted(eventos, key=lambda e: e.t_inicio_s):
        if grupos and (e.t_inicio_s - fin) * 1000 < hueco_ms:
            grupos[-1].append(e)
        else:
            grupos.append([e])
        fin = max(fin, e.t_fin_s) if len(grupos[-1]) > 1 else e.t_fin_s
    llamadas = []
    for g in grupos:
        val = [e for e in g if e.valido]
        if not val:
            continue
        fuerte = max(val, key=lambda e: e.snr_db)
        frecs = [f for e in val for f in (e.f_inicio_khz, e.f_final_khz, e.fc_khz)
                 if not math.isnan(f)]
        anchos = [e.ancho_banda_khz for e in val if not math.isnan(e.ancho_banda_khz)]
        ancho = max(anchos + ([max(frecs) - min(frecs)] if frecs else [])) if anchos else math.nan
        llamadas.append(Llamada(t_inicio_s=g[0].t_inicio_s, t_fin_s=max(e.t_fin_s for e in g),
                                t_pico_s=fuerte.t_pico_s, ancho_banda_khz=ancho,
                                validos=len(val)))
    return llamadas


def caracterizar_tren(eventos: list[Evento], p: Parametros) -> Tren:
    """Medianas de los pulsos válidos, llamadas, regularidad del intervalo
    entre llamadas y sospecha de insecto (o de otro sonido que no es
    ecolocalización). Se sospecha cuando:

    * los pulsos válidos están sobre todo dentro de **sonidos largos y
      continuos** (más de ``dur_max_ms``): cantos de insecto que el detector
      corta en fragmentos que, sueltos, parecen pulsos; o
    * casi todas las llamadas son de **banda estrecha** (sin barrido FM) y
      forman un **tren rápido y muy regular**, como la estridulación de
      chicharritas y saltamontes. Los murciélagos de pulso estrecho
      (molósidos, CF) emiten con intervalos más largos o más variables.
    """
    validos = [e for e in eventos if e.valido]
    t = Tren(n=len(validos))
    if not validos:
        return t
    t.f_pico_khz = _mediana_o_none(e.f_pico_khz for e in validos)
    t.fc_khz = _mediana_o_none(e.fc_khz for e in validos)
    t.ancho_banda_khz = _mediana_o_none(e.ancho_banda_khz for e in validos)
    t.pendiente_khz_ms = _mediana_o_none(e.pendiente_khz_ms for e in validos)
    t.dur_ms = _mediana_o_none(e.dur_ms for e in validos)
    tipos = [e.tipo for e in validos if e.tipo]
    if tipos:
        t.tipo = max(TIPOS_PULSO, key=tipos.count)

    llamadas = agrupar_llamadas(eventos, p.hueco_llamada_ms)
    t.n_llamadas = len(llamadas)
    t.dur_llamada_ms = float(np.median([ll.dur_ms for ll in llamadas]))
    t.fraccion_en_largos = (sum(ll.validos for ll in llamadas if ll.dur_ms > p.dur_max_ms)
                            / t.n)
    anchos = [ll.ancho_banda_khz for ll in llamadas if not math.isnan(ll.ancho_banda_khz)]
    if anchos:
        t.fraccion_banda_estrecha = sum(a < p.banda_estrecha_khz for a in anchos) / len(anchos)
    intervalos = np.diff(np.sort([ll.t_pico_s for ll in llamadas])) * 1000
    intervalos = intervalos[intervalos <= INTERVALO_MAX_MS]
    if len(intervalos):
        t.intervalo_ms = float(np.median(intervalos))
    if len(intervalos) >= 3 and t.intervalo_ms > 0:
        q1, q3 = np.percentile(intervalos, [25, 75])
        t.dispersion_intervalo = float((q3 - q1) / t.intervalo_ms)

    if not p.detectar_insectos:
        return t
    if t.fraccion_en_largos >= p.fraccion_largos_min:
        t.sospecha_insecto = True
        t.motivo_insecto = (f"{t.fraccion_en_largos:.0%} de los pulsos son fragmentos de "
                            f"sonidos continuos de más de {p.dur_max_ms:g} ms")
    elif (t.fraccion_banda_estrecha is not None  # (la dispersión exige ≥ 4 llamadas)
            and t.fraccion_banda_estrecha >= p.fraccion_estrecha_min
            and t.intervalo_ms is not None and t.intervalo_ms < p.intervalo_insecto_ms
            and t.dispersion_intervalo is not None
            and t.dispersion_intervalo <= p.dispersion_insecto_max):
        t.sospecha_insecto = True
        t.motivo_insecto = (
            f"{t.fraccion_banda_estrecha:.0%} de llamadas de banda estrecha "
            f"(< {p.banda_estrecha_khz:g} kHz) en un tren rápido y muy regular "
            f"(intervalo {t.intervalo_ms:.0f} ms, dispersión {t.dispersion_intervalo:.2f})")
    return t


# ---------------------------------------------------------------------------
# Decisión
# ---------------------------------------------------------------------------

def decidir(res: ResultadoAnalisis, p: Parametros, tren: Tren | None = None) -> Decision:
    """Clasifica el archivo como murcielago, revisar o ruido (reglas del script en R).

    Regla adicional (desactivable): si el archivo saldría «murcielago» pero sus
    pulsos parecen de insecto (ver :func:`caracterizar_tren`), se manda a
    revisar; nunca se manda a ruido por este motivo. El resumen del tren queda
    en ``detalles["tren"]``. ``tren`` permite reutilizar uno ya calculado
    (la calibración prueba muchas combinaciones con los mismos pulsos).
    """
    n_validos = len(res.validos)
    if tren is None:
        tren = caracterizar_tren(res.eventos, p)
    if res.fraccion_activa > p.max_fraccion_activa:
        d = Decision("revisar", "mucha energía continua en la banda (ruido constante "
                                f"o saturación); {n_validos} pulso(s) válido(s)")
    elif n_validos < p.pulsos_min and res.planitud_fondo < p.planitud_fondo_min:
        d = Decision("revisar", "fondo tonal continuo (ruido electrónico o insectos); "
                                "podría ocultar pulsos")
    elif n_validos >= p.pulsos_min and tren.sospecha_insecto:
        d = Decision("revisar", f"{n_validos} pulsos válidos, pero podrían ser de insecto: "
                                + tren.motivo_insecto)
    elif n_validos >= p.pulsos_min:
        d = Decision("murcielago", f"{n_validos} pulsos válidos")
    elif n_validos >= p.pulsos_revisar:
        d = Decision("revisar", f"solo {n_validos} pulso(s) válido(s)")
    elif res.eventos:
        d = Decision("ruido", "sin pulsos válidos: " + "; ".join(razones_descarte(res.eventos, p)))
    else:
        d = Decision("ruido", "sin actividad en la banda ultrasónica")

    if res.fraccion_saturada > 0.001:
        d.motivo += f"; saturación en {res.fraccion_saturada:.1%} de las muestras"
    d.detalles["tren"] = tren
    return d
