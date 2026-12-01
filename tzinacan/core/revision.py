"""Apoyo a la revisión manual (sin Qt): espectrograma para el visor, audio con
expansión temporal y registro de decisiones manuales.

Las decisiones se guardan en ``decision_manual`` de resultados_depuracion.csv
y, si existen copias, la copia del WAV se mueve a la subcarpeta de la nueva
categoría. Los originales nunca se tocan.
"""

from __future__ import annotations

import json
import math
import os
import wave
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view
from scipy import signal

from .deteccion import EPS, Espectrograma, Evento, tamano_ventana
from .lote import (ARCHIVO_CONFIG, ARCHIVO_RESULTADOS, CATEGORIAS, COLUMNAS_PULSOS,
                   COLUMNAS_RESULTADOS, ErrorLote, _a_texto, categoria_final, colocar_copia,
                   leer_pulsos, leer_resultados, ruta_copia)
from .wav_guano import Wav

FACTORES_EXPANSION = (1, 2, 4, 5, 8, 10, 16, 20)
DECISIONES_MANUALES = ("murcielago", "ruido", "revisar")


# ---------------------------------------------------------------------------
# Espectrograma para el visor
# ---------------------------------------------------------------------------

VALORES_FFT_BLOQUE = 1 << 22  # valores de FFT por bloque (controla la memoria)
FS_REPRODUCCION_MAX = 48_000  # Hz: más arriba muchas tarjetas de sonido no reproducen


class Cancelado(Exception):
    """El cálculo del espectrograma ya no hace falta (el usuario se movió)."""


def geometria_vista(fs: float, multiplo_nfft: int = 2, relleno: int = 1) -> tuple[int, int, int]:
    """(ventana, salto mínimo, tamaño de la FFT) del espectrograma del visor.

    La ventana es ``multiplo_nfft`` veces la corta (≈0.5 ms; 128 muestras a
    256 kHz): más larga = más resolución en frecuencia y menos en tiempo. El
    salto mínimo es el de la ventana corta, salvo con ventanas largas (⅛ de
    ventana). ``relleno`` alarga la FFT con ceros: no separa mejor dos
    frecuencias, pero dibuja el espectro con más puntos (imagen más suave).
    """
    base = tamano_ventana(fs)
    nfft = base * max(1, int(multiplo_nfft))
    salto = max(base // 2, nfft // 8)
    return nfft, salto, nfft * max(1, int(relleno))


def _salto_para(nfft: int, salto_min: int, muestras: int, max_columnas: int) -> int:
    """Salto entre tramas para un tramo de ``muestras``: el mínimo al acercarse;
    al alejarse, mayor (en potencias de 2, hasta media ventana), porque de todos
    modos se juntan varias tramas por columna. Con media ventana de solape
    ningún sonido queda entre dos tramas, así que no se pierden pulsos."""
    deseado = min(nfft // 2, muestras // (2 * max(1, max_columnas)))
    salto = salto_min
    while salto * 2 <= deseado:
        salto *= 2
    return salto


def _grupo_fondo(grupo: int) -> int:
    """Agrupación del fondo: la de la vista redondeada a potencia de 2, para
    reutilizar el fondo entre zooms parecidos en lugar de recalcularlo."""
    return int(2 ** round(math.log2(max(1, grupo))))


def espectrograma_vista(wav: Wav, t0: float = 0.0, t1: float | None = None,
                        max_columnas: int = 4000, multiplo_nfft: int = 2, relleno: int = 1,
                        f_khz: tuple[float, float] | None = None,
                        cancelado=None) -> Espectrograma:
    """Espectrograma (dB) de [t0, t1] s, en 0–Nyquist o solo en la banda
    ``f_khz`` (``bin0`` indica la primera frecuencia devuelta).

    Ver :func:`geometria_vista` para la ventana y el relleno. Si hay más
    tramas que ``max_columnas``, cada columna es el máximo de un grupo de
    tramas (no se pierden pulsos al ver el archivo completo). ``cancelado``
    (opcional) se consulta entre bloques; si devuelve True se lanza
    :class:`Cancelado`. ``grupo_fondo`` indica qué fondo de :func:`fondo_vista`
    corresponde a esta vista.
    """
    fs = wav.fs
    nfft, salto_min, n_fft = geometria_vista(fs, multiplo_nfft, relleno)
    f_todas = np.arange(n_fft // 2 + 1) * fs / n_fft / 1000
    if f_khz is None:
        k0, k1 = 0, len(f_todas)
    else:
        k0 = max(0, int(np.searchsorted(f_todas, f_khz[0])) - 1)
        k1 = min(len(f_todas), int(np.searchsorted(f_todas, f_khz[1])) + 2)
        if k1 - k0 < 2:
            k0, k1 = 0, len(f_todas)
    n = wav.n_muestras
    t1 = n / fs if t1 is None else t1
    i0 = max(0, int(t0 * fs))
    i1 = min(n, int(math.ceil(t1 * fs)))
    if i1 - i0 < nfft:
        # tramo demasiado corto: se amplía alrededor del centro
        c = (i0 + i1) // 2
        i0, i1 = max(0, c - nfft), min(n, c + nfft)
        if i1 - i0 < nfft:
            raise ValueError("la grabación es demasiado corta para el espectrograma")
    salto = _salto_para(nfft, salto_min, i1 - i0, max_columnas)
    n_tramas = (i1 - i0 - nfft) // salto + 1
    grupo = max(1, math.ceil(n_tramas / max_columnas))
    ventana = np.hanning(nfft).astype(np.float32)
    media = float(np.mean(wav.segmento(i0, i1, np.float32), dtype=np.float64))

    columnas = []
    tramas_bloque = max(1, VALORES_FFT_BLOQUE // n_fft)
    paso = max(grupo, (tramas_bloque // grupo) * grupo)
    for a in range(0, n_tramas, paso):
        if cancelado is not None and cancelado():
            raise Cancelado()
        b = min(n_tramas, a + paso)
        x = wav.segmento(i0 + a * salto, i0 + (b - 1) * salto + nfft, np.float32)
        x = x - np.float32(media)  # (nueva matriz: el WAV se abre de solo lectura)
        tramas = sliding_window_view(x, nfft)[::salto] * ventana   # float32: FFT ~2× más rápida
        esp = np.fft.rfft(tramas, n=n_fft, axis=1)[:, k0:k1]
        db = 10 * np.log10(esp.real ** 2 + esp.imag ** 2 + np.float32(EPS))
        m = db.shape[0]
        completos = (m // grupo) * grupo
        if completos:
            columnas.append(db[:completos].reshape(-1, grupo, db.shape[1]).max(axis=1))
        if completos < m:
            columnas.append(db[completos:].max(axis=0, keepdims=True))
    db = np.concatenate(columnas).astype(np.float32, copy=False)
    t = (i0 + (np.arange(db.shape[0]) * grupo + (grupo - 1) / 2) * salto + nfft / 2) / fs
    return Espectrograma(db=db, t_s=t, f_khz=f_todas[k0:k1], grupo=grupo, bin0=k0,
                         ventana_ms=nfft / fs * 1000,
                         grupo_fondo=_grupo_fondo(grupo), salto=salto)


def fondo_vista(wav: Wav, multiplo_nfft: int = 2, grupo: int = 1,
                max_tramas: int = 20000, relleno: int = 1,
                salto: int | None = None) -> np.ndarray:
    """Nivel típico (mediana, dB) de cada frecuencia en todo el archivo.

    Se usa para «quitar el fondo» en el visor: al calcularlo con el archivo
    completo, el zoom sobre una zona con pulsos no altera el contraste. Usa
    una muestra de tramas repartida en todo el archivo, con el mismo salto y
    agrupadas igual que en la vista (máximo de ``grupo`` tramas por columna;
    usar ``Espectrograma.salto`` y ``Espectrograma.grupo_fondo``); si no, la
    vista general de un archivo largo quedaría sesgada hacia arriba.
    """
    fs = wav.fs
    nfft, salto_min, n_fft = geometria_vista(fs, multiplo_nfft, relleno)
    salto = salto or salto_min
    n = wav.n_muestras
    if n < nfft:
        raise ValueError("la grabación es demasiado corta para el espectrograma")
    n_tramas = (n - nfft) // salto + 1
    grupo = max(1, min(int(grupo), n_tramas))
    # con FFT grandes se muestrean menos tramas (memoria); al menos ~200 columnas
    max_tramas = max(min(max_tramas, (1 << 23) // n_fft), 200 * grupo)
    bloques_n = min(64, max(1, n_tramas // grupo))
    largo = max(grupo, (min(n_tramas, max_tramas) // bloques_n) // grupo * grupo)
    largo = min(largo, n_tramas // grupo * grupo)
    inicios = np.linspace(0, n_tramas - largo, bloques_n).astype(int)
    ventana = np.hanning(nfft).astype(np.float32)
    bloques = []
    for a in inicios:
        x = wav.segmento(a * salto, (a + largo - 1) * salto + nfft, np.float32)
        x = x - x.mean()
        esp = np.fft.rfft(sliding_window_view(x, nfft)[::salto] * ventana, n=n_fft, axis=1)
        db = 10 * np.log10(esp.real ** 2 + esp.imag ** 2 + np.float32(EPS))
        m = db.shape[0] // grupo * grupo
        bloques.append(db[:m].reshape(-1, grupo, db.shape[1]).max(axis=1))
    return np.median(np.concatenate(bloques), axis=0).astype(np.float32)


# ---------------------------------------------------------------------------
# Audio con expansión temporal
# ---------------------------------------------------------------------------

def audio_expandido(wav: Wav, t0: float, t1: float, factor: int,
                    banda_khz: tuple[float, float] | None = None) -> tuple[np.ndarray, int]:
    """Señal de [t0, t1] para escuchar a ``fs / factor`` (expansión temporal).

    Con ``banda_khz`` se aplica un pasa-banda (Butterworth de 4.º orden, fase
    cero) en las frecuencias reales de la grabación. Se normaliza a 0.9 del
    máximo. Si la frecuencia de reproducción pasa de 48 kHz (1/1 a 1/5 con
    grabaciones de 256–384 kHz), se remuestrea a 48 kHz: muchas tarjetas de
    sonido no reproducen más, y lo que queda fuera (más de 24 kHz ya
    expandidos) no se oye. Devuelve (muestras int16, frecuencia de
    reproducción en Hz).
    """
    fs = wav.fs
    i0 = max(0, int(t0 * fs))
    i1 = min(wav.n_muestras, int(math.ceil(t1 * fs)))
    if i1 - i0 < 16:
        raise ValueError("la selección es demasiado corta para reproducirla")
    x = wav.segmento(i0, i1, np.float64)
    x = x - x.mean()
    if banda_khz is not None:
        lo, hi = banda_khz[0] * 1000, min(banda_khz[1] * 1000, 0.98 * fs / 2)
        if 0 < lo < hi:
            sos = signal.butter(4, [lo, hi], btype="bandpass", fs=fs, output="sos")
            x = signal.sosfiltfilt(sos, x) if len(x) > 60 else signal.sosfilt(sos, x)
    # rampas de 2 ms (en tiempo real) para evitar chasquidos al inicio y al final
    r = min(len(x) // 4, int(0.002 * fs))
    if r > 1:
        rampa = np.linspace(0, 1, r)
        x[:r] *= rampa
        x[-r:] *= rampa[::-1]
    # volumen según el pico de la grabación completa en la banda: al remuestrear no se
    # amplifica lo poco que queda si casi todo el sonido era ultrasónico
    pico = float(np.max(np.abs(x))) or 1.0
    fs_rep = int(round(fs / factor))
    if fs_rep > FS_REPRODUCCION_MAX:
        comun = math.gcd(FS_REPRODUCCION_MAX, fs_rep)
        x = signal.resample_poly(x, FS_REPRODUCCION_MAX // comun, fs_rep // comun)
        x = np.clip(x, -pico, pico)
        fs_rep = FS_REPRODUCCION_MAX
    muestras = np.round(x / pico * 0.9 * 32767).astype(np.int16)
    return muestras, fs_rep


def escribir_wav_simple(ruta: str | Path, muestras: np.ndarray, fs: int) -> Path:
    """Escribe un WAV mono de 16 bits (para reproducir)."""
    ruta = Path(ruta)
    with wave.open(str(ruta), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(fs)
        w.writeframes(muestras.astype("<i2").tobytes())
    return ruta


# ---------------------------------------------------------------------------
# Revisión manual
# ---------------------------------------------------------------------------

def eventos_desde_filas(filas: list[dict]) -> list[Evento]:
    """Convierte filas de pulsos_detectados.csv en eventos. Las medidas de forma
    son opcionales (las tablas de versiones anteriores no las tienen)."""
    eventos = []
    for f in filas:
        datos = {c: f.get(c) for c in CAMPOS_EVENTO_OBLIGATORIOS}
        if any(v is None for v in datos.values()):
            continue
        ev = Evento(**{c: (bool(v) if c == "valido" else float(v)) for c, v in datos.items()})
        for c in CAMPOS_EVENTO_FORMA:
            v = f.get(c)
            if v is not None and v != "":
                setattr(ev, c, str(v) if c == "tipo" else float(v))
        eventos.append(ev)
    return eventos


CAMPOS_EVENTO_FORMA = ("f_inicio_khz", "f_final_khz", "ancho_banda_khz", "fc_khz",
                       "pendiente_khz_ms", "tipo", "contraste_db", "contraste_fm_db", "descenso_khz_ms",
                       "actividad_vecina")
CAMPOS_EVENTO_OBLIGATORIOS = [c for c in COLUMNAS_PULSOS if c not in
                              ("archivo", "ruta_relativa", "n_evento", *CAMPOS_EVENTO_FORMA)]


@dataclass
class Revision:
    """Resultados de una carpeta de salida abiertos para revisión manual."""

    salida: Path
    filas: list[dict]
    entrada: Path | None = None
    copiar: bool = True
    expansion: float = 0.0   # factor de expansión temporal con que se depuró
    _eventos: dict[str, list[dict]] | None = None

    @classmethod
    def abrir(cls, salida: str | Path) -> "Revision":
        """Abre una carpeta de salida existente."""
        salida = Path(salida)
        if not (salida / ARCHIVO_RESULTADOS).is_file():
            raise ErrorLote(f"La carpeta no contiene {ARCHIVO_RESULTADOS}: {salida}")
        entrada, copiar, expansion = None, True, 0.0
        try:
            cfg = json.loads((salida / ARCHIVO_CONFIG).read_text(encoding="utf-8"))
            entrada = Path(cfg["carpeta_grabaciones"]) if cfg.get("carpeta_grabaciones") else None
            parametros = cfg.get("parametros", {})
            copiar = bool(parametros.get("copiar_archivos", True))
            expansion = float(parametros.get("expansion_temporal", 0) or 0)
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            pass
        return cls(salida=salida, filas=leer_resultados(salida), entrada=entrada, copiar=copiar,
                   expansion=expansion)

    # --- datos de un archivo --------------------------------------------------

    def fila(self, ruta_relativa: str) -> dict:
        for f in self.filas:
            if f["ruta_relativa"] == ruta_relativa:
                return f
        raise KeyError(ruta_relativa)

    def eventos(self, ruta_relativa: str) -> list[Evento]:
        """Eventos de un archivo según pulsos_detectados.csv."""
        if self._eventos is None:
            self._eventos = {}
            for p in leer_pulsos(self.salida):
                self._eventos.setdefault(p["ruta_relativa"], []).append(p)
        return eventos_desde_filas(self._eventos.get(ruta_relativa, []))

    def ruta_audio(self, ruta_relativa: str) -> Path | None:
        """WAV para ver/escuchar: el original si está disponible, si no una copia."""
        if self.entrada is not None:
            original = self.entrada / ruta_relativa
            if original.is_file():
                return original
        for c in CATEGORIAS:
            copia = ruta_copia(self.salida, c, ruta_relativa)
            if copia.is_file():
                return copia
        return None

    # --- decisiones -----------------------------------------------------------

    def establecer_decision(self, ruta_relativa: str, decision: str) -> dict:
        """Guarda la decisión manual ("" para quitarla), reescribe el CSV y
        mueve la copia del WAV si corresponde.

        Lanza :class:`ErrorLote` si el CSV no se puede escribir (por ejemplo,
        abierto en Excel); en ese caso la decisión no se aplica.
        """
        if decision not in ("", *DECISIONES_MANUALES):
            raise ValueError(f"decisión manual no válida: {decision!r}")
        fila = self.fila(ruta_relativa)
        anterior = fila.get("decision_manual", "")
        fila["decision_manual"] = decision
        try:
            self.guardar()
        except ErrorLote:
            fila["decision_manual"] = anterior
            raise
        self._mover_copia(fila)
        return fila

    def _mover_copia(self, fila: dict) -> None:
        """Lleva la copia a la carpeta de la categoría vigente (solo copias)."""
        rel = fila["ruta_relativa"]
        hay_copia = any(ruta_copia(self.salida, c, rel).is_file() for c in CATEGORIAS)
        if not (hay_copia or self.copiar):
            return
        original = self.entrada / rel if self.entrada is not None else None
        if original is not None and not original.is_file():
            original = None
        # con copias existentes se mueve la copia en lugar de volver a copiar el original
        colocar_copia(None if hay_copia else original, self.salida, rel, categoria_final(fila))

    def guardar(self) -> None:
        """Reescribe resultados_depuracion.csv (UTF-8 con BOM). Las columnas de
        versiones anteriores que ya no existen se descartan."""
        ruta = self.salida / ARCHIVO_RESULTADOS
        tmp = ruta.with_name(ruta.name + ".tmp")
        try:
            _escribir(tmp, self.filas, COLUMNAS_RESULTADOS)
            os.replace(tmp, ruta)
        except PermissionError as e:
            try:
                tmp.unlink()
            except OSError:
                pass
            raise ErrorLote(f"No se pudo guardar {ARCHIVO_RESULTADOS}: está abierto en otro "
                            "programa (¿Excel?). Ciérralo y vuelve a intentarlo.") from e

    def exportar(self, destino: str | Path) -> Path:
        """Exporta la tabla con una columna extra ``decision_final``."""
        destino = Path(destino)
        filas = [dict(f, decision_final=categoria_final(f)) for f in self.filas]
        columnas = COLUMNAS_RESULTADOS + ["decision_final"]
        _escribir(destino, filas, columnas)
        return destino

    def conteos(self) -> dict[str, int]:
        """Archivos por categoría vigente y revisados a mano."""
        c = {k: sum(categoria_final(f) == k for f in self.filas) for k in CATEGORIAS}
        c["revisados"] = sum(bool(f.get("decision_manual")) for f in self.filas)
        return c


def _escribir(ruta: Path, filas: list[dict], columnas: list[str]) -> None:
    import csv
    with open(ruta, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(columnas)
        for fila in filas:
            w.writerow([_a_texto(fila.get(c)) for c in columnas])
